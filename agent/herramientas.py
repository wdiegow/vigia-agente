"""Tool Use: las herramientas del agente y las fichas que lee Gemini para elegirlas.

El modelo nunca ejecuta nada: lee las fichas, pide una herramienta por su
nombre y mi código la ejecuta. Elige solo por la descripción de la ficha, así
que la escribo con cuidado.
"""

import json
import os
from datetime import datetime
from pathlib import Path

import httpx
from google.genai import types

# Vigía corre en su propio proceso. Por defecto lo busco en el puerto 8000,
# pero con VIGIA_URL puedo apuntar a donde esté corriendo
URL_VIGIA_POR_DEFECTO = "http://localhost:8000"


def direccion_vigia() -> str:
    """Leo en cada llamada la dirección de Vigía, para respetar VIGIA_URL si cambia.

    Returns:
        La URL base del servicio de predicción, sin barra final.
    """
    return os.environ.get("VIGIA_URL", URL_VIGIA_POR_DEFECTO).rstrip("/")

# Guardo los incidentes y las bitácoras en registros/, en la raíz del proyecto
CARPETA_REGISTROS = Path(__file__).resolve().parent.parent / "registros"
ARCHIVO_INCIDENTES = CARPETA_REGISTROS / "incidentes.jsonl"

# Desde este puntaje considero que un tramo de 2 segundos es sospechoso
UMBRAL_TRAMO = 0.5

# Solo uso el modo peleas: interior y exterior no son confiables, así que no se los muestro al agente
MODO = "peleas"

# Acepto los mismos formatos que acepta la API de Vigía
FORMATOS_PERMITIDOS = (".mp4", ".avi", ".mov")


# ── Fichas: lo único que el modelo ve de cada herramienta ──

FICHA_ANALIZAR = types.FunctionDeclaration(
    name="analizar_video",
    description=(
        "Analiza con Vigía el video que cargó el usuario, buscando peleas, y devuelve "
        "qué tan sospechoso es cada tramo de 2 segundos."
    ),
    # No le pongo parámetros: el video lo da el usuario y el modo es fijo (peleas),
    # así el modelo no puede inventar rutas ni elegir modos que no son confiables
)

FICHA_PEDIR = types.FunctionDeclaration(
    name="pedir_informacion",
    description=(
        "Le hace una pregunta al usuario y devuelve su respuesta. Úsala cuando falta "
        "el video o cuando el pedido no alcanza para saber qué hacer."
    ),
    parameters_json_schema={
        "type": "object",
        "properties": {
            "pregunta": {
                "type": "string",
                "description": "La pregunta para el usuario, corta y en español.",
            },
        },
        "required": ["pregunta"],
    },
)

FICHA_REGISTRAR = types.FunctionDeclaration(
    name="registrar_incidente",
    description=(
        "Propone registrar un incidente formal en Vigía con la evidencia del último "
        "análisis. Un supervisor tiene que aprobarlo antes de que se guarde. Úsala solo "
        "después de analizar_video y si hay evidencia de pelea."
    ),
    parameters_json_schema={
        "type": "object",
        "properties": {
            "resumen": {
                "type": "string",
                "description": "Qué se vio y en qué segundos, en una o dos oraciones en español.",
            },
        },
        "required": ["resumen"],
    },
)

FICHAS = [FICHA_ANALIZAR, FICHA_PEDIR, FICHA_REGISTRAR]


# ── Herramientas: lo que mi código ejecuta cuando el modelo las pide ──

def validar_video(ruta: str) -> str | None:
    """Reviso en código que el video exista y tenga un formato que Vigía acepta.

    Esta validación la hago yo y no el modelo: el modelo puede pedir un video,
    pero no decide si una ruta es válida.

    Args:
        ruta: Ruta del video que dio el usuario.

    Returns:
        None si el video sirve, o un mensaje con el problema.
    """
    archivo = Path(ruta)
    if archivo.suffix.lower() not in FORMATOS_PERMITIDOS:
        return f"Formato no permitido: usa {', '.join(FORMATOS_PERMITIDOS)}."
    if not archivo.is_file():
        return "No encuentro ese archivo."
    return None


