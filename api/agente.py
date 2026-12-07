"""Endpoints del agente: así la web conversa con el agente de Vigía.

El agente corre hasta terminar o hasta necesitar a una persona. Si necesita
una respuesta del usuario o la aprobación del supervisor, la sesión queda
guardada (el punto de control) y la web la retoma con /responder o /aprobar.

Las sesiones las guardo en memoria: si reinicio la API, se pierden. Para
revisar grabaciones de a una alcanza; no es un almacenamiento permanente.
Si Gemini no responde, la sesión queda en estado "error" y la web puede
pedir /reintentar sin perder lo que el agente ya hizo.
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field

from agent import herramientas
from agent.agente import SesionAgente

router = APIRouter(tags=["agente"])

# Sesiones abiertas, por id. Cada una guarda el historial y lo que está esperando
SESIONES: dict[str, SesionAgente] = {}

# Tope de sesiones en memoria: si se pasa, descarto la más vieja para no
# llenar la RAM con conversaciones que nadie va a retomar
MAX_SESIONES = 50
# Mismo tope que /predict: un video más grande Vigía igual lo rechaza
MAX_VIDEO_BYTES = 100 * 1024 * 1024
BLOQUE = 1024 * 1024
# Un pedido o una respuesta no necesita más; así no mando textos enormes a Gemini
MAX_TEXTO = 1000


class Decision(BaseModel):
    """La decisión del supervisor sobre la acción que propuso el agente.

    Para corregir, el supervisor aprueba y manda su versión del resumen.
    """

    aprobado: bool
    resumen: str | None = Field(None, max_length=MAX_TEXTO, pattern=r"\S")


@router.post("/agente")
def iniciar_agente(
    pedido: str = Form(
        ..., min_length=1, max_length=MAX_TEXTO, description="Lo que el usuario le pide al agente."
    ),
    file: UploadFile | None = File(None, description="Grabación a revisar (opcional)."),
) -> dict:
    """Abro una sesión nueva y corro el agente hasta que termine o necesite a una persona."""
    sesion_id = uuid.uuid4().hex
    video = guardar_video(file, sesion_id) if file is not None and file.filename else None
    sesion = SesionAgente(pedido, video)
    SESIONES[sesion_id] = sesion
    # Los dict guardan el orden de inserción: la primera clave es la sesión más vieja
    while len(SESIONES) > MAX_SESIONES:
        SESIONES.pop(next(iter(SESIONES)))
    return {"sesion": sesion_id, **sesion.avanzar()}


@router.post("/agente/{sesion_id}/responder")
def responder_agente(
    sesion_id: str,
    texto: str | None = Form(
        None, max_length=MAX_TEXTO, description="Respuesta escrita a la pregunta del agente."
    ),
    file: UploadFile | None = File(None, description="Grabación, si el agente la pidió."),
) -> dict:
    """Le paso al agente la respuesta del usuario y retomo la sesión."""
    sesion = buscar_sesion(sesion_id)
    if file is not None and file.filename:
        # Si subió un video, le paso la ruta; el agente la valida y nunca ve el nombre
        respuesta = guardar_video(file, sesion_id)
    elif texto and texto.strip():
        respuesta = texto
    else:
        raise HTTPException(400, "Falta la respuesta: escribe un texto o sube un video.")
    try:
        return {"sesion": sesion_id, **sesion.responder(respuesta)}
    except ValueError as error:
        raise HTTPException(409, str(error)) from error


@router.post("/agente/{sesion_id}/aprobar")
def aprobar_agente(sesion_id: str, decision: Decision) -> dict:
    """Le paso al agente la decisión del supervisor (aprobar, corregir o rechazar) y retomo la sesión."""
    sesion = buscar_sesion(sesion_id)
    try:
        return {"sesion": sesion_id, **sesion.decidir(decision.aprobado, decision.resumen)}
    except ValueError as error:
        raise HTTPException(409, str(error)) from error


@router.post("/agente/{sesion_id}/reintentar")
def reintentar_agente(sesion_id: str) -> dict:
    """Vuelvo a pedirle a Gemini el paso que falló, sin repetir lo que ya hice."""
    sesion = buscar_sesion(sesion_id)
    try:
        return {"sesion": sesion_id, **sesion.reintentar()}
    except ValueError as error:
        raise HTTPException(409, str(error)) from error


@router.get("/incidentes")
def listar_incidentes() -> dict:
    """Devuelvo los incidentes registrados, del más nuevo al más viejo, para la campanita."""
    archivo = herramientas.ARCHIVO_INCIDENTES
    if not archivo.is_file():
        return {"total": 0, "incidentes": []}
    lineas = archivo.read_text(encoding="utf-8").splitlines()
    incidentes = [json.loads(linea) for linea in lineas if linea.strip()]
    incidentes.reverse()
    return {"total": len(incidentes), "incidentes": incidentes}


def buscar_sesion(sesion_id: str) -> SesionAgente:
    """Busco una sesión abierta o respondo 404 si no existe."""
    sesion = SESIONES.get(sesion_id)
    if sesion is None:
        raise HTTPException(404, "No existe esa sesión del agente.")
    return sesion


def guardar_video(file: UploadFile, sesion_id: str) -> str:
    """Guardo la grabación subida en registros/subidos/<sesión>/ y devuelvo su ruta.

    Conservo el nombre original para que el incidente diga qué grabación fue,
    pero lo guardo en una carpeta por sesión para que dos subidas no choquen.
    Valido el formato antes de guardar y copio por partes: si pasa del tope,
    corto y borro lo copiado para no llenar el disco.
    """
    nombre = Path(file.filename).name
    if Path(nombre).suffix.lower() not in herramientas.FORMATOS_PERMITIDOS:
        formatos = ", ".join(herramientas.FORMATOS_PERMITIDOS)
        raise HTTPException(400, f"Formato no permitido: usa {formatos}.")
    carpeta = herramientas.CARPETA_REGISTROS / "subidos" / sesion_id
    carpeta.mkdir(parents=True, exist_ok=True)
    ruta = carpeta / nombre
    tamano = 0
    with ruta.open("wb") as destino:
        while bloque := file.file.read(BLOQUE):
            tamano += len(bloque)
            if tamano > MAX_VIDEO_BYTES:
                break
            destino.write(bloque)
    if tamano > MAX_VIDEO_BYTES:
        ruta.unlink()
        raise HTTPException(413, "Video demasiado grande: el máximo es 100 MB.")
    if tamano == 0:
        ruta.unlink()
        raise HTTPException(400, "El video está vacío.")
    return str(ruta)
