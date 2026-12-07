"""ReAct: el ciclo pensamiento → acción → observación del agente.

No sigo un plan fijo: cada observación entra al historial y Gemini decide con
ella el paso siguiente. El que decide cuándo parar es el modelo; yo solo pongo
el tope de pasos y ejecuto lo que pide, siempre pasando por la política.
"""

from typing import Callable

from dotenv import load_dotenv
from google import genai
from google.genai import types

from bitacora import guardar_bitacora, texto_de_bitacora
from herramientas import FICHAS
from politica import ejecutar_herramienta

load_dotenv()
cliente = genai.Client()

MODELO = "gemini-3.5-flash-lite"

# Le doy al modelo su rol y sus reglas: sin esto, con herramientas en la mano, puede hacer desastres
INSTRUCCIONES = (
    "Sos el asistente de Vigía, un sistema que revisa videos de cámaras de seguridad "
    "en busca de peleas. Respondé siempre en español.\n"
    "Reglas:\n"
    "- Para saber si hay una pelea, usá analizar_video. Nunca inventes un resultado.\n"
    "- Si falta el video o el pedido no se entiende, usá pedir_informacion para "
    "preguntarle al usuario. No respondas con una pregunta en texto.\n"
    "- Basá tu respuesta solo en lo que devuelve analizar_video, y aclará que el "
    "resultado de Vigía necesita revisión humana.\n"
    "- Si el análisis muestra evidencia de pelea, proponé registrar_incidente con un "
    "resumen corto. Un supervisor lo aprueba o lo rechaza; si lo rechaza, no insistas "
    "y contale al usuario.\n"
    "- Pensá en español."
)

# Si se acaban los pasos, le pido al modelo que cierre solo con lo que ya averiguó
INSTRUCCIONES_CIERRE = (
    "Sos el asistente de Vigía. El agente se detuvo porque llegó al tope de pasos. "
    "Con la bitácora que recibís, y nada más, respondé en español: qué se sabe, "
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


def ejecutar_agente(
    pedido: str,
    video: str | None,
    preguntar: Callable[[str], str],
    aprobar: Callable[[dict], bool],
    max_pasos: int = MAX_PASOS,
) -> tuple[str, list[dict]]:
    """Corro el ciclo ReAct hasta que el modelo responda o se acaben los pasos.

    No depende de la terminal: quien me llama me pasa cómo preguntarle al
    usuario y cómo pedirle aprobación (input() en la terminal, la interfaz en la web).

    Args:
        pedido: Lo que escribió el usuario.
        video: Ruta del video, o None si el usuario todavía no dio uno.
        preguntar: Función que le muestra una pregunta al usuario y devuelve su respuesta.
        aprobar: Función que le muestra una acción propuesta al supervisor y devuelve si la aprueba.
        max_pasos: Tope de vueltas del ciclo.

    Returns:
        La respuesta final y la bitácora con cada paso.
    """
    historial = [types.Content(role="user", parts=[types.Part(text=pedido)])]
    bitacora = []
    # Guardo acá lo que el agente va sabiendo: el video cargado y el último análisis real
    estado = {"video": video, "ultimo_analisis": None}
    respuesta_final = None

    for numero in range(1, max_pasos + 1):
        # Gemini lee todo el historial y decide: responder, analizar, preguntar o proponer
        respuesta = cliente.models.generate_content(
            model=MODELO, contents=historial, config=CONFIGURACION
        )
        # Guardo el turno del modelo tal cual, con lo que pensó y lo que pidió
        historial.append(respuesta.candidates[0].content)

        # 1. Pensamiento: leo el resumen de lo que razonó el modelo
        pensamiento = pensamientos_de(respuesta)
        print(f"\n── Paso {numero} ──")
        print("Pensamiento:", pensamiento or "(sin resumen)")

        # Condición de salida: si no pide ninguna acción, el texto es la respuesta final
        if not respuesta.function_calls:
            respuesta_final = respuesta.text
            break

        paso = {"numero": numero, "pensamiento": pensamiento, "acciones": []}
        resultados = []
        for llamada in respuesta.function_calls:
            # 2. Acción: ejecuto TODOS los pedidos del turno, pasando antes por la política
            argumentos = dict(llamada.args or {})
            print("Acción:", llamada.name, argumentos)
            resultado = ejecutar_herramienta(llamada.name, argumentos, estado, preguntar, aprobar)

            # 3. Observación: anoto lo que devolvió la herramienta para que el modelo lo lea
            print("Observación:", resultado)
            paso["acciones"].append(
                {"herramienta": llamada.name, "entrada": argumentos, "observacion": resultado}
            )
            resultados.append(
                types.Part.from_function_response(name=llamada.name, response=resultado)
            )

        # Devuelvo todas las observaciones juntas, en un solo mensaje
        historial.append(types.Content(role="user", parts=resultados))
        bitacora.append(paso)

    if respuesta_final is None:
        # Si llego acá, gasté todos los pasos sin una respuesta final: cierro con lo averiguado
        respuesta_final = cerrar_con_lo_averiguado(pedido, bitacora, max_pasos)

    guardar_bitacora(pedido, video, bitacora, respuesta_final)
    return respuesta_final, bitacora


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
