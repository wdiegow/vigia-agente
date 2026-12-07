"""ReAct: el ciclo pensamiento → acción → observación del agente.

No sigo un plan fijo: cada observación entra al historial y Gemini decide con
ella el paso siguiente. El que decide cuándo parar es el modelo; yo solo pongo
el tope de pasos y ejecuto lo que pide, siempre pasando por la política.
"""

import time
from pathlib import Path
from typing import Callable

import httpx
from dotenv import load_dotenv
from google import genai
from google.genai import errors, types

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
    "- Si el pedido no tiene que ver con revisar videos en busca de peleas, está "
    "fuera de tu alcance: dilo, explica qué sí puedes hacer y responde sin usar "
    "herramientas.\n"
    "- Si falta el video o el pedido no se entiende, usa pedir_informacion para "
    "preguntarle al usuario. No respondas con una pregunta en texto.\n"
    "- Si analizar_video devuelve un error, no inventes un resultado: explícale al "
    "usuario el motivo que indica el error. Si Vigía no está disponible, sugiere "
    "volver a intentarlo más tarde.\n"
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

# Gemini a veces responde 429 (cuota) o 503 (saturado) por unos segundos.
# Reintento pocas veces con espera creciente: 1 s y 2 s. Más que eso haría
# esperar demasiado al usuario; prefiero avisarle y que él decida reintentar
REINTENTOS = 3
ESPERA_REINTENTO = 1.0
CODIGOS_PASAJEROS = {429, 500, 502, 503, 504}


class GeminiNoResponde(Exception):
    """Gemini no contestó, o rechazó el pedido. El mensaje se lo muestro al usuario."""


