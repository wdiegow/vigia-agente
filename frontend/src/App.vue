<script setup>
import { computed, nextTick, onMounted, onUnmounted, ref } from 'vue'
import ProductLanding from './ProductLanding.vue'
import AnalizarTab from './tabs/AnalizarTab.vue'
import LoteTab from './tabs/LoteTab.vue'
import MetricasTab from './tabs/MetricasTab.vue'
import DatosTab from './tabs/DatosTab.vue'
import HistorialTab from './tabs/HistorialTab.vue'
import AgenteTab from './tabs/AgenteTab.vue'
import { useApi } from './composables/useApi.js'
import { useIncidentes } from './composables/useIncidentes.js'
import './vigia.css'

const tabs = [
  ['analizar', 'Analizar'], ['lote', 'Lote'], ['metricas', 'Métricas'],
  ['datos', 'Datos'], ['historial', 'Historial'], ['agente', 'Agente'],
]
const readView = () => window.location.hash.slice(1) || 'inicio'
const view = ref(readView())
const inStudio = computed(() => tabs.some(([key]) => view.value === key))
const visited = ref(inStudio.value)
const health = ref(null)
const modes = ref([])
const selectedMode = ref('peleas')
const currentMode = computed(() => modes.value.find(item => item.id === selectedMode.value))
const ready = computed(() => currentMode.value?.available === true)
const currentName = computed(() => tabs.find(([key]) => key === view.value)?.[1])

// Campanita: cuento los incidentes que el agente registró y el supervisor no vio
const { incidentes, nuevos, cargar: cargarIncidentes, marcarVistos } = useIncidentes()
const campanaAbierta = ref(false)
function alternarCampana() {
  campanaAbierta.value = !campanaAbierta.value
  if (campanaAbierta.value) marcarVistos()
}

// El hash permite volver a la portada con Atrás y compartir cada herramienta.
async function navigate() {
  view.value = readView()
  if (inStudio.value) visited.value = true
  await nextTick()
  const section = document.getElementById(view.value)
  if (section) section.scrollIntoView()
  else window.scrollTo(0, 0)
}
onMounted(async () => {
  window.addEventListener('hashchange', navigate)
  navigate()
  const api = useApi()
  const [healthResult, modesResult] = await Promise.allSettled([api.health(), api.modes()])
  health.value = healthResult.status === 'fulfilled' ? healthResult.value : null
  modes.value = modesResult.status === 'fulfilled' ? modesResult.value : []
  cargarIncidentes()
})
onUnmounted(() => window.removeEventListener('hashchange', navigate))
</script>

<template>
  <header id="inicio" class="mast"><div class="rail mast-inner">
    <a href="#inicio" class="wordmark" aria-label="Vigía, inicio"><svg viewBox="0 0 40 40" aria-hidden="true"><path d="M3 9l12 23h9L12 9zM18 9l8 15 9-15z" fill="currentColor"/></svg>Vigía<span>.</span></a>
    <nav class="top-links" aria-label="Producto"><a href="#metodo">Método</a><a href="#modelos">Modelos</a><a href="#datos">Datos</a></nav>
    <a class="top-cta" href="#analizar">Abrir consola ↗</a>
  </div></header>
  <main class="vigia-main">
    <div v-show="!inStudio"><ProductLanding /></div>
    <div v-if="visited" v-show="inStudio" class="studio rail">
      <a class="back-link" href="#inicio">← Volver a Vigía</a>
      <div class="studio-title"><div><span class="folio">CONSOLA / {{ view === 'agente' ? 'AGENTE' : 'VIDEO' }}</span><h1>{{ currentName }}</h1></div>
        <div class="studio-status">
        <div class="campana">
          <button type="button" class="campana-boton" :aria-expanded="campanaAbierta" :aria-label="nuevos ? `Incidentes: ${nuevos} sin ver` : 'Incidentes'" @click="alternarCampana">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 16V11a6 6 0 0 1 12 0v5l2 2H4zM10 20a2 2 0 0 0 4 0" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/></svg>
            <span v-if="nuevos" class="campana-numero">{{ nuevos }}</span>
          </button>
          <div v-if="campanaAbierta" class="campana-lista card">
            <span class="folio">INCIDENTES REGISTRADOS</span>
            <p v-if="!incidentes.length" class="muted">Todavía no hay incidentes.</p>
            <ul v-else><li v-for="incidente in incidentes.slice(0, 5)" :key="incidente.fecha"><strong>{{ incidente.video }}</strong><small>{{ new Date(incidente.fecha).toLocaleString('es-BO') }}</small></li></ul>
            <a href="#agente" @click="campanaAbierta = false">Ver en la pestaña Agente ↗</a>
          </div>
        </div>
        <div class="status-chip" :class="{ ready }" role="status"><strong>{{ currentMode?.label || 'API' }}</strong><span>{{ ready ? 'Modelo cargado' : health ? 'Modelo no disponible' : 'Sin conexión' }}</span></div>
        </div>
      </div>
      <nav class="app-tabs" aria-label="Herramientas"><a v-for="([key,label], index) in tabs" :key="key" :href="'#'+key" :aria-current="view === key ? 'page' : undefined"><small>0{{ index+1 }}</small>{{ label }}</a></nav>
      <AnalizarTab v-show="view === 'analizar'" v-model:mode="selectedMode" :modes="modes" :model-ready="ready" :mode-detail="currentMode?.detail || ''"/>
      <LoteTab v-show="view === 'lote'" v-model:mode="selectedMode" :modes="modes" :model-ready="ready" :mode-detail="currentMode?.detail || ''"/>
      <MetricasTab v-show="view === 'metricas'"/><DatosTab v-show="view === 'datos'"/><HistorialTab v-show="view === 'historial'"/><AgenteTab v-show="view === 'agente'"/>
    </div>
  </main>
  <footer class="endbar"><div class="rail"><a href="#inicio" class="footer-brand">Vigía.</a><span>Inteligencia de video · UAGRM</span><a href="#historial">Historial ↗</a></div></footer>
</template>
