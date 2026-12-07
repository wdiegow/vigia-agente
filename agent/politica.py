"""Human in the Loop: toda acción que pide el modelo pasa por esta política antes de ejecutarse.

El agente propone, pero una persona decide. La política la escribo yo en
código, no la decide el modelo: las lecturas y las preguntas corren solas, y
la acción que cambia algo en el sistema espera la aprobación del supervisor.
"""

from typing import Callable

import httpx

from herramientas import analizar_video, procesar_respuesta, registrar_incidente

# Cada herramienta tiene un nivel. Si una herramienta no está acá, no se ejecuta
POLITICA = {
    "analizar_video": "automatico",
    "pedir_informacion": "automatico",
    "registrar_incidente": "aprobacion",
}


def ejecutar_herramienta(
    nombre: str,
    argumentos: dict,
    estado: dict,
    preguntar: Callable[[str], str],
    aprobar: Callable[[dict], bool],
) -> dict:
    """Ejecuto la herramienta que pidió el modelo, con los límites que pongo yo.

    Antes de ejecutar, miro la política: si la herramienta no está, no la
    ejecuto; si necesita aprobación, freno y le pregunto al supervisor.

    Args:
        nombre: Nombre de la herramienta que pidió el modelo.
        argumentos: Argumentos que mandó el modelo.
        estado: Video cargado y último análisis; lo actualizo acá.
        preguntar: Función para preguntarle al usuario.
        aprobar: Función para pedirle aprobación al supervisor.

    Returns:
        La observación para el modelo.
    """
    nivel = POLITICA.get(nombre)
    if nivel is None:
        # Si pide una herramienta que no está en la política, no la ejecuto
        return {"error": f"La herramienta {nombre} no está permitida."}

    if nombre == "analizar_video":
        if estado["video"] is None:
            # No exploto: le aviso al modelo y que él decida qué hacer
            return {"error": "Todavía no hay un video cargado."}
        try:
            estado["ultimo_analisis"] = analizar_video(estado["video"])
        except httpx.HTTPError as error:
            # Si Vigía no responde, se lo cuento al modelo en vez de cortar el programa
            return {"error": f"Vigía no respondió: {error}"}
        return estado["ultimo_analisis"]

    if nombre == "pedir_informacion":
        respuesta_usuario = preguntar(argumentos.get("pregunta", "")).strip()
        observacion, video_nuevo = procesar_respuesta(respuesta_usuario)
        if video_nuevo is not None:
            # Video nuevo: el análisis anterior ya no vale para este video
            estado["video"] = video_nuevo
            estado["ultimo_analisis"] = None
        return observacion

    # registrar_incidente: reviso que haya evidencia antes de molestar al supervisor
    if estado["ultimo_analisis"] is None:
        return {"error": "No hay un análisis de Vigía para respaldar el incidente."}
    propuesta = {
        "accion": nombre,
        "resumen": argumentos.get("resumen", ""),
        "veredicto": estado["ultimo_analisis"]["veredicto"],
        "confianza": estado["ultimo_analisis"]["confianza"],
    }
    # Human in the Loop: freno acá hasta que el supervisor decida
    if nivel == "aprobacion" and not aprobar(propuesta):
        return {"rechazado": "El supervisor rechazó registrar el incidente. No se guardó nada."}
    incidente = registrar_incidente(
        estado["video"], estado["ultimo_analisis"], propuesta["resumen"]
    )
    # Al modelo le confirmo el registro sin pasarle el nombre del video
    return {
        "registrado": "El supervisor aprobó y el incidente quedó guardado en el registro.",
        "fecha": incidente["fecha"],
    }
