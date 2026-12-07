<script setup>
// Pestaña Agente: el supervisor conversa con el agente de Vigía. El agente
// corre en el backend; acá solo muestro en qué quedó y le paso lo que pide:
// una respuesta (texto o video) o la decisión de aprobar, corregir o rechazar.
import { computed, nextTick, ref } from 'vue'
import { useApi } from '../composables/useApi.js'
import { useIncidentes } from '../composables/useIncidentes.js'
import { MAX_TEXTO, mensajeDelAgente, porcentaje, textoObservacion, textoVeredicto } from '../lib/agente.js'

const api = useApi()
const { incidentes, total, cargar } = useIncidentes()

const sesion = ref(null)
const situacion = ref(null)
const mensajes = ref([])
const texto = ref('')
const archivo = ref(null)
const cargando = ref(false)
const error = ref('')
const chat = ref(null)
const selectorArchivo = ref(null)
// Mientras el supervisor corrige, edito acá el resumen que propuso el agente
const corrigiendo = ref(false)
const resumenCorregido = ref('')

const estado = computed(() => situacion.value?.estado ?? 'nuevo')
const esperaAprobacion = computed(() => estado.value === 'esperando_aprobacion')
const falloGemini = computed(() => estado.value === 'error')
const bitacora = computed(() => situacion.value?.bitacora ?? [])
const indicacion = computed(() => ({
  nuevo: 'Describe qué pasó y qué grabación quieres revisar',
  esperando_respuesta: 'Responde al agente o adjunta el video',
  esperando_aprobacion: 'Esperando tu decisión…',
  terminado: 'Escribe un pedido nuevo para otra revisión',
  error: 'Reintenta o escribe un pedido nuevo',
})[estado.value])

/** Agrego un mensaje al chat y bajo hasta el final para que se vea. */
async function agregar(mensaje) {
  mensajes.value.push({ id: mensajes.value.length, ...mensaje })
  await nextTick()
  chat.value?.scrollTo({ top: chat.value.scrollHeight })
}

/** Guardo lo que devolvió la API y muestro lo que dijo el agente. */
async function mostrar(respuesta) {
  sesion.value = respuesta.sesion
  situacion.value = respuesta
  const mensaje = mensajeDelAgente(respuesta)
  if (mensaje) await agregar(mensaje)
}

/** Corro una llamada a la API mostrando que el agente está trabajando. */
async function conAgente(llamada) {
  cargando.value = true
  error.value = ''
  try {
    await mostrar(await llamada())
  } catch (falla) {
    error.value = falla.message
  } finally {
    cargando.value = false
  }
}

/** Mando el pedido o la respuesta, según en qué esté la sesión. */
async function enviar() {
  const pedido = texto.value.trim()
  const adjunto = archivo.value
  if (!pedido && !adjunto) {
    error.value = 'Escribe un mensaje o adjunta un video.'
    return
  }
  if (estado.value !== 'esperando_respuesta' && !pedido) {
    error.value = 'Escribe qué quieres que revise el agente.'
    return
  }
  await agregar({ de: 'usuario', texto: pedido, adjunto: adjunto?.name })
  texto.value = ''
  quitarArchivo()

  if (estado.value === 'esperando_respuesta') {
    await conAgente(() => api.responderAgente(sesion.value, { texto: pedido, archivo: adjunto }))
  } else {
    // Sin sesión o con la anterior terminada, abro una nueva
    mensajes.value = mensajes.value.slice(-1)
    await conAgente(() => api.iniciarAgente(pedido, adjunto))
  }
}

/** Le paso al agente la decisión del supervisor y actualizo la campanita. */
async function decidir(aprobado, resumen = null) {
  const decision = resumen ? `Corrijo el resumen y apruebo: «${resumen}»` : aprobado ? 'Apruebo el registro.' : 'Rechazo el registro.'
  await agregar({ de: 'usuario', texto: decision })
  corrigiendo.value = false
  await conAgente(() => api.aprobarAgente(sesion.value, aprobado, resumen))
  if (aprobado) await cargar()
}

/** Abro el resumen del agente para que el supervisor lo corrija antes de aprobar. */
function corregir() {
  resumenCorregido.value = situacion.value.propuesta.resumen
  corrigiendo.value = true
}

/** Le pido al agente que vuelva a intentar el paso en el que Gemini no respondió. */
async function reintentar() {
  await conAgente(() => api.reintentarAgente(sesion.value))
}

function elegirArchivo(evento) {
  archivo.value = evento.target.files?.[0] ?? null
  error.value = ''
}

function quitarArchivo() {
  archivo.value = null
  if (selectorArchivo.value) selectorArchivo.value.value = ''
}

const fecha = (valor) => new Date(valor).toLocaleString('es-BO', { dateStyle: 'short', timeStyle: 'short' })

cargar()
</script>

