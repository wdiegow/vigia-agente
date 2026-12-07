"""Tests de ReAct: el ciclo pensamiento → acción → observación, sin llamar de verdad a Gemini.

Reemplazo generate_content por un Gemini falso que devuelve turnos armados a
mano, en orden. Así pruebo las decisiones del bucle (cuándo para, qué ejecuta,
qué guarda) sin gastar cuota ni depender de lo que conteste el modelo real.
"""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from google.genai import errors, types

from agent import agente
from agent import politica


def turno(*partes: types.Part) -> types.GenerateContentResponse:
    """Armo un turno del modelo con las partes que le paso."""
    return types.GenerateContentResponse(
        candidates=[types.Candidate(content=types.Content(role="model", parts=list(partes)))]
    )


def pensamiento(texto: str) -> types.Part:
    return types.Part(text=texto, thought=True)


def pide(nombre: str, **argumentos) -> types.Part:
    return types.Part(function_call=types.FunctionCall(name=nombre, args=argumentos))


def responde(texto: str) -> types.Part:
    return types.Part(text=texto)


class GeminiFalso:
    """Devuelvo los turnos en orden y anoto con qué configuración me llamaron."""

    def __init__(self, turnos: list[types.GenerateContentResponse]) -> None:
        self.turnos = list(turnos)
        self.llamadas = []

    def generate_content(self, model, contents, config):
        self.llamadas.append({"contents": contents, "config": config})
        turno = self.turnos.pop(0)
        # Si en la lista puse un error, lo lanzo como haría Gemini caído
        if isinstance(turno, Exception):
            raise turno
        return turno


@pytest.fixture
def gemini(monkeypatch: pytest.MonkeyPatch):
    """Me deja cargar los turnos que va a devolver el Gemini falso en cada test."""

    def cargar(*turnos: types.GenerateContentResponse) -> GeminiFalso:
        falso = GeminiFalso(turnos)
        # Reemplazo el cliente entero: su atributo models no se puede pisar
        monkeypatch.setattr(agente, "cliente", SimpleNamespace(models=falso))
        return falso

    return cargar


@pytest.fixture(autouse=True)
def sin_espera_entre_reintentos(monkeypatch: pytest.MonkeyPatch) -> None:
    """No espero entre reintentos: en los tests no quiero dormir."""
    monkeypatch.setattr(agente, "ESPERA_REINTENTO", 0, raising=False)


def caido(codigo: int = 503) -> errors.APIError:
    """Armo el error que lanza el SDK cuando Gemini está saturado o rechaza el pedido."""
    clase = errors.ServerError if codigo >= 500 else errors.ClientError
    return clase(codigo, {"error": {"code": codigo, "message": "falla de prueba", "status": "X"}})


@pytest.fixture(autouse=True)
def vigia_falsa(monkeypatch: pytest.MonkeyPatch, analisis_sospechoso: dict) -> list:
    """Reemplazo la llamada a Vigía y anoto qué videos se analizaron."""
    analizados = []

    def analizar(ruta: str) -> dict:
        analizados.append(ruta)
        return analisis_sospechoso

    monkeypatch.setattr(politica, "analizar_video", analizar)
    return analizados


def sin_preguntas(pregunta: str) -> str:
    raise AssertionError("No esperaba una pregunta al usuario")


def sin_aprobacion(propuesta: dict) -> bool:
    raise AssertionError("No esperaba un pedido de aprobación")


def test_si_el_modelo_no_pide_herramientas_el_ciclo_termina(gemini, registros_temporales: Path) -> None:
    falso = gemini(turno(pensamiento("Es un saludo."), responde("Hola, ¿qué video reviso?")))

    respuesta, bitacora = agente.ejecutar_agente("Hola", None, sin_preguntas, sin_aprobacion)

    assert respuesta == "Hola, ¿qué video reviso?"
    assert bitacora == []
    assert len(falso.llamadas) == 1


def test_el_ciclo_ejecuta_lo_que_pide_y_le_devuelve_la_observacion(
    gemini, vigia_falsa: list, analisis_sospechoso: dict
) -> None:
    falso = gemini(
        turno(pensamiento("Tengo que analizar."), pide("analizar_video")),
        turno(responde("Vigía detectó una pelea.")),
    )

    respuesta, bitacora = agente.ejecutar_agente("¿Hubo pelea?", "camara.avi", sin_preguntas, sin_aprobacion)

    assert respuesta == "Vigía detectó una pelea."
    assert vigia_falsa == ["camara.avi"]
    assert bitacora == [
        {
            "numero": 1,
            "pensamiento": "Tengo que analizar.",
            "acciones": [
                {"herramienta": "analizar_video", "entrada": {}, "observacion": analisis_sospechoso},
            ],
        }
    ]
    # En la segunda vuelta el modelo ya tiene la observación en su historial
    observaciones = [
        parte.function_response.response
        for mensaje in falso.llamadas[1]["contents"]
        for parte in mensaje.parts
        if parte.function_response
    ]
    assert observaciones == [analisis_sospechoso]


