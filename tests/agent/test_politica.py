"""Tests de Human in the Loop: toda acción pasa por la política antes de ejecutarse."""

import json
from pathlib import Path

import httpx
import pytest

from agent import politica
from agent.politica import POLITICA, aplicar_decision, aplicar_respuesta, revisar


def ejecutar_herramienta(nombre, argumentos, estado, preguntar, aprobar) -> dict:
    """Recorro los pasos de la política como lo hace el ciclo cuando la persona contesta enseguida."""
    revision = revisar(nombre, argumentos, estado)
    if revision["tipo"] == "preguntar":
        return aplicar_respuesta(estado, preguntar(revision["pregunta"]))
    if revision["tipo"] == "aprobar":
        return aplicar_decision(estado, revision["propuesta"], aprobar(revision["propuesta"]))
    return revision["observacion"]


def no_preguntar(pregunta: str) -> str:
    raise AssertionError("No esperaba que se le preguntara al usuario")


def no_aprobar(propuesta: dict) -> bool:
    raise AssertionError("No esperaba que se le pidiera aprobación al supervisor")


def estado_con(video=None, analisis=None) -> dict:
    return {"video": video, "ultimo_analisis": analisis}


# ── La política ──

def test_la_politica_frena_solo_la_accion_con_efecto() -> None:
    assert POLITICA == {
        "analizar_video": "automatico",
        "pedir_informacion": "automatico",
        "registrar_incidente": "aprobacion",
    }


def test_una_herramienta_fuera_de_la_politica_no_se_ejecuta() -> None:
    resultado = ejecutar_herramienta("borrar_videos", {}, estado_con(), no_preguntar, no_aprobar)
    assert resultado == {"error": "La herramienta borrar_videos no está permitida."}


# ── analizar_video ──

