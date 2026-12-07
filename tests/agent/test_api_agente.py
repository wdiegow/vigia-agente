"""Tests de los endpoints del agente: la web abre una sesión, responde y aprueba.

Armo una app solo con el router del agente para no cargar el modelo de Vigía,
y reuso el Gemini falso y la Vigía falsa de los tests de ReAct.
"""

from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api import agente as api_agente
from tests.agent.test_agente import gemini, pide, responde, turno, vigia_falsa  # noqa: F401


@pytest.fixture
def cliente(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    """Levanto una app con el router del agente y sin sesiones de otros tests."""
    monkeypatch.setattr(api_agente, "SESIONES", {})
    app = FastAPI()
    app.include_router(api_agente.router)
    return TestClient(app)


def subir(nombre: str = "pelea_clara.avi") -> dict:
    """Armo el archivo que mando en el formulario."""
    return {"file": (nombre, b"video falso", "video/x-msvideo")}


def test_flujo_completo_desde_la_web(cliente: TestClient, gemini, vigia_falsa: list) -> None:
    falso = gemini(
        turno(pide("pedir_informacion", pregunta="¿Qué grabación reviso?")),
        turno(pide("analizar_video")),
        turno(pide("registrar_incidente", resumen="Pelea entre dos personas.")),
        turno(responde("Listo, quedó registrado.")),
    )

    inicio = cliente.post("/agente", data={"pedido": "Revisa una grabación"})
    assert inicio.status_code == 200
    assert inicio.json()["estado"] == "esperando_respuesta"
    assert inicio.json()["pregunta"] == "¿Qué grabación reviso?"
    sesion = inicio.json()["sesion"]

    respuesta = cliente.post(f"/agente/{sesion}/responder", files=subir())
    assert respuesta.json()["estado"] == "esperando_aprobacion"
    assert respuesta.json()["propuesta"]["accion"] == "registrar_incidente"
    # Vigía analizó el video guardado en la carpeta de la sesión
    assert Path(vigia_falsa[0]).parent.name == sesion

    final = cliente.post(f"/agente/{sesion}/aprobar", json={"aprobado": True})
    assert final.json()["estado"] == "terminado"
    assert final.json()["respuesta"] == "Listo, quedó registrado."

    incidentes = cliente.get("/incidentes").json()
    assert incidentes["total"] == 1
    assert incidentes["incidentes"][0]["video"] == "pelea_clara.avi"
    # El modelo nunca vio el nombre del archivo subido
    assert "pelea_clara" not in str([llamada["contents"] for llamada in falso.llamadas])


def test_iniciar_con_video_lo_analiza_sin_preguntar(cliente: TestClient, gemini, vigia_falsa: list) -> None:
    gemini(turno(pide("analizar_video")), turno(responde("No hay pelea.")))

    respuesta = cliente.post("/agente", data={"pedido": "Revisa esto"}, files=subir())

    assert respuesta.json()["estado"] == "terminado"
    assert len(vigia_falsa) == 1


def test_rechazar_no_registra_nada(cliente: TestClient, gemini) -> None:
    gemini(
        turno(pide("analizar_video")),
        turno(pide("registrar_incidente", resumen="Pelea.")),
        turno(responde("Entendido, no lo registro.")),
    )
    sesion = cliente.post("/agente", data={"pedido": "Revisa"}, files=subir()).json()["sesion"]

    final = cliente.post(f"/agente/{sesion}/aprobar", json={"aprobado": False})

    assert final.json()["estado"] == "terminado"
    assert cliente.get("/incidentes").json() == {"total": 0, "incidentes": []}


def test_formato_no_permitido_no_abre_sesion(cliente: TestClient, gemini) -> None:
    falso = gemini()

    respuesta = cliente.post("/agente", data={"pedido": "Revisa"}, files=subir("foto.png"))

    assert respuesta.status_code == 400
    assert "Formato no permitido" in respuesta.json()["detail"]
    assert api_agente.SESIONES == {}
    assert falso.llamadas == []


def test_sesion_inexistente_responde_404(cliente: TestClient) -> None:
    respuesta = cliente.post("/agente/no-existe/aprobar", json={"aprobado": True})

    assert respuesta.status_code == 404


def test_aprobar_cuando_el_agente_pregunta_responde_409(cliente: TestClient, gemini) -> None:
    gemini(turno(pide("pedir_informacion", pregunta="¿Qué grabación?")))
    sesion = cliente.post("/agente", data={"pedido": "Revisa"}).json()["sesion"]

    respuesta = cliente.post(f"/agente/{sesion}/aprobar", json={"aprobado": True})

    assert respuesta.status_code == 409


def test_responder_sin_texto_ni_video_responde_400(cliente: TestClient, gemini) -> None:
    gemini(turno(pide("pedir_informacion", pregunta="¿Qué grabación?")))
    sesion = cliente.post("/agente", data={"pedido": "Revisa"}).json()["sesion"]

    respuesta = cliente.post(f"/agente/{sesion}/responder", data={"texto": "   "})

    assert respuesta.status_code == 400


def test_incidentes_del_mas_nuevo_al_mas_viejo(cliente: TestClient) -> None:
    from agent import herramientas

    herramientas.ARCHIVO_INCIDENTES.parent.mkdir(parents=True, exist_ok=True)
    herramientas.ARCHIVO_INCIDENTES.write_text('{"video": "a.avi"}\n{"video": "b.avi"}\n', encoding="utf-8")

    incidentes = cliente.get("/incidentes").json()

    assert incidentes["total"] == 2
    assert [i["video"] for i in incidentes["incidentes"]] == ["b.avi", "a.avi"]
