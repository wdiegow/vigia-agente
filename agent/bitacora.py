"""Bitácora: registro lo que hizo el agente en cada ejecución para poder reproducir la demostración.

El enunciado pide registrar la ruta seleccionada, las herramientas
ejecutadas, sus resultados y los errores. Lo guardo en un archivo JSON por
ejecución, en registros/bitacoras/.
"""

import json
from datetime import datetime
from pathlib import Path

from agent.herramientas import CARPETA_REGISTROS


def texto_de_bitacora(bitacora: list[dict]) -> str:
    """Paso la bitácora a texto para leerla o mandársela al modelo."""
    lineas = []
    for paso in bitacora:
        lineas.append(f"Paso {paso['numero']}")
        lineas.append(f"  Pensamiento: {paso['pensamiento'] or '(sin resumen)'}")
        for accion in paso["acciones"]:
            lineas.append(f"  Acción: {accion['herramienta']}({accion['entrada']})")
            lineas.append(f"  Observación: {accion['observacion']}")
    return "\n".join(lineas)


def guardar_bitacora(pedido: str, video: str | None, bitacora: list[dict], respuesta: str) -> Path:
    """Guardo la bitácora de esta ejecución en un archivo JSON.

    Args:
        pedido: Lo que escribió el usuario.
        video: Video con el que arrancó la ejecución, o None.
        bitacora: Los pasos del ciclo ReAct.
        respuesta: La respuesta final del agente.

    Returns:
        La ruta del archivo que guardé.
    """
    acciones = [accion for paso in bitacora for accion in paso["acciones"]]
    registro = {
        "fecha": datetime.now().isoformat(timespec="seconds"),
        "pedido": pedido,
        "video_inicial": video,
        # La ruta es el orden de herramientas que eligió el modelo
        "ruta": [accion["herramienta"] for accion in acciones],
        "errores": [
            accion["observacion"]["error"] for accion in acciones if "error" in accion["observacion"]
        ],
        "pasos": bitacora,
        "respuesta": respuesta,
    }
    carpeta = CARPETA_REGISTROS / "bitacoras"
    carpeta.mkdir(parents=True, exist_ok=True)
    archivo = carpeta / f"{datetime.now():%Y%m%d_%H%M%S}.json"
    archivo.write_text(json.dumps(registro, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nBitácora guardada en {archivo.relative_to(CARPETA_REGISTROS.parent)}")
    return archivo