def test_analizar_sin_video_avisa_al_modelo_sin_llamar_a_vigia(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(politica, "analizar_video", lambda ruta: pytest.fail("No debía llamar a Vigía"))
    resultado = ejecutar_herramienta("analizar_video", {}, estado_con(), no_preguntar, no_aprobar)
    assert resultado == {"error": "Todavía no hay un video cargado."}


def test_analizar_guarda_el_ultimo_analisis(
    analisis_sospechoso: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(politica, "analizar_video", lambda ruta: analisis_sospechoso)
    estado = estado_con(video="camara.avi")

    resultado = ejecutar_herramienta("analizar_video", {}, estado, no_preguntar, no_aprobar)

    assert resultado == analisis_sospechoso
    assert estado["ultimo_analisis"] == analisis_sospechoso


def test_si_vigia_no_responde_el_modelo_recibe_un_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def vigia_caida(ruta: str) -> dict:
        raise httpx.ConnectError("conexión rechazada")

    monkeypatch.setattr(politica, "analizar_video", vigia_caida)
    estado = estado_con(video="camara.avi")

    resultado = ejecutar_herramienta("analizar_video", {}, estado, no_preguntar, no_aprobar)

    assert resultado["error"].startswith("Vigía no responde")
    assert "no está disponible" in resultado["error"]
    assert estado["ultimo_analisis"] is None


def test_si_vigia_responde_con_error_el_modelo_recibe_el_motivo_real(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Vigía sí respondió: no le digo al modelo que está caída, le paso su motivo
    def vigia_rechaza(ruta: str) -> dict:
        pedido = httpx.Request("POST", "http://vigia/predict")
        respuesta = httpx.Response(
            400, json={"detail": "Formato no soportado: no se pudo leer el video."}, request=pedido
        )
        raise httpx.HTTPStatusError("400", request=pedido, response=respuesta)

    monkeypatch.setattr(politica, "analizar_video", vigia_rechaza)
    estado = estado_con(video="camara.avi")

    resultado = ejecutar_herramienta("analizar_video", {}, estado, no_preguntar, no_aprobar)

    assert resultado["error"] == (
        "Vigía no pudo analizar el video (error 400): "
        "Formato no soportado: no se pudo leer el video."
    )
    assert estado["ultimo_analisis"] is None


# ── pedir_informacion ──

def test_pedir_informacion_le_pasa_la_pregunta_al_usuario() -> None:
    preguntas = []

    def preguntar(pregunta: str) -> str:
        preguntas.append(pregunta)
        return "  la del pasillo  "

    resultado = ejecutar_herramienta(
        "pedir_informacion", {"pregunta": "¿Qué cámara?"}, estado_con(), preguntar, no_aprobar
    )

    assert preguntas == ["¿Qué cámara?"]
    assert resultado == {"respuesta": "la del pasillo"}


def test_un_video_nuevo_reemplaza_al_anterior_y_borra_su_analisis(
    video_valido: Path, analisis_sospechoso: dict
) -> None:
    estado = estado_con(video="viejo.avi", analisis=analisis_sospechoso)

    ejecutar_herramienta(
        "pedir_informacion", {"pregunta": "¿Qué video?"}, estado, lambda p: str(video_valido), no_aprobar
    )

    assert estado == {"video": str(video_valido), "ultimo_analisis": None}


# ── registrar_incidente ──

def test_registrar_sin_analisis_no_molesta_al_supervisor(registros_temporales: Path) -> None:
    resultado = ejecutar_herramienta(
        "registrar_incidente", {"resumen": "Pelea."}, estado_con(video="camara.avi"), no_preguntar, no_aprobar
    )
    assert "error" in resultado
    assert not (registros_temporales / "incidentes.jsonl").exists()


def test_si_el_supervisor_rechaza_no_se_guarda_nada(
    analisis_sospechoso: dict, registros_temporales: Path
) -> None:
    propuestas = []

    def rechazar(propuesta: dict) -> bool:
        propuestas.append(propuesta)
        return False

    resultado = ejecutar_herramienta(
        "registrar_incidente",
        {"resumen": "Pelea en el pasillo."},
        estado_con(video="camara.avi", analisis=analisis_sospechoso),
        no_preguntar,
        rechazar,
    )

    assert "rechazado" in resultado
    assert not (registros_temporales / "incidentes.jsonl").exists()
    # Al supervisor le muestro la evidencia real de Vigía, no solo lo que dice el modelo
    assert propuestas == [
        {
            "accion": "registrar_incidente",
            "resumen": "Pelea en el pasillo.",
            "veredicto": "suspicious",
            "confianza": 0.95,
        }
    ]


def test_si_el_supervisor_aprueba_se_guarda_el_incidente(
    analisis_sospechoso: dict, registros_temporales: Path
) -> None:
    resultado = ejecutar_herramienta(
        "registrar_incidente",
        {"resumen": "Pelea en el pasillo."},
        estado_con(video="videos/pelea_clara.avi", analisis=analisis_sospechoso),
        no_preguntar,
        lambda propuesta: True,
    )

    assert "registrado" in resultado
    # Al modelo le confirmo sin pasarle el nombre del video
    assert "pelea_clara" not in json.dumps(resultado)

    lineas = (registros_temporales / "incidentes.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lineas) == 1
    assert json.loads(lineas[0])["resumen"] == "Pelea en el pasillo."



def test_si_el_supervisor_corrige_se_guarda_su_resumen(
    analisis_sospechoso: dict, registros_temporales: Path
) -> None:
    estado = estado_con(video="videos/pelea_clara.avi", analisis=analisis_sospechoso)
    propuesta = revisar("registrar_incidente", {"resumen": "Pelea en el pasillo."}, estado)["propuesta"]

    resultado = aplicar_decision(estado, propuesta, aprobado=True, resumen="Forcejeo en la entrada.")

    # Al modelo le cuento que el supervisor corrigió y con qué texto quedó
    assert "corrigió" in resultado["registrado"]
    assert resultado["resumen"] == "Forcejeo en la entrada."
    incidente = json.loads((registros_temporales / "incidentes.jsonl").read_text(encoding="utf-8"))
    assert incidente["resumen"] == "Forcejeo en la entrada."
    assert incidente["corregido"] is True


def test_aprobar_sin_corregir_guarda_el_resumen_del_agente(
    analisis_sospechoso: dict, registros_temporales: Path
) -> None:
    estado = estado_con(video="videos/pelea_clara.avi", analisis=analisis_sospechoso)
    propuesta = revisar("registrar_incidente", {"resumen": "Pelea en el pasillo."}, estado)["propuesta"]

    # Si el supervisor deja el mismo texto, no cuenta como corrección
    resultado = aplicar_decision(estado, propuesta, aprobado=True, resumen="Pelea en el pasillo.")

    assert "corrigió" not in resultado["registrado"]
    incidente = json.loads((registros_temporales / "incidentes.jsonl").read_text(encoding="utf-8"))
    assert incidente["resumen"] == "Pelea en el pasillo."
    assert incidente["corregido"] is False


def test_al_rechazar_la_correccion_no_guarda_nada(
    analisis_sospechoso: dict, registros_temporales: Path
) -> None:
    estado = estado_con(video="camara.avi", analisis=analisis_sospechoso)
    propuesta = revisar("registrar_incidente", {"resumen": "Pelea."}, estado)["propuesta"]

    resultado = aplicar_decision(estado, propuesta, aprobado=False, resumen="Otro texto.")

    assert "rechazado" in resultado
    assert not (registros_temporales / "incidentes.jsonl").exists()

# ── Pasos de la política: lo que permite pausar el ciclo en la web ──

def test_revisar_pide_una_respuesta_sin_ejecutar_nada() -> None:
    revision = revisar("pedir_informacion", {"pregunta": "¿Qué video?"}, estado_con())
    assert revision == {"tipo": "preguntar", "pregunta": "¿Qué video?"}


def test_revisar_frena_el_registro_sin_guardar_nada(
    analisis_sospechoso: dict, registros_temporales: Path
) -> None:
    revision = revisar(
        "registrar_incidente",
        {"resumen": "Pelea."},
        estado_con(video="camara.avi", analisis=analisis_sospechoso),
    )
    assert revision["tipo"] == "aprobar"
    assert revision["propuesta"]["resumen"] == "Pelea."
    # Hasta que el supervisor decide, no hay incidente guardado
    assert not (registros_temporales / "incidentes.jsonl").exists()