def pedir_a_gemini(contents, config: types.GenerateContentConfig) -> types.GenerateContentResponse:
    """Llamo a Gemini y reintento solo cuando la falla es pasajera.

    Raises:
        GeminiNoResponde: si se agotan los reintentos o el error no es pasajero
            (por ejemplo, una clave inválida no se arregla reintentando).
    """
    for intento in range(1, REINTENTOS + 1):
        try:
            return cliente.models.generate_content(model=MODELO, contents=contents, config=config)
        except errors.APIError as error:
            if error.code not in CODIGOS_PASAJEROS:
                raise GeminiNoResponde(f"Gemini rechazó el pedido (código {error.code}).") from error
            ultimo = error
        except httpx.TransportError as error:
            # Sin red no hay código de respuesta: también lo trato como pasajero
            ultimo = error
        if intento < REINTENTOS:
            time.sleep(ESPERA_REINTENTO * 2 ** (intento - 1))
    raise GeminiNoResponde(
        f"Gemini no respondió después de {REINTENTOS} intentos. Intenta de nuevo en unos segundos."
    ) from ultimo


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
        # Le aviso al modelo si ya hay un video, sin darle el nombre: el nombre no
        # cambia el análisis de Vigía y podría sesgar lo que el modelo concluye
        aviso = "Ya hay un video cargado." if video else "Todavía no hay un video cargado."
        primer_mensaje = f"{pedido}\n\n({aviso})"
        self.historial = [types.Content(role="user", parts=[types.Part(text=primer_mensaje)])]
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
        # Si Gemini no respondió, guardo el motivo acá y la sesión queda lista para reintentar
        self.error = None
        self.errores_modelo = []
        # Uso un solo archivo de bitácora por sesión y lo actualizo en cada pausa
        self.archivo_bitacora: Path | None = None

    def avanzar(self) -> dict:
        """Sigo el ciclo hasta terminar, necesitar a una persona o quedarme sin Gemini.

        Cada vez que me detengo guardo la bitácora, así una sesión que nadie
        retoma también deja registrada su ruta.
        """
        if self.respuesta_final is not None or self.espera is not None or self.error is not None:
            return self.situacion()
        try:
            self.ciclo()
        except GeminiNoResponde as error:
            # No pierdo nada de lo hecho: el historial y la bitácora quedan como estaban
            self.error = str(error)
            self.errores_modelo.append(self.error)
        situacion = self.situacion()
        self.archivo_bitacora = guardar_bitacora(
            self.pedido,
            self.video_inicial,
            situacion["bitacora"],
            situacion.get("respuesta"),
            estado=situacion["estado"],
            errores_modelo=self.errores_modelo,
            archivo=self.archivo_bitacora,
        )
        return situacion

    def ciclo(self) -> None:
        """Corro el ciclo ReAct hasta que haya respuesta final o una persona que esperar."""
        while True:
            # 2. Acción: ejecuto TODOS los pedidos del turno, pasando antes por la política
            while self.pendientes:
                nombre, argumentos = self.pendientes[0]
                print("Acción:", nombre, argumentos)
                revision = revisar(nombre, argumentos, self.estado)
                if revision["tipo"] != "listo":
                    # Necesito a una persona: freno acá y guardo qué espero
                    self.espera = revision
                    return
                self.anotar_observacion(revision["observacion"])

            if self.paso is not None:
                # Devuelvo todas las observaciones del turno juntas, en un solo mensaje
                self.historial.append(types.Content(role="user", parts=self.observaciones))
                self.bitacora.append(self.paso)
                self.paso, self.observaciones = None, []

            if self.numero >= self.max_pasos:
                # Gasté todos los pasos sin una respuesta final: cierro con lo averiguado
                self.respuesta_final = cerrar_con_lo_averiguado(
                    self.pedido, self.bitacora, self.max_pasos
                )
                return

            # Gemini lee todo el historial y decide: responder, analizar, preguntar o proponer.
            # Cuento el paso recién cuando respondió, así un reintento no gasta pasos
            respuesta = pedir_a_gemini(self.historial, CONFIGURACION)
            self.numero += 1
            # Guardo el turno del modelo tal cual, con lo que pensó y lo que pidió
            self.historial.append(respuesta.candidates[0].content)

            # 1. Pensamiento: leo el resumen de lo que razonó el modelo
            pensamiento = pensamientos_de(respuesta)
            print(f"\n── Paso {self.numero} ──")
            print("Pensamiento:", pensamiento or "(sin resumen)")

            # Condición de salida: si no pide ninguna acción, el texto es la respuesta final
            if not respuesta.function_calls:
                self.respuesta_final = respuesta.text
                return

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

    def decidir(self, aprobado: bool, resumen: str | None = None) -> dict:
        """Recibo la decisión del supervisor (aprobar, corregir o rechazar) y retomo el ciclo.

        Corregir es aprobar con un resumen distinto al que propuso el modelo.
        """
        if self.espera is None or self.espera["tipo"] != "aprobar":
            raise ValueError("El agente no está esperando una aprobación.")
        self.retomar(aplicar_decision(self.estado, self.espera["propuesta"], aprobado, resumen))
        return self.avanzar()

    def reintentar(self) -> dict:
        """Vuelvo a pedirle a Gemini el paso que no pudo dar."""
        if self.error is None:
            raise ValueError("El agente no tiene nada que reintentar.")
        self.error = None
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

    def situacion(self) -> dict:
        """Cuento en qué quedó la sesión: terminada o esperando a una persona.

        Incluyo el paso en curso en la bitácora, así quien me mira ve lo que el
        agente ya pensó e hizo antes de frenar.
        """
        bitacora = self.bitacora + ([self.paso] if self.paso is not None else [])
        if self.respuesta_final is not None:
            return {"estado": "terminado", "respuesta": self.respuesta_final, "bitacora": bitacora}
        if self.error is not None:
            return {"estado": "error", "error": self.error, "bitacora": bitacora}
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
    aprobar: Callable[[dict], tuple[bool, str | None]],
    max_pasos: int = MAX_PASOS,
) -> tuple[str, list[dict]]:
    """Corro una sesión completa cuando la persona contesta en el momento, como en la terminal.

    Args:
        pedido: Lo que escribió el usuario.
        video: Ruta del video, o None si el usuario todavía no dio uno.
        preguntar: Función que le muestra una pregunta al usuario y devuelve su respuesta.
        aprobar: Función que le muestra una acción propuesta al supervisor y devuelve si la
            aprueba y, si la corrige, el resumen nuevo (o None).
        max_pasos: Tope de vueltas del ciclo.

    Returns:
        La respuesta final y la bitácora con cada paso.
    """
    sesion = SesionAgente(pedido, video, max_pasos)
    situacion = sesion.avanzar()
    while situacion["estado"] != "terminado":
        if situacion["estado"] == "error":
            # En la terminal no hay botón de reintentar: corto y lo cuento
            return f"(Sin respuesta: {situacion['error']})", sesion.bitacora
        if situacion["estado"] == "esperando_respuesta":
            situacion = sesion.responder(preguntar(situacion["pregunta"]))
        else:
            situacion = sesion.decidir(*aprobar(situacion["propuesta"]))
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
    respuesta = pedir_a_gemini(
        mensaje, types.GenerateContentConfig(system_instruction=INSTRUCCIONES_CIERRE)
    )
    return f"(Respuesta incompleta: llegué al tope de {max_pasos} pasos.)\n{respuesta.text}"
