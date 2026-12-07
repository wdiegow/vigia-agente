"""ReAct: el ciclo pensamiento → acción → observación del agente.

No sigo un plan fijo: cada observación entra al historial y Gemini decide con
ella el paso siguiente. El que decide cuándo parar es el modelo; yo solo pongo
el tope de pasos y ejecuto lo que pide, siempre pasando por la política.
"""

from typing import Callable

from dotenv import load_dotenv
from google import genai
from google.genai import types

from agent.bitacora import guardar_bitacora, texto_de_bitacora
from agent.herramientas import FICHAS
from agent.politica import aplicar_decision, aplicar_respuesta, revisar

load_dotenv()
cliente = genai.Client()

MODELO = "gemini-3.5-flash-lite"

# Le doy al modelo su rol y sus reglas: sin esto, con herramientas en la mano, puede hacer desastres
INSTRUCCIONES = (
    "Eres el asistente de Vigía, un sistema que revisa videos de cámaras de seguridad "
    "en busca de peleas. Responde siempre en español neutro.\n"
    "Reglas:\n"
    "- Para saber si hay una pelea, usa analizar_video. Nunca inventes un resultado.\n"
    "- Si falta el video o el pedido no se entiende, usa pedir_informacion para "
    "preguntarle al usuario. No respondas con una pregunta en texto.\n"
    "- Basa tu respuesta solo en lo que devuelve analizar_video, y aclara que el "
    "resultado de Vigía necesita revisión humana.\n"
    "- Si el análisis muestra evidencia de pelea, propón registrar_incidente con un "
    "resumen corto. Un supervisor lo aprueba o lo rechaza; si lo rechaza, no insistas "
    "y cuéntaselo al usuario.\n"
    "- Piensa en español."
)

# Si se acaban los pasos, le pido al modelo que cierre solo con lo que ya averiguó
INSTRUCCIONES_CIERRE = (
    "Eres el asistente de Vigía. El agente se detuvo porque llegó al tope de pasos. "
    "Con la bitácora que recibes, y nada más, responde en español neutro: qué se sabe, "
    "qué faltó averiguar y que el resultado necesita revisión humana. "
    "No inventes datos que no estén en la bitácora."
)

CONFIGURACION = types.GenerateContentConfig(
    system_instruction=INSTRUCCIONES,
    tools=[types.Tool(function_declarations=FICHAS)],
    # Le doy un presupuesto para pensar y pido que me devuelva el resumen de lo que pensó.
    # Sin presupuesto, este modelo no devuelve pensamientos y el ciclo ReAct no se ve
    thinking_config=types.ThinkingConfig(include_thoughts=True, thinking_budget=1024),
)

# Tope de vueltas: si el modelo se confunde y pide herramientas sin parar,
# corto acá en vez de gastar tiempo y cuota de la API para siempre
MAX_PASOS = 6