def test_ejecuta_todos_los_pedidos_de_un_mismo_turno(gemini, vigia_falsa: list) -> None:
    gemini(
        turno(pide("analizar_video"), pide("pedir_informacion", pregunta="¿Algo más?")),
        turno(responde("Listo.")),
    )

    _, bitacora = agente.ejecutar_agente(
        "¿Hubo pelea?", "camara.avi", lambda pregunta: "nada más", sin_aprobacion
    )

    assert [accion["herramienta"] for accion in bitacora[0]["acciones"]] == [
        "analizar_video",
        "pedir_informacion",
    ]


def test_sin_video_el_modelo_pregunta_y_despues_analiza(
    gemini, vigia_falsa: list, video_valido: Path
) -> None:
    gemini(
        turno(pide("pedir_informacion", pregunta="¿Qué video analizo?")),
        turno(pide("analizar_video")),
        turno(responde("Vigía detectó una pelea.")),
    )

    respuesta, _ = agente.ejecutar_agente(
        "¿Hubo pelea?", None, lambda pregunta: str(video_valido), sin_aprobacion
    )

    assert respuesta == "Vigía detectó una pelea."
    assert vigia_falsa == [str(video_valido)]


def test_flujo_completo_con_aprobacion_del_supervisor(
    gemini, registros_temporales: Path
) -> None:
    gemini(
        turno(pide("analizar_video")),
        turno(pide("registrar_incidente", resumen="Pelea entre los segundos 0 y 5.")),
        turno(responde("Incidente registrado.")),
    )

    respuesta, bitacora = agente.ejecutar_agente(
        "Revisá la grabación", "camara.avi", sin_preguntas, lambda propuesta: (True, None)
    )

    assert respuesta == "Incidente registrado."
    incidentes = (registros_temporales / "incidentes.jsonl").read_text(encoding="utf-8").splitlines()
    assert json.loads(incidentes[0])["resumen"] == "Pelea entre los segundos 0 y 5."
    assert "registrado" in bitacora[1]["acciones"][0]["observacion"]



def test_el_supervisor_corrige_el_resumen_y_el_agente_lo_lee(
    gemini, registros_temporales: Path
) -> None:
    gemini(
        turno(pide("analizar_video")),
        turno(pide("registrar_incidente", resumen="Pelea en el pasillo.")),
        turno(responde("Quedó registrado con la corrección del supervisor.")),
    )
    sesion = agente.SesionAgente("Revisa la grabación", "camara.avi")
    assert sesion.avanzar()["estado"] == "esperando_aprobacion"

    situacion = sesion.decidir(True, resumen="Forcejeo en la entrada.")

    assert situacion["estado"] == "terminado"
    incidente = json.loads((registros_temporales / "incidentes.jsonl").read_text(encoding="utf-8"))
    assert incidente["resumen"] == "Forcejeo en la entrada."
    # La corrección vuelve al modelo como observación, así no repite el resumen viejo
    observacion = sesion.bitacora[1]["acciones"][0]["observacion"]
    assert observacion["resumen"] == "Forcejeo en la entrada."

def test_al_llegar_al_tope_cierra_sin_herramientas(gemini, registros_temporales: Path) -> None:
    falso = gemini(
        turno(pide("analizar_video")),
        turno(pide("analizar_video")),
        turno(responde("Se detectó una pelea, pero no terminé de revisar.")),
    )

    respuesta, bitacora = agente.ejecutar_agente(
        "¿Hubo pelea?", "camara.avi", sin_preguntas, sin_aprobacion, max_pasos=2
    )

    assert respuesta.startswith("(Respuesta incompleta: llegué al tope de 2 pasos.)")
    assert "no terminé de revisar" in respuesta
    assert len(bitacora) == 2
    # La llamada de cierre no lleva herramientas: el modelo solo puede responder
    cierre = falso.llamadas[-1]
    assert cierre["config"].tools is None
    assert "Bitácora:" in cierre["contents"]


def test_cada_ejecucion_deja_una_bitacora_guardada(gemini, registros_temporales: Path) -> None:
    gemini(turno(pide("analizar_video")), turno(responde("Listo.")))

    agente.ejecutar_agente("¿Hubo pelea?", "camara.avi", sin_preguntas, sin_aprobacion)

    archivos = list((registros_temporales / "bitacoras").glob("*.json"))
    assert len(archivos) == 1
    registro = json.loads(archivos[0].read_text(encoding="utf-8"))
    assert registro["ruta"] == ["analizar_video"]
    assert registro["respuesta"] == "Listo."