<template>
  <section class="tab-content agente">
    <div class="section-heading"><div><p class="eyebrow">Revisión de grabaciones</p><h2>Conversa con el agente</h2></div>
      <p class="muted">El agente usa Vigía para analizar y te pide aprobación antes de registrar un incidente.</p>
    </div>

    <div class="agente-grid">
      <div class="card agente-chat">
        <div ref="chat" class="agente-mensajes" aria-live="polite">
          <p v-if="!mensajes.length" class="muted">Por ejemplo: «Me llegó una denuncia de una pelea en el pasillo, revisa la grabación».</p>
          <div v-for="mensaje in mensajes" :key="mensaje.id" class="mensaje" :class="mensaje.de">
            <small v-if="mensaje.etiqueta">{{ mensaje.etiqueta }}</small>
            <p v-if="mensaje.texto">{{ mensaje.texto }}</p>
            <span v-if="mensaje.adjunto" class="adjunto">📎 {{ mensaje.adjunto }}</span>
          </div>

          <details v-if="bitacora.length" class="razonamiento">
            <summary>Razonamiento · {{ bitacora.length }} {{ bitacora.length === 1 ? 'paso' : 'pasos' }} (pensamiento → acción → observación)</summary>
            <p class="nota">El pensamiento es el resumen interno de Gemini; el modelo lo escribe en inglés aunque responda en español.</p>
            <ol>
              <li v-for="paso in bitacora" :key="paso.numero">
                <p v-if="paso.pensamiento" class="pensamiento">{{ paso.pensamiento }}</p>
                <p v-for="(accion, indice) in paso.acciones" :key="indice" class="accion">
                  <code>{{ accion.herramienta }}</code> → {{ textoObservacion(accion.observacion) }}
                </p>
              </li>
            </ol>
          </details>

          <div v-if="esperaAprobacion" class="aprobacion">
            <span class="folio">REQUIERE TU APROBACIÓN</span>
            <h3>Registrar incidente</h3>
            <textarea v-if="corrigiendo" v-model="resumenCorregido" rows="3" :maxlength="MAX_TEXTO"
              aria-label="Resumen corregido" />
            <p v-else>{{ situacion.propuesta.resumen }}</p>
            <p class="datos">Veredicto: <span class="badge" :class="situacion.propuesta.veredicto">{{ textoVeredicto(situacion.propuesta.veredicto) }}</span>
              · Confianza: <strong>{{ porcentaje(situacion.propuesta.confianza) }}</strong></p>
            <div v-if="corrigiendo" class="acciones">
              <button type="button" class="aprobar" :disabled="cargando || !resumenCorregido.trim()"
                @click="decidir(true, resumenCorregido.trim())">Aprobar corregido</button>
              <button type="button" :disabled="cargando" @click="corrigiendo = false">Cancelar</button>
            </div>
            <div v-else class="acciones">
              <button type="button" class="aprobar" :disabled="cargando" @click="decidir(true)">Aprobar</button>
              <button type="button" :disabled="cargando" @click="corregir">Corregir</button>
              <button type="button" :disabled="cargando" @click="decidir(false)">Rechazar</button>
            </div>
          </div>

          <div v-if="falloGemini && !cargando" class="fallo" role="alert">
            <p>{{ situacion.error }}</p>
            <button type="button" @click="reintentar">Reintentar</button>
          </div>

          <p v-if="cargando" class="muted pensando">El agente está trabajando…</p>
        </div>

        <form class="agente-entrada" @submit.prevent="enviar">
          <input v-model="texto" type="text" :maxlength="MAX_TEXTO" :placeholder="indicacion" :disabled="cargando || esperaAprobacion" aria-label="Mensaje para el agente">
          <label class="adjuntar" :class="{ inactivo: cargando || esperaAprobacion }" title="Adjuntar video (mp4, avi o mov)">
            📎<span class="sr-only">Adjuntar video</span>
            <input ref="selectorArchivo" type="file" accept=".mp4,.avi,.mov" :disabled="cargando || esperaAprobacion" @change="elegirArchivo">
          </label>
          <button type="submit" class="button" :disabled="cargando || esperaAprobacion">Enviar</button>
        </form>
        <p v-if="archivo" class="muted">Adjunto: {{ archivo.name }} <button type="button" class="link" @click="quitarArchivo">quitar</button></p>
        <p v-if="error" class="error" role="alert">{{ error }}</p>
      </div>

      <aside class="card agente-incidentes" aria-label="Incidentes registrados">
        <span class="folio">INCIDENTES · {{ total }}</span>
        <p v-if="!incidentes.length" class="muted">Todavía no hay incidentes registrados.</p>
        <ul v-else>
          <li v-for="incidente in incidentes" :key="incidente.fecha">
            <strong>{{ incidente.video }}</strong>
            <small>{{ fecha(incidente.fecha) }} · {{ porcentaje(incidente.confianza) }}</small>
          </li>
        </ul>
      </aside>
    </div>
  </section>
</template>
