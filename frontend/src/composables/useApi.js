import { AGENTE_URL, API_URL } from '../config.js'

// Cada servicio tiene su dirección y su aviso si no está levantado
const VIGIA = { url: API_URL, sinConexion: 'No se pudo conectar con la API. Inicia el backend en localhost:8000.' }
const AGENTE = {
  url: AGENTE_URL,
  sinConexion: 'No se pudo conectar con el agente. Inicia el servicio del agente en localhost:8001.',
}

async function request(path, options, servicio = VIGIA) {
  let response
  try {
    response = await fetch(`${servicio.url}${path}`, options)
  } catch {
    throw new Error(servicio.sinConexion)
  }
  if (!response.ok) {
    let detail
    try {
      detail = (await response.json()).detail
    } catch {
      detail = null
    }
    throw new Error(typeof detail === 'string' ? detail : `La API respondió ${response.status}.`)
  }
  return response.json()
}

export function useApi() {
  // Se envían FormData sin Content-Type manual para que el navegador agregue el boundary.
  return {
    health: () => request('/health'),
    modes: () => request('/modes'),
    metrics: (model) => request(`/metrics?model=${encodeURIComponent(model)}`),
    predict: (file, mode = 'peleas') => {
      const body = new FormData()
      body.append('file', file)
      body.append('mode', mode)
      return request('/predict', { method: 'POST', body })
    },
    predictBatch: (files, mode = 'peleas') => {
      const body = new FormData()
      for (const file of files) body.append('files', file)
      body.append('mode', mode)
      return request('/predict/batch', { method: 'POST', body })
    },
    preprocessingDemo: (videoId) =>
      request(`/preprocessing_demo?video_id=${encodeURIComponent(videoId)}`),
    // Agente: abro una sesión con el pedido y, si hay, la grabación
    iniciarAgente: (pedido, archivo) => {
      const body = new FormData()
      body.append('pedido', pedido)
      if (archivo) body.append('file', archivo)
      return request('/agente', { method: 'POST', body }, AGENTE)
    },
    // Le respondo al agente con texto o con un video, lo que haya pedido
    responderAgente: (sesion, { texto, archivo }) => {
      const body = new FormData()
      if (texto) body.append('texto', texto)
      if (archivo) body.append('file', archivo)
      return request(`/agente/${encodeURIComponent(sesion)}/responder`, { method: 'POST', body }, AGENTE)
    },
    // Le paso la decisión del supervisor; si corrigió, mando también su resumen
    aprobarAgente: (sesion, aprobado, resumen = null) =>
      request(`/agente/${encodeURIComponent(sesion)}/aprobar`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(resumen ? { aprobado, resumen } : { aprobado }),
      }, AGENTE),
    // Si Gemini no respondió, le pido al agente que intente ese paso otra vez
    reintentarAgente: (sesion) =>
      request(`/agente/${encodeURIComponent(sesion)}/reintentar`, { method: 'POST' }, AGENTE),
    incidentes: () => request('/incidentes', undefined, AGENTE),
  }
}