def test_la_configuracion_pide_los_pensamientos_del_modelo() -> None:
    # Sin esto, gemini-3.5-flash-lite no devuelve pensamientos y ReAct no se ve
    assert agente.CONFIGURACION.thinking_config.include_thoughts is True
    assert agente.CONFIGURACION.thinking_config.thinking_budget > 0


def test_el_modelo_sabe_si_hay_un_video_sin_ver_su_nombre() -> None:
    # Si no se lo digo, el modelo pide un video que el usuario ya subió
    con_video = agente.SesionAgente("Revisa esto", "videos/pelea_clara.avi")
    sin_video = agente.SesionAgente("Revisa esto", None)

    primer_mensaje = con_video.historial[0].parts[0].text
    assert "Revisa esto" in primer_mensaje
    assert "Ya hay un video cargado" in primer_mensaje
    assert "pelea_clara" not in primer_mensaje
    assert "Todavía no hay un video cargado" in sin_video.historial[0].parts[0].text


def test_las_instrucciones_marcan_el_alcance_del_agente() -> None:
    # Caso de prueba 4: un pedido fuera de alcance se responde sin herramientas
    reglas = agente.CONFIGURACION.system_instruction
    assert "fuera de tu alcance" in reglas
    assert "sin usar herramientas" in reglas


def test_las_instrucciones_explican_que_hacer_si_vigia_falla() -> None:
    # Caso de prueba 5: si Vigía no responde, el usuario recibe un aviso claro
    reglas = agente.CONFIGURACION.system_instruction
    assert "Si analizar_video devuelve un error" in reglas
    assert "volver a intentarlo" in reglas


# ── SesionAgente: pausar y retomar, como lo usa la web ──

def test_la_sesion_se_pausa_para_preguntar_y_retoma_con_la_respuesta(
    gemini, vigia_falsa: list, video_valido: Path
) -> None:
    gemini(
        turno(pensamiento("Falta el video."), pide("pedir_informacion", pregunta="¿Qué video analizo?")),
        turno(pide("analizar_video")),
        turno(responde("Vigía detectó una pelea.")),
    )
    sesion = agente.SesionAgente("¿Hubo pelea?", None)

    situacion = sesion.avanzar()
    assert situacion["estado"] == "esperando_respuesta"
    assert situacion["pregunta"] == "¿Qué video analizo?"
    # Mientras espera, ya se ve lo que el agente pensó en el paso en curso
    assert situacion["bitacora"][0]["pensamiento"] == "Falta el video."
    assert vigia_falsa == []

    situacion = sesion.responder(str(video_valido))
    assert situacion["estado"] == "terminado"
    assert situacion["respuesta"] == "Vigía detectó una pelea."
    assert vigia_falsa == [str(video_valido)]


def test_la_sesion_se_pausa_para_aprobar_y_retoma_con_la_decision(
    gemini, registros_temporales: Path
) -> None:
    gemini(
        turno(pide("analizar_video")),
        turno(pide("registrar_incidente", resumen="Pelea en el pasillo.")),
        turno(responde("El supervisor rechazó el registro.")),
    )
    sesion = agente.SesionAgente("Revisa la grabación", "camara.avi")

    situacion = sesion.avanzar()
    assert situacion["estado"] == "esperando_aprobacion"
    assert situacion["propuesta"]["resumen"] == "Pelea en el pasillo."

    situacion = sesion.decidir(False)
    assert situacion["estado"] == "terminado"
    assert not (registros_temporales / "incidentes.jsonl").exists()
    assert "rechazado" in sesion.bitacora[1]["acciones"][0]["observacion"]


def test_al_retomar_termina_los_pedidos_que_quedaron_del_turno(gemini, vigia_falsa: list) -> None:
    falso = gemini(
        turno(pide("pedir_informacion", pregunta="¿Cámara?"), pide("analizar_video")),
        turno(responde("Listo.")),
    )
    sesion = agente.SesionAgente("¿Hubo pelea?", "camara.avi")

    assert sesion.avanzar()["estado"] == "esperando_respuesta"
    # El segundo pedido del turno todavía no se ejecutó
    assert vigia_falsa == []

    sesion.responder("la del pasillo")
    assert vigia_falsa == ["camara.avi"]
    assert [accion["herramienta"] for accion in sesion.bitacora[0]["acciones"]] == [
        "pedir_informacion",
        "analizar_video",
    ]
    # El modelo recibe las dos observaciones juntas, en un solo mensaje
    mensaje = falso.llamadas[1]["contents"][2]
    assert [parte.function_response.name for parte in mensaje.parts] == [
        "pedir_informacion",
        "analizar_video",
    ]


