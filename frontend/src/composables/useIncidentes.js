// Estado compartido de los incidentes registrados. Lo leen la campanita del
// encabezado y el panel de la pestaña Agente, así los dos muestran lo mismo.
import { computed, ref } from 'vue'
import { useApi } from './useApi.js'
import { noLeidos } from '../lib/agente.js'

const CLAVE_VISTOS = 'vigia-incidentes-vistos'

// Los guardo fuera de la función para que todos los componentes usen el mismo estado
const incidentes = ref([])
const total = ref(0)
const vistos = ref(Number(localStorage.getItem(CLAVE_VISTOS) ?? 0))

export function useIncidentes() {
  const api = useApi()

  /** Pido a la API la lista de incidentes. Si falla, dejo la que ya tenía. */
  async function cargar() {
    try {
      const datos = await api.incidentes()
      incidentes.value = datos.incidentes
      total.value = datos.total
    } catch {
      // Si la API está apagada, la campanita simplemente no cambia
    }
  }

  /** Marco todos como vistos: guardo el total en el navegador para no repetir el aviso. */
  function marcarVistos() {
    vistos.value = total.value
    localStorage.setItem(CLAVE_VISTOS, String(total.value))
  }

  return {
    incidentes,
    total,
    nuevos: computed(() => noLeidos(total.value, vistos.value)),
    cargar,
    marcarVistos,
  }
}
