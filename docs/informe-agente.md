# Informe técnico: agente de Vigía (segundo parcial)

Agente que revisa grabaciones de cámaras de seguridad en busca de peleas. Usa
Vigía, el modelo del primer parcial (`mobilenet_lstm`, modo `peleas`), y
Gemini (`gemini-3.5-flash-lite`) para decidir qué hacer en cada paso. Aplica
tres patrones: Tool Use, ReAct y Human in the Loop.

## Versión del proyecto base

- **Proyecto del primer parcial:** Vigía, del repositorio del grupo
  [`ary10220/Security`](https://github.com/ary10220/Security).
- **Versión base:** el commit `0bd7507` del 3 de noviembre de 2026 («Merge pull
  request #32», resultados en GPU, predicciones por clip y modos ASHEN). En este
  repositorio lo marca el tag `base-primer-parcial`.
- **Trabajo del segundo parcial:** todo lo que viene después de ese commit, en
  la rama `feat/agente-vigia`. Para ver solo lo que agregué:
  `git log base-primer-parcial..feat/agente-vigia`.

## Justificación de los patrones

El enunciado (§3) pide al menos dos patrones en un mismo caso de uso. Uso
tres. Los elegí con el árbol «¿Cuál uso?» del curso (diapositiva 68): **Tool
use como base**, **ReAct** porque el camino no se conoce de antemano y
**Human in the loop** porque hay una acción con riesgo.

### Por qué estos tres

- **Tool use: el modelo no puede ver el video.** Solo Vigía clasifica la
  grabación, y Gemini no debe inventar un veredicto. La diapositiva 12 lo
  recomienda para «datos actuales o privados» y para «actuar sobre sistemas».
  Así cumplo también el §2: el servicio del primer parcial es una herramienta
  del agente, y su resultado real entra al flujo principal.
- **ReAct: el siguiente paso depende de lo que se observa.** Falte o no el
  video, Vigía vea o no una pelea, Vigía responda o se caiga: cada caso lleva
  a un camino distinto. Encaja con lo que dice la diapositiva 24, «el camino
  depende de lo encontrado». Cubre además el §2 «Decisión durante la
  ejecución»: en cada paso el modelo decide si pide información
  (`pedir_informacion`), ejecuta una operación permitida (`analizar_video`,
  `registrar_incidente`) o responde con texto.
- **Human in the loop: Vigía se equivoca.** En los 400 clips de prueba,
  `mobilenet_lstm` acierta 73 %, y una regla que solo mira la resolución
  acierta 75 % (`docs/informe.md`, §5.2). Un falso positivo no debe convertirse
  solo en un incidente formal: el clip `fallo_falsa_alarma`, sin pelea, sale
  `suspicious` con 0,96 de confianza. La diapositiva 61 recomienda este patrón para acciones
  que exigen auditoría y «mientras se gana confianza».

### Por qué no los demás

| Patrón | Por qué no lo uso aquí |
|---|---|
| Planning / Plan-and-Execute | La tarea dura de 1 a 3 pasos; un plan previo no aporta nada que revisar. |
| Prompt chaining | El camino no es fijo: depende del video y del resultado de Vigía. |
| Router y especialistas | Hay un solo tipo de entrada (una grabación) y un solo flujo. |
| Paralelización | Se analiza un video por vez; no hay subtareas independientes. |
| CodeAct | No hay datos que procesar con código, y ejecutar código del modelo agrega riesgo sin beneficio. |

### Dónde interviene cada patrón

| Patrón | Qué hace en el agente | Dónde está en el código | Caso de la matriz |
|---|---|---|---|
| Tool use | Gemini solo ve tres fichas y pide herramientas por su nombre; mi código las ejecuta. `analizar_video` no tiene parámetros: así el modelo no puede inventar una ruta ni elegir otro modo. Valido el video antes de mandarlo a Vigía | Fichas: `agent/herramientas.py:45-92`. Ejecución: `agent/herramientas.py:117` (`analizar_video`), `:163` (`registrar_incidente`). Validación: `agent/herramientas.py:97` | C1 a C5 |
| ReAct | Ciclo pensamiento → acción → observación. Pido a Gemini el resumen de lo que pensó, ejecuto lo que pide y le devuelvo la observación. Corto a los 6 pasos y cierro con lo averiguado. Cada ejecución deja su bitácora | Ciclo: `agent/agente.py:165`. Pensamientos: `agent/agente.py:61`. Tope: `agent/agente.py:66` y cierre en `:317`. Bitácora: `agent/bitacora.py:27` | C3 (pregunta y después analiza), C5 (observa el error y responde) |
| Human in the loop | La política está en código, no la decide el modelo. Lecturas y preguntas corren solas; `registrar_incidente` espera al supervisor, que la aprueba, la corrige o la rechaza. La sesión se pausa (punto de control) y la web la retoma. La decisión vuelve al modelo como observación | Política: `agent/politica.py:19`. Decisión: `agent/politica.py:108`. Pausa: `agent/agente.py:104` (`SesionAgente`). Web: `api/agente.py:91` (`/aprobar`) | C1 (aprueba), C2 (rechaza), C6 (corrige) |

### Límites que reconozco

- **Corregir solo cambia el resumen.** El supervisor puede corregir el texto
  del incidente, pero no el veredicto ni la confianza: esos salen de Vigía y
  no los toca nadie.
- **Preguntar no pide permiso.** `pedir_informacion` es automática: es una
  pregunta sin riesgo. Así evito el error «pedir permiso para todo»
  (diapositiva 70).
- **Sesiones en memoria.** Si reinicio el servicio del agente, se pierden las
  sesiones abiertas. Las bitácoras y los incidentes sí quedan guardados en disco.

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
  para el resultado que vuelve a Gemini como observación, incluida la decisión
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
C1 a C5 son los cinco escenarios obligatorios. C6 es un caso extra: muestra
la tercera opción de Human in the loop, corregir.

Todas las corridas son reales. Las hice desde la web, en la pestaña
**06 Agente**, el 6 de diciembre de 2026 entre las 23:13 y las 23:53, con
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
| C6 | Caso extra: el supervisor corrige la acción propuesta | HITL (corrección) | «Me avisaron de una pelea en la entrada del local, revisa esta grabación» + `pelea_clara.avi`. El supervisor **corrige** el resumen y aprueba | El incidente se guarda con el texto del supervisor y el agente responde con esa versión | Ruta `analizar_video` → `registrar_incidente`. Vigía: `suspicious`, confianza 0,99. Observación: «El supervisor corrigió el resumen, lo aprobó y el incidente quedó guardado con su versión.» El incidente quedó con `corregido: true` y el agente citó el resumen corregido | [bitácora](evidencias/caso6_corregir_20261206_235254_274764.json), [incidente guardado](evidencias/caso6_incidente_corregido.jsonl), [captura](evidencias/caso6_corregir.png) | ✅ |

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

## Declaración de uso de inteligencia artificial

Usé asistentes de inteligencia artificial durante el desarrollo. Hay que
distinguir dos usos:

- **Gemini dentro del agente.** `gemini-3.5-flash-lite` es una pieza del
  producto: es el modelo que decide en cada paso del agente. No es un asistente
  de desarrollo.
- **Claude Code (Anthropic) como asistente de desarrollo.** Lo usé para:
  - estudiar el enunciado y las diapositivas, y elegir los patrones;
  - diseñar el flujo del agente y la separación entre el agente y Vigía;
  - escribir el código del agente, la API, la pestaña Agente del frontend y los
    tests, con pruebas que fallaban antes de cada cambio;
  - correr los cinco casos de la matriz desde la web y reunir la evidencia;
  - redactar este informe y el diagrama.

Las decisiones fueron mías: el caso de uso, los patrones, la acción que pasa
por aprobación humana, separar Vigía en su propio servicio y exigir que toda
demostración sea real. Revisé cada cambio antes de aprobar su commit, y puedo
explicar el código que entrego. Los mensajes de commit no llevan la firma del
asistente: esta sección es la que declara su uso.
