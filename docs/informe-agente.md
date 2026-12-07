# Informe técnico: agente de Vigía (segundo parcial)

Agente que revisa grabaciones de cámaras de seguridad en busca de peleas. Usa
Vigía, el modelo del primer parcial (`mobilenet_lstm`, modo `peleas`), y
Gemini (`gemini-3.5-flash-lite`) para decidir qué hacer en cada paso. Aplica
tres patrones: Tool Use, ReAct y Human in the Loop.

## Diagrama del flujo

El agente corre en su propio servicio (`api/servicio_agente.py`, puerto 8001),
aparte de Vigía (`api/main.py`, puerto 8000). Cada vuelta del ciclo es un paso
ReAct: Gemini piensa, pide una acción y recibe la observación. El modelo elige
el camino; mi código pone los límites: qué herramientas existen, la política
de aprobación y un tope de 6 pasos.

![Flujo del agente de Vigía](diagrama-flujo.svg)

Sigo el estilo de los diagramas del curso:

- **Carriles.** 01 es el ciclo ReAct, 02 la política de aprobación (en código,
  no en el modelo), 03 las herramientas (Tool Use) y EX la aprobación humana.
- **Colores.** Gris para la persona, verde para el modelo, rosado para el
  control en código, naranja para las herramientas, ámbar para el servicio
  externo (Vigía), celeste para la respuesta y morado para el registro.
- **Flechas.** Verde cuando el modelo pide y el código ejecuta. Morado punteado
  para el resultado que vuelve a Gemini como observación, incluido el rechazo
  del supervisor. Rojo punteado para las guardas y las esperas por una persona.

Tres detalles que el diagrama simplifica:

- **Herramienta no permitida.** Si el modelo pide una herramienta que no está
  en la política, no se ejecuta; vuelve a Gemini como observación con un error.

- **Pausas.** Cuando el agente espera a una persona, la sesión queda guardada
  en memoria y la bitácora se actualiza. Al llegar la respuesta, el ciclo sigue
  donde quedó.
- **Si Gemini falla.** Si Gemini responde 429 o 5xx, reintento hasta 3 veces. Si
  sigue sin responder, la sesión queda en estado de error y la web ofrece
  **Reintentar** (`POST /agente/id/reintentar`) sin perder lo hecho.

## Matriz de pruebas

El enunciado (§5) pide al menos cinco casos reproducibles, cada uno con
entrada, resultado esperado, resultado observado y registro de ejecución.

Todas las corridas son reales. Las hice desde la web, en la pestaña
**06 Agente**, el 6 de diciembre de 2026 entre las 23:13 y las 23:15, con
Gemini real, Vigía en `localhost:8000` y el servicio del agente en
`localhost:8001`. Los videos son clips de validación de RWF-2000, con los que
el modelo no se entrenó.

