"""Tests de Tool Use: las herramientas que ejecuta mi código cuando Gemini las pide."""

import json
from pathlib import Path

import pytest

from agent import herramientas
from agent.herramientas import (
    FICHAS,
    analizar_video,
    procesar_respuesta,
    registrar_incidente,
    validar_video,
)


class RespuestaFalsa:
    """Imito la respuesta de httpx para no depender de la API de Vigía levantada."""

    def __init__(self, datos: dict) -> None:
        self.datos = datos

    def raise_for_status(self) -> None:
        pass

    def json(self) -> dict:
        return self.datos


# ── dirección de Vigía ──


def test_la_direccion_de_vigia_se_configura_con_una_variable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Vigía corre en su propio proceso: el agente tiene que poder apuntar a donde esté
    monkeypatch.setenv("VIGIA_URL", "http://otra-maquina:9000")
    assert herramientas.direccion_vigia() == "http://otra-maquina:9000"

    monkeypatch.delenv("VIGIA_URL")
    assert herramientas.direccion_vigia() == "http://localhost:8000"


# ── validar_video ──

def test_validar_video_acepta_un_video_existente(video_valido: Path) -> None:
    assert validar_video(str(video_valido)) is None


def test_validar_video_rechaza_un_formato_no_permitido(tmp_path: Path) -> None:
    documento = tmp_path / "notas.txt"
    documento.write_text("hola")
    assert "Formato no permitido" in validar_video(str(documento))


def test_validar_video_rechaza_un_archivo_que_no_existe(tmp_path: Path) -> None:
    assert validar_video(str(tmp_path / "no_existe.avi")) == "No encuentro ese archivo."


def test_validar_video_acepta_extension_en_mayusculas(tmp_path: Path) -> None:
    video = tmp_path / "CAMARA.MP4"
    video.write_bytes(b"")
    assert validar_video(str(video)) is None


# ── analizar_video ──

def test_analizar_video_traduce_la_respuesta_de_vigia(
    video_valido: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pedidos = []

    def post_falso(url, files, data, timeout):
        pedidos.append({"url": url, "data": data})
        return RespuestaFalsa(
            {"verdict": "suspicious", "confidence": 0.9, "timeline": [], "extra": "se descarta"}
        )

    monkeypatch.setattr(herramientas.httpx, "post", post_falso)
    resultado = analizar_video(str(video_valido))

    assert resultado == {"veredicto": "suspicious", "confianza": 0.9, "tramos": []}
    # Siempre mando el modo peleas, nunca otro
    assert pedidos[0]["data"] == {"mode": "peleas"}
    assert pedidos[0]["url"].endswith("/predict")


# ── procesar_respuesta ──

def test_procesar_respuesta_pasa_el_texto_tal_cual() -> None:
    observacion, video = procesar_respuesta("es la cámara del pasillo 3")
    assert observacion == {"respuesta": "es la cámara del pasillo 3"}
    assert video is None


def test_procesar_respuesta_acepta_un_video_sin_mostrar_el_nombre(video_valido: Path) -> None:
    observacion, video = procesar_respuesta(str(video_valido))
    assert video == str(video_valido)
    # El nombre "pelea_clara" nunca le llega al modelo, para no sesgarlo
    assert "pelea" not in json.dumps(observacion)
    assert "cargó un video" in observacion["respuesta"]


def test_procesar_respuesta_rechaza_un_video_que_no_existe(tmp_path: Path) -> None:
    observacion, video = procesar_respuesta(str(tmp_path / "no_existe.avi"))
    assert "error" in observacion
    assert video is None


# ── registrar_incidente ──

def test_registrar_incidente_guarda_solo_los_tramos_sospechosos(
    analisis_sospechoso: dict, registros_temporales: Path
) -> None:
    incidente = registrar_incidente("videos/camara1.avi", analisis_sospechoso, "Pelea en el pasillo.")

    assert incidente["video"] == "camara1.avi"
    assert incidente["veredicto"] == "suspicious"
    assert incidente["resumen"] == "Pelea en el pasillo."
    assert [tramo["start"] for tramo in incidente["tramos_sospechosos"]] == [0.0, 4.0]

    lineas = (registros_temporales / "incidentes.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(linea) for linea in lineas] == [incidente]


def test_registrar_incidente_agrega_sin_borrar_los_anteriores(
    analisis_sospechoso: dict, registros_temporales: Path
) -> None:
    registrar_incidente("a.avi", analisis_sospechoso, "Primero.")
    registrar_incidente("b.avi", analisis_sospechoso, "Segundo.")

    lineas = (registros_temporales / "incidentes.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(linea)["resumen"] for linea in lineas] == ["Primero.", "Segundo."]


# ── Fichas ──

def test_las_fichas_exponen_solo_las_tres_herramientas() -> None:
    assert [ficha.name for ficha in FICHAS] == [
        "analizar_video",
        "pedir_informacion",
        "registrar_incidente",
    ]


def test_analizar_video_no_tiene_parametros_que_el_modelo_pueda_inventar() -> None:
    ficha = next(ficha for ficha in FICHAS if ficha.name == "analizar_video")
    assert ficha.parameters_json_schema is None
    assert ficha.parameters is None
