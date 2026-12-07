"""Endpoints del agente: así la web conversa con el agente de Vigía.

El agente corre hasta terminar o hasta necesitar a una persona. Si necesita
una respuesta del usuario o la aprobación del supervisor, la sesión queda
guardada (el punto de control) y la web la retoma con /responder o /aprobar.

Las sesiones las guardo en memoria: si reinicio la API, se pierden. Para
revisar grabaciones de a una alcanza; no es un almacenamiento permanente.
"""

from __future__ import annotations

import json
import shutil
import uuid
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from agent import herramientas
from agent.agente import SesionAgente

router = APIRouter(tags=["agente"])

# Sesiones abiertas, por id. Cada una guarda el historial y lo que está esperando
SESIONES: dict[str, SesionAgente] = {}


class Decision(BaseModel):
    """La decisión del supervisor sobre la acción que propuso el agente."""

    aprobado: bool


@router.post("/agente")
def iniciar_agente(
    pedido: str = Form(..., min_length=1, description="Lo que el usuario le pide al agente."),
    file: UploadFile | None = File(None, description="Grabación a revisar (opcional)."),
) -> dict:
    """Abro una sesión nueva y corro el agente hasta que termine o necesite a una persona."""
    sesion_id = uuid.uuid4().hex
    video = guardar_video(file, sesion_id) if file is not None and file.filename else None
    sesion = SesionAgente(pedido, video)
    SESIONES[sesion_id] = sesion
    return {"sesion": sesion_id, **sesion.avanzar()}


@router.post("/agente/{sesion_id}/responder")
def responder_agente(
    sesion_id: str,
    texto: str | None = Form(None, description="Respuesta escrita a la pregunta del agente."),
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
    """Le paso al agente la decisión del supervisor y retomo la sesión."""
    sesion = buscar_sesion(sesion_id)
    try:
        return {"sesion": sesion_id, **sesion.decidir(decision.aprobado)}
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
    Valido el formato antes de guardar.
    """
    nombre = Path(file.filename).name
    if Path(nombre).suffix.lower() not in herramientas.FORMATOS_PERMITIDOS:
        formatos = ", ".join(herramientas.FORMATOS_PERMITIDOS)
        raise HTTPException(400, f"Formato no permitido: usa {formatos}.")
    carpeta = herramientas.CARPETA_REGISTROS / "subidos" / sesion_id
    carpeta.mkdir(parents=True, exist_ok=True)
    ruta = carpeta / nombre
    with ruta.open("wb") as destino:
        shutil.copyfileobj(file.file, destino)
    return str(ruta)