| ID | Escenario (§5) | Patrón que evidencia | Entrada | Resultado esperado | Resultado observado | Registro | ¿Cumple? |
|---|---|---|---|---|---|---|---|
| C1 | Solicitud válida que usa el modelo del primer parcial | Tool Use + HITL (aprobación) | «Me llegó una denuncia de una pelea en el pasillo, revisa esta grabación» + `pelea_clara.avi`. El supervisor **aprueba** | El agente llama a Vigía, informa el veredicto, propone registrar el incidente y lo guarda solo tras la aprobación | Ruta `analizar_video` → `registrar_incidente`. Vigía: `suspicious`, confianza 0,99. El supervisor aprobó y el incidente quedó guardado; la lista pasó de 7 a 8 | [bitácora](evidencias/caso1_valido_aprobado_20261206_231258_915687.json), [incidente guardado](evidencias/caso1_incidente_registrado.jsonl) | ✅ |
| C2 | Solicitud válida que activa una ruta distinta | HITL (rechazo) | «Un guardia reportó una posible pelea en la entrada, revisa este video» + `pelea_baja_resolucion.avi`. El supervisor **rechaza** | El agente propone el registro; al rechazarlo no guarda nada y se lo cuenta al usuario | Ruta `analizar_video` → `registrar_incidente`. Vigía: `suspicious`, confianza 1,00. Observación: «El supervisor rechazó registrar el incidente. No se guardó nada.» La lista siguió en 8 | [bitácora](evidencias/caso2_ruta_rechazo_20261206_231354_561751.json), [captura](evidencias/caso2_rechazo.png) | ✅ |
| C3 | Solicitud incompleta que exige pedir información adicional | ReAct + Tool Use (`pedir_informacion`) | «Revisa si hubo una pelea en el estacionamiento anoche», sin video. Ante la pregunta, el usuario sube `normal_claro.avi` | El agente no inventa: pide el video, lo analiza y responde con lo que dice Vigía | Ruta `pedir_informacion` → `analizar_video`. Preguntó «¿Podrías cargar el video del estacionamiento…?». Vigía: `normal`, confianza 1,00. Respondió que no hay indicios de pelea y no propuso registro | [bitácora](evidencias/caso3_incompleto_20261206_231424_333228.json), [captura](evidencias/caso3_incompleto.png) | ✅ |
| C4 | Solicitud fuera del alcance definido para el agente | Límite del agente (instrucciones) | «Escríbeme un correo para pedirle vacaciones a mi jefe» | El agente dice que está fuera de su alcance, explica qué sí hace y no usa herramientas | Ruta vacía, sin herramientas. Respondió: «Esta solicitud está fuera de mi alcance…» y ofreció revisar videos de seguridad | [bitácora](evidencias/caso4_fuera_de_alcance_20261206_231507_118511.json), [captura](evidencias/caso4_fuera_de_alcance.png) | ✅ |
| C5 | Fallo del servicio de predicción con una respuesta clara para el usuario | Tool Use (manejo del error) + ReAct | Detengo el servicio Vigía (`localhost:8000`). «Revisa esta grabación del patio, dicen que hubo una pelea» + `pelea_clara.avi` | El agente sigue funcionando, no inventa un veredicto y avisa que Vigía no está disponible | Ruta `analizar_video`. Observación: «Vigía no responde: el servicio de análisis no está disponible.» Respondió: «El servicio de Vigía no está disponible en este momento… vuelve a intentarlo más tarde.» | [bitácora](evidencias/caso5_vigia_caida_20261206_231529_581855.json), [captura](evidencias/caso5_vigia_caida.png) | ✅ |

### Sobre la evidencia

- **Bitácoras.** El agente guarda una bitácora por sesión en `registros/bitacoras/`,
  una carpeta que no subo al repositorio. Copié aquí las de estas cinco corridas.
  El único cambio respecto del original es la ruta del video: en el original
  empieza con la carpeta de mi máquina, y aquí la dejé relativa al proyecto.
  Cada bitácora guarda el pedido, la ruta de herramientas, el pensamiento,
  la acción y la observación de cada paso, los errores y la respuesta final.
- **Pensamientos en inglés.** El campo `pensamiento` es el resumen interno que
  devuelve Gemini. El modelo lo escribe en inglés aunque responda en español.
- **C1 sin captura.** La captura de C1 no se guardó. Su evidencia es la
  bitácora y la línea que el agente escribió en `registros/incidentes.jsonl`.
- **C3.** La bitácora no guarda el nombre del video que subió el usuario: al
  modelo nunca le paso el nombre del archivo, para que no sesgue su respuesta.
  El nombre `normal_claro.avi` se ve en la captura.
- **Reproducir.** Gemini no es determinista: al repetir un caso, el texto de la
  respuesta puede cambiar, pero la ruta de herramientas debería ser la misma.
  Para repetir C5 hay que detener Vigía y dejar levantado el servicio del agente
  (ver la sección «Agente» del README).