def analizar_video(ruta: str) -> dict:
    """Mando el video a Vigía y me quedo solo con lo que le sirve al agente.

    Args:
        ruta: Ruta de un video ya validado con validar_video.

    Returns:
        El veredicto, la confianza y la puntuación de cada tramo de 2 segundos.
    """
    with open(ruta, "rb") as video:
        respuesta = httpx.post(
            f"{direccion_vigia()}/predict",
            files={"file": video},
            data={"mode": MODO},
            timeout=120,
        )
    respuesta.raise_for_status()
    datos = respuesta.json()
    return {
        "veredicto": datos["verdict"],
        "confianza": datos["confidence"],
        "tramos": datos["timeline"],
    }


def procesar_respuesta(respuesta_usuario: str) -> tuple[dict, str | None]:
    """Reviso la respuesta del usuario a pedir_informacion antes de pasársela al modelo.

    Si la respuesta es la ruta de un video, la valido yo en código y al modelo
    solo le digo que el video llegó. Nunca le paso el nombre del archivo: un
    nombre como "pelea_clara.avi" podría sesgar su respuesta.

    Args:
        respuesta_usuario: Lo que contestó el usuario.

    Returns:
        El resultado para el modelo y la ruta del video nuevo (o None si no hay).
    """
    if Path(respuesta_usuario).suffix.lower() in FORMATOS_PERMITIDOS:
        problema = validar_video(respuesta_usuario)
        if problema is not None:
            return {"error": f"El video no sirve: {problema}"}, None
        return {"respuesta": "El usuario cargó un video. Ya se puede analizar."}, respuesta_usuario
    return {"respuesta": respuesta_usuario}, None


def registrar_incidente(video: str, analisis: dict, resumen: str, corregido: bool = False) -> dict:
    """Guardo un incidente en el registro de Vigía. Esta es la acción con efecto del agente.

    Solo la llamo después de que el supervisor la aprobó. La evidencia sale del
    análisis real de Vigía, no de lo que diga el modelo: del modelo solo tomo
    el resumen en palabras.

    Args:
        video: Ruta del video analizado.
        analisis: Resultado de analizar_video para ese video.
        resumen: Resumen del incidente: el del modelo o el que corrigió el supervisor.
        corregido: Si el supervisor cambió el resumen del modelo.

    Returns:
        El incidente tal como quedó guardado.
    """
    incidente = {
        "fecha": datetime.now().isoformat(timespec="seconds"),
        "video": Path(video).name,
        "veredicto": analisis["veredicto"],
        "confianza": analisis["confianza"],
        # Guardo solo los tramos sospechosos: son los que el supervisor tiene que mirar
        "tramos_sospechosos": [
            tramo for tramo in analisis["tramos"] if tramo["score"] >= UMBRAL_TRAMO
        ],
        "resumen": resumen,
        # Dejo constancia de si el texto es del modelo o del supervisor
        "corregido": corregido,
        "aprobado_por": "supervisor",
    }
    CARPETA_REGISTROS.mkdir(exist_ok=True)
    # Uso una línea JSON por incidente: agrego al final sin reescribir lo anterior
    with open(ARCHIVO_INCIDENTES, "a", encoding="utf-8") as archivo:
        archivo.write(json.dumps(incidente, ensure_ascii=False) + "\n")
    return incidente


if __name__ == "__main__":
    # Pruebo la herramienta sola, sin Gemini
    resultado = analizar_video("videos/pelea_clara.avi")
    print("Veredicto:", resultado["veredicto"])
    for tramo in resultado["tramos"]:
        print(f"{tramo['start']:.0f}-{tramo['end']:.0f} s: {tramo['score']:.0%}")
