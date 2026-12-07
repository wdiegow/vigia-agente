"""Tests de la bitácora: lo que guardo de cada ejecución para reproducir la demostración."""

import json
from pathlib import Path

from agent.bitacora import guardar_bitacora, texto_de_bitacora

PASOS = [
    {
        "numero": 1,
        "pensamiento": "Primero analizo el video.",
        "acciones": [
            {"herramienta": "analizar_video", "entrada": {}, "observacion": {"error": "Vigía no respondió"}},
        ],
    },
    {
        "numero": 2,
        "pensamiento": "",
        "acciones": [
            {"herramienta": "pedir_informacion", "entrada": {"pregunta": "¿Reintento?"}, "observacion": {"respuesta": "sí"}},
        ],
    },
]


def test_guardar_bitacora_registra_ruta_errores_y_respuesta(registros_temporales: Path) -> None:
    archivo = guardar_bitacora("¿Hubo una pelea?", "camara.avi", PASOS, "No pude analizar el video.")

    assert archivo.parent == registros_temporales / "bitacoras"
    registro = json.loads(archivo.read_text(encoding="utf-8"))
    assert registro["pedido"] == "¿Hubo una pelea?"
    assert registro["video_inicial"] == "camara.avi"
    # La ruta es el orden en que el modelo eligió las herramientas
    assert registro["ruta"] == ["analizar_video", "pedir_informacion"]
    assert registro["errores"] == ["Vigía no respondió"]
    assert registro["pasos"] == PASOS
    assert registro["respuesta"] == "No pude analizar el video."


def test_guardar_bitacora_sin_pasos_igual_deja_registro(registros_temporales: Path) -> None:
    archivo = guardar_bitacora("Hola", None, [], "Hola, ¿qué video reviso?")

    registro = json.loads(archivo.read_text(encoding="utf-8"))
    assert registro["ruta"] == []
    assert registro["errores"] == []


def test_texto_de_bitacora_muestra_pensamiento_accion_y_observacion() -> None:
    texto = texto_de_bitacora(PASOS)

    assert texto.splitlines() == [
        "Paso 1",
        "  Pensamiento: Primero analizo el video.",
        "  Acción: analizar_video({})",
        "  Observación: {'error': 'Vigía no respondió'}",
        "Paso 2",
        "  Pensamiento: (sin resumen)",
        "  Acción: pedir_informacion({'pregunta': '¿Reintento?'})",
        "  Observación: {'respuesta': 'sí'}",
    ]