def test_no_se_puede_responder_si_el_agente_no_pregunto(gemini) -> None:
    gemini(turno(responde("Hola.")))
    sesion = agente.SesionAgente("Hola", None)
    sesion.avanzar()

    with pytest.raises(ValueError):
        sesion.responder("algo")
    with pytest.raises(ValueError):
        sesion.decidir(True)


def test_avanzar_sin_respuesta_no_vuelve_a_llamar_al_modelo(gemini) -> None:
    falso = gemini(turno(pide("pedir_informacion", pregunta="¿Qué video?")))
    sesion = agente.SesionAgente("¿Hubo pelea?", None)

    sesion.avanzar()
    situacion = sesion.avanzar()

    assert situacion["estado"] == "esperando_respuesta"
    assert len(falso.llamadas) == 1


def test_si_gemini_falla_un_rato_reintento_y_sigo(gemini) -> None:
    falso = gemini(caido(503), caido(429), turno(responde("Listo.")))

    situacion = agente.SesionAgente("Hola", None).avanzar()

    assert situacion["estado"] == "terminado"
    assert len(falso.llamadas) == 3


def test_si_gemini_no_vuelve_la_sesion_queda_viva_para_reintentar(gemini, vigia_falsa: list) -> None:
    gemini(turno(pide("analizar_video")), caido(503), caido(503), caido(503), turno(responde("Listo.")))
    sesion = agente.SesionAgente("¿Hubo pelea?", "camara.avi")

    situacion = sesion.avanzar()

    assert situacion["estado"] == "error"
    assert "Gemini no respondió" in situacion["error"]
    # El análisis ya hecho no se pierde ni se repite al reintentar
    assert len(situacion["bitacora"]) == 1
    assert sesion.reintentar()["estado"] == "terminado"
    assert len(vigia_falsa) == 1
    assert sesion.numero == 2


def test_si_gemini_rechaza_el_pedido_no_reintento(gemini) -> None:
    falso = gemini(caido(400))

    situacion = agente.SesionAgente("Hola", None).avanzar()

    assert situacion["estado"] == "error"
    assert "400" in situacion["error"]
    assert len(falso.llamadas) == 1


def test_no_se_puede_reintentar_sin_un_error(gemini) -> None:
    gemini(turno(responde("Listo.")))
    sesion = agente.SesionAgente("Hola", None)
    sesion.avanzar()

    with pytest.raises(ValueError):
        sesion.reintentar()


def test_la_terminal_no_se_cuelga_si_gemini_no_responde(gemini) -> None:
    gemini(caido(503), caido(503), caido(503))

    respuesta, _ = agente.ejecutar_agente("Hola", None, sin_preguntas, sin_aprobacion)

    assert respuesta.startswith("(Sin respuesta")


def test_la_bitacora_se_guarda_en_cada_pausa_y_se_completa_al_final(
    gemini, registros_temporales: Path
) -> None:
    gemini(
        turno(pide("analizar_video")),
        turno(pide("registrar_incidente", resumen="Pelea.")),
        turno(responde("Registrado.")),
    )
    sesion = agente.SesionAgente("¿Hubo pelea?", "camara.avi")
    sesion.avanzar()

    archivos = list((registros_temporales / "bitacoras").glob("*.json"))
    assert len(archivos) == 1
    pausa = json.loads(archivos[0].read_text(encoding="utf-8"))
    assert pausa["estado"] == "esperando_aprobacion"
    assert pausa["ruta"] == ["analizar_video"]

    sesion.decidir(True)

    # Es el mismo archivo, ahora con la sesión terminada
    assert list((registros_temporales / "bitacoras").glob("*.json")) == archivos
    final = json.loads(archivos[0].read_text(encoding="utf-8"))
    assert final["estado"] == "terminado"
    assert final["ruta"] == ["analizar_video", "registrar_incidente"]
    assert final["respuesta"] == "Registrado."


def test_los_errores_de_gemini_quedan_en_la_bitacora(gemini, registros_temporales: Path) -> None:
    gemini(caido(503), caido(503), caido(503))

    agente.SesionAgente("Hola", None).avanzar()

    archivo = next((registros_temporales / "bitacoras").glob("*.json"))
    registro = json.loads(archivo.read_text(encoding="utf-8"))
    assert registro["estado"] == "error"
    assert any("Gemini no respondió" in error for error in registro["errores"])
