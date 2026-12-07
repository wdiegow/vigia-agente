"""Human in the Loop: toda acción que pide el modelo pasa por esta política antes de ejecutarse.

El agente propone, pero una persona decide. La política la escribo yo en
código, no la decide el modelo: las lecturas y las preguntas corren solas, y
la acción que cambia algo en el sistema espera al supervisor, que la aprueba,
la corrige o la rechaza.

Separo la decisión en pasos (revisar, aplicar_respuesta, aplicar_decision)
para que el ciclo pueda pausarse cuando necesita a una persona y retomarse
cuando la persona contesta. En la terminal la respuesta llega enseguida; en la
web puede llegar minutos después.
"""

import httpx

from agent.herramientas import analizar_video, procesar_respuesta, registrar_incidente

# Cada herramienta tiene un nivel. Si una herramienta no está acá, no se ejecuta
POLITICA = {
    "analizar_video": "automatico",
    "pedir_informacion": "automatico",
    "registrar_incidente": "aprobacion",
}


def motivo_de_vigia(respuesta: httpx.Response) -> str:
    """Armo el mensaje de error con lo que Vigía dijo, sin inventar nada.

    Args:
        respuesta: La respuesta de Vigía con código de error.

    Returns:
        El código y el detalle que devolvió Vigía, o solo el código si no mandó detalle.
    """
    try:
        detalle = respuesta.json().get("detail")
    except ValueError:
        detalle = None
    motivo = f"Vigía no pudo analizar el video (error {respuesta.status_code})"
    return f"{motivo}: {detalle}" if isinstance(detalle, str) else f"{motivo}."


def revisar(nombre: str, argumentos: dict, estado: dict) -> dict:
    """Miro la política y decido qué hacer con el pedido del modelo.

    Args:
        nombre: Nombre de la herramienta que pidió el modelo.
        argumentos: Argumentos que mandó el modelo.
        estado: Video cargado y último análisis; lo actualizo acá.

    Returns:
        Uno de tres resultados:
        {"tipo": "listo", "observacion": ...} si ya tengo la observación para el modelo,
        {"tipo": "preguntar", "pregunta": ...} si necesito una respuesta del usuario,
        {"tipo": "aprobar", "propuesta": ...} si necesito la decisión del supervisor.
    """
    nivel = POLITICA.get(nombre)
    if nivel is None:
        # Si pide una herramienta que no está en la política, no la ejecuto
        return listo({"error": f"La herramienta {nombre} no está permitida."})

    if nombre == "analizar_video":
        if estado["video"] is None:
            # No exploto: le aviso al modelo y que él decida qué hacer
            return listo({"error": "Todavía no hay un video cargado."})
        try:
            estado["ultimo_analisis"] = analizar_video(estado["video"])
        except httpx.HTTPStatusError as error:
            # Vigía respondió, pero con un error: le paso al modelo el motivo real
            return listo({"error": motivo_de_vigia(error.response)})
        except httpx.TransportError:
            # No hubo respuesta (caído, sin red o tardó demasiado): no corto el programa,
            # se lo cuento al modelo para que se lo explique al usuario
            return listo(
                {"error": "Vigía no responde: el servicio de análisis no está disponible."}
            )
        return listo(estado["ultimo_analisis"])

    if nombre == "pedir_informacion":
        return {"tipo": "preguntar", "pregunta": argumentos.get("pregunta", "")}

    # registrar_incidente: reviso que haya evidencia antes de molestar al supervisor
    if estado["ultimo_analisis"] is None:
        return listo({"error": "No hay un análisis de Vigía para respaldar el incidente."})
    propuesta = {
        "accion": nombre,
        "resumen": argumentos.get("resumen", ""),
        "veredicto": estado["ultimo_analisis"]["veredicto"],
        "confianza": estado["ultimo_analisis"]["confianza"],
    }
    # Human in the Loop: freno acá hasta que el supervisor decida
    return {"tipo": "aprobar", "propuesta": propuesta}


def aplicar_respuesta(estado: dict, respuesta_usuario: str) -> dict:
    """Recibo la respuesta del usuario a pedir_informacion y armo la observación.

    Si la respuesta es un video válido, pasa a ser el video cargado y el
    análisis anterior deja de valer.
    """
    observacion, video_nuevo = procesar_respuesta(respuesta_usuario.strip())
    if video_nuevo is not None:
        estado["video"] = video_nuevo
        estado["ultimo_analisis"] = None
    return observacion


def aplicar_decision(
    estado: dict, propuesta: dict, aprobado: bool, resumen: str | None = None
) -> dict:
    """Recibo la decisión del supervisor y, solo si aprueba, ejecuto la acción.

    Args:
        estado: Video cargado y último análisis.
        propuesta: Lo que propuso el agente.
        aprobado: Si el supervisor aprueba el registro.
        resumen: El resumen corregido por el supervisor, o None si no lo corrige.
            Si rechaza, no lo uso: no se guarda nada.

    Returns:
        La observación para el modelo.
    """
    if not aprobado:
        return {"rechazado": "El supervisor rechazó registrar el incidente. No se guardó nada."}
    # Si el supervisor deja el mismo texto, no lo cuento como corrección
    corregido = resumen is not None and resumen.strip() != propuesta["resumen"]
    resumen_final = resumen.strip() if corregido else propuesta["resumen"]
    incidente = registrar_incidente(
        estado["video"], estado["ultimo_analisis"], resumen_final, corregido
    )
    aviso = (
        "El supervisor corrigió el resumen, lo aprobó y el incidente quedó guardado con su versión."
        if corregido
        else "El supervisor aprobó y el incidente quedó guardado en el registro."
    )
    # Al modelo le confirmo el registro y el resumen final, sin pasarle el nombre del video
    return {"registrado": aviso, "resumen": resumen_final, "fecha": incidente["fecha"]}


def listo(observacion: dict) -> dict:
    """Envuelvo una observación que ya está lista para el modelo."""
    return {"tipo": "listo", "observacion": observacion}
