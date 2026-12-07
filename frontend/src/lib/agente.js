// Lógica de la pestaña Agente que no depende de Vue: traduzco lo que devuelve
// la API del agente a mensajes del chat. La separo para poder probarla sola.

const VEREDICTOS = { suspicious: 'sospechoso', normal: 'normal' }

/** Paso un veredicto de Vigía a palabras para el supervisor. */
export function textoVeredicto(veredicto) {
  return VEREDICTOS[veredicto] ?? veredicto
}

// Mismo tope que el backend (MAX_TEXTO en api/agente.py)
export const MAX_TEXTO = 1000

/** Paso una confianza de 0 a 1 a porcentaje entero. */
export function porcentaje(confianza) {
  return `${Math.round(confianza * 100)} %`
}

/**
 * Armo el mensaje que el agente le muestra al usuario según en qué quedó la sesión.
 * Si espera una aprobación o hubo un error, devuelvo null: eso lo muestro como
 * tarjeta, con sus botones, no como mensaje.
 */
export function mensajeDelAgente(situacion) {
  if (situacion.estado === 'esperando_respuesta') {
    return { de: 'agente', etiqueta: 'Agente · pregunta', texto: situacion.pregunta }
  }
  if (situacion.estado === 'terminado') {
    return { de: 'agente', etiqueta: 'Agente', texto: situacion.respuesta }
  }
  return null
}

/** Resumo en una línea lo que una herramienta le devolvió al agente. */
export function textoObservacion(observacion) {
  if (observacion == null) return 'Sin observación.'
  if (observacion.error) return `Error: ${observacion.error}`
  if (observacion.veredicto) {
    const tramos = observacion.tramos?.length ?? 0
    return `Vigía: ${textoVeredicto(observacion.veredicto)} · confianza ${porcentaje(observacion.confianza)} · ${tramos} tramos`
  }
  const texto = observacion.respuesta ?? observacion.registrado ?? observacion.rechazado
  return texto ?? JSON.stringify(observacion)
}

/** Cuento los incidentes que el supervisor todavía no vio en la campanita. */
export function noLeidos(total, vistos) {
  return Math.max(total - vistos, 0)
}
