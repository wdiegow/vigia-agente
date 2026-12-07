"""Preparo el entorno de los tests del agente.

El agente se ejecuta como script (python agent/main.py), así que sus módulos
se importan entre sí por nombre ("from herramientas import ..."). Para que
los tests los encuentren, agrego la carpeta agent/ al sys.path.

Ningún test llama de verdad a Gemini ni a la API de Vigía: los reemplazo
por respuestas falsas en cada test.
"""

import os
import sys
from pathlib import Path

import pytest

CARPETA_AGENTE = Path(__file__).resolve().parents[2] / "agent"
sys.path.insert(0, str(CARPETA_AGENTE))

# El cliente de Gemini pide una clave al crearse; en los tests nunca se usa de verdad
os.environ.setdefault("GEMINI_API_KEY", "clave-de-prueba")

import bitacora  # noqa: E402
import herramientas  # noqa: E402


@pytest.fixture(autouse=True)
def registros_temporales(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Mando los incidentes y las bitácoras a una carpeta temporal en cada test.

    Así ningún test ensucia la carpeta registros/ real del proyecto.
    """
    carpeta = tmp_path / "registros"
    monkeypatch.setattr(herramientas, "CARPETA_REGISTROS", carpeta)
    monkeypatch.setattr(herramientas, "ARCHIVO_INCIDENTES", carpeta / "incidentes.jsonl")
    monkeypatch.setattr(bitacora, "CARPETA_REGISTROS", carpeta)
    return carpeta


@pytest.fixture
def video_valido(tmp_path: Path) -> Path:
    """Creo un archivo .avi vacío: alcanza para las validaciones, que no leen el contenido."""
    video = tmp_path / "pelea_clara.avi"
    video.write_bytes(b"")
    return video


@pytest.fixture
def analisis_sospechoso() -> dict:
    """Un resultado de Vigía con dos tramos sospechosos y uno normal."""
    return {
        "veredicto": "suspicious",
        "confianza": 0.95,
        "tramos": [
            {"start": 0.0, "end": 2.0, "score": 0.91},
            {"start": 2.0, "end": 4.0, "score": 0.20},
            {"start": 4.0, "end": 5.0, "score": 0.88},
        ],
    }