class SesionAgente:
    """Una conversación con el agente que se puede pausar y retomar.

    El ciclo ReAct corre hasta que el modelo responde o hasta que necesita a
    una persona (una respuesta del usuario o la aprobación del supervisor).
    Ahí me detengo y guardo todo en la sesión: este es el punto de control.
    Cuando la persona contesta, retomo desde donde quedé.
    """

    def __init__(self, pedido: str, video: str | None, max_pasos: int = MAX_PASOS) -> None:
        self.pedido = pedido
        self.video_inicial = video
        self.max_pasos = max_pasos
        self.historial = [types.Content(role="user", parts=[types.Part(text=pedido)])]
        self.bitacora = []
        # Guardo acá lo que el agente va sabiendo: el video cargado y el último análisis real
        self.estado = {"video": video, "ultimo_analisis": None}
        self.numero = 0
        # Paso en curso, pedidos del turno que faltan ejecutar y observaciones ya listas
        self.paso = None
        self.pendientes = []
        self.observaciones = []
        # Qué estoy esperando de una persona, o None si no espero nada
        self.espera = None
        self.respuesta_final = None

    def avanzar(self) -> dict:
        """Sigo el ciclo hasta terminar o hasta necesitar a una persona."""
        if self.respuesta_final is not None or self.espera is not None:
            return self.situacion()

        while True:
            # 2. Acción: ejecuto TODOS los pedidos del turno, pasando antes por la política
            while self.pendientes:
                nombre, argumentos = self.pendientes[0]
                print("Acción:", nombre, argumentos)
                revision = revisar(nombre, argumentos, self.estado)
                if revision["tipo"] != "listo":
                    # Necesito a una persona: freno acá y guardo qué espero
                    self.espera = revision
                    return self.situacion()
                self.anotar_observacion(revision["observacion"])

            if self.paso is not None:
                # Devuelvo todas las observaciones del turno juntas, en un solo mensaje
                self.historial.append(types.Content(role="user", parts=self.observaciones))
                self.bitacora.append(self.paso)
                self.paso, self.observaciones = None, []

            if self.numero >= self.max_pasos:
                # Gasté todos los pasos sin una respuesta final: cierro con lo averiguado
                return self.terminar(
                    cerrar_con_lo_averiguado(self.pedido, self.bitacora, self.max_pasos)
                )

            self.numero += 1
            # Gemini lee todo el historial y decide: responder, analizar, preguntar o proponer
            respuesta = cliente.models.generate_content(
                model=MODELO, contents=self.historial, config=CONFIGURACION
            )
            # Guardo el turno del modelo tal cual, con lo que pensó y lo que pidió
            self.historial.append(respuesta.candidates[0].content)

            # 1. Pensamiento: leo el resumen de lo que razonó el modelo
            pensamiento = pensamientos_de(respuesta)
            print(f"\n── Paso {self.numero} ──")
            print("Pensamiento:", pensamiento or "(sin resumen)")

            # Condición de salida: si no pide ninguna acción, el texto es la respuesta final
            if not respuesta.function_calls:
                return self.terminar(respuesta.text)

            self.paso = {"numero": self.numero, "pensamiento": pensamiento, "acciones": []}
            self.pendientes = [
                (llamada.name, dict(llamada.args or {})) for llamada in respuesta.function_calls
            ]

    def responder(self, respuesta_usuario: str) -> dict:
        """Recibo la respuesta del usuario a la pregunta del agente y retomo el ciclo."""
        if self.espera is None or self.espera["tipo"] != "preguntar":
            raise ValueError("El agente no está esperando una respuesta.")
        self.retomar(aplicar_respuesta(self.estado, respuesta_usuario))
        return self.avanzar()

    def decidir(self, aprobado: bool) -> dict:
        """Recibo la decisión del supervisor sobre la acción propuesta y retomo el ciclo."""
        if self.espera is None or self.espera["tipo"] != "aprobar":
            raise ValueError("El agente no está esperando una aprobación.")
        self.retomar(aplicar_decision(self.estado, self.espera["propuesta"], aprobado))
        return self.avanzar()

    def retomar(self, observacion: dict) -> None:
        """Cierro la espera con la observación que armé a partir de lo que dijo la persona."""
        self.espera = None
        self.anotar_observacion(observacion)

    def anotar_observacion(self, observacion: dict) -> None:
        """3. Observación: anoto lo que devolvió la herramienta para que el modelo lo lea."""
        nombre, argumentos = self.pendientes.pop(0)
        print("Observación:", observacion)
        self.paso["acciones"].append(
            {"herramienta": nombre, "entrada": argumentos, "observacion": observacion}
        )
        self.observaciones.append(
            types.Part.from_function_response(name=nombre, response=observacion)
        )

    def terminar(self, respuesta: str) -> dict:
        """Guardo la respuesta final y la bitácora de esta ejecución."""
        self.respuesta_final = respuesta
        guardar_bitacora(self.pedido, self.video_inicial, self.bitacora, respuesta)
        return self.situacion()

    def situacion(self) -> dict:
        """Cuento en qué quedó la sesión: terminada o esperando a una persona.

        Incluyo el paso en curso en la bitácora, así quien me mira ve lo que el
        agente ya pensó e hizo antes de frenar.
        """
        bitacora = self.bitacora + ([self.paso] if self.paso is not None else [])
        if self.respuesta_final is not None:
            return {"estado": "terminado", "respuesta": self.respuesta_final, "bitacora": bitacora}
        if self.espera["tipo"] == "preguntar":
            return {
                "estado": "esperando_respuesta",
                "pregunta": self.espera["pregunta"],
                "bitacora": bitacora,
            }
        return {
            "estado": "esperando_aprobacion",
            "propuesta": self.espera["propuesta"],
            "bitacora": bitacora,
        }


def ejecutar_agente(
    pedido: str,
    video: str | None,
    preguntar: Callable[[str], str],
    aprobar: Callable[[dict], bool],
    max_pasos: int = MAX_PASOS,
) -> tuple[str, list[dict]]:
    """Corro una sesión completa cuando la persona contesta en el momento, como en la terminal.

    Args:
        pedido: Lo que escribió el usuario.
        video: Ruta del video, o None si el usuario todavía no dio uno.
        preguntar: Función que le muestra una pregunta al usuario y devuelve su respuesta.
        aprobar: Función que le muestra una acción propuesta al supervisor y devuelve si la aprueba.
        max_pasos: Tope de vueltas del ciclo.

    Returns:
        La respuesta final y la bitácora con cada paso.
    """
    sesion = SesionAgente(pedido, video, max_pasos)
    situacion = sesion.avanzar()
    while situacion["estado"] != "terminado":
        if situacion["estado"] == "esperando_respuesta":
            situacion = sesion.responder(preguntar(situacion["pregunta"]))
        else:
            situacion = sesion.decidir(aprobar(situacion["propuesta"]))
    return situacion["respuesta"], sesion.bitacora


def pensamientos_de(respuesta: types.GenerateContentResponse) -> str:
    """Junto las partes del turno que son pensamiento y no respuesta."""
    partes = respuesta.candidates[0].content.parts or []
    return "\n".join(parte.text for parte in partes if parte.thought and parte.text).strip()


def cerrar_con_lo_averiguado(pedido: str, bitacora: list[dict], max_pasos: int) -> str:
    """Hago una última llamada sin herramientas para cerrar con lo que ya sé.

    En esta llamada no le doy herramientas al modelo, así que no puede seguir
    dando vueltas: solo puede responder con lo que está en la bitácora.
    """
    print(f"\n── Tope de {max_pasos} pasos alcanzado: cierro con lo averiguado ──")
    mensaje = f"Pedido original: {pedido}\n\nBitácora:\n{texto_de_bitacora(bitacora)}"
    respuesta = cliente.models.generate_content(
        model=MODELO,
        contents=mensaje,
        config=types.GenerateContentConfig(system_instruction=INSTRUCCIONES_CIERRE),
    )
    return f"(Respuesta incompleta: llegué al tope de {max_pasos} pasos.)\n{respuesta.text}"
