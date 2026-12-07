# Detector de Comportamiento Sospechoso en Cámaras de Seguridad

Proyecto académico (Tópicos y Programación Avanzada, UAGRM, 8vo semestre):
sistema que analiza fragmentos de video de cámaras de seguridad y clasifica
si contienen comportamiento sospechoso (peleas, forcejeos, asaltos) o
actividad normal.

## Stack

- **Modelo:** MobileNetV2 pre-entrenado (ImageNet) como extractor de
  features + BiLSTM para la componente temporal. Transfer learning.
- **Entrenamiento:** PyTorch 2.3, torchvision.
- **Preprocesamiento:** OpenCV + NumPy. Se extraen 16 frames espaciados
  uniformemente por clip.
- **Backend:** FastAPI + Uvicorn.
- **Frontend:** Vue 3 + Vite.

## Estructura del repo

```
.
├── data/              # Datasets (contenido ignorado por git, ver data/README.md)
├── src/
│   ├── preprocessing/ # Extraccion y normalizacion de frames
│   └── models/        # Definicion del modelo y entrenamiento
├── api/               # Servicios FastAPI: Vigía (main.py) y el agente (servicio_agente.py)
├── agent/             # Agente del segundo parcial: ciclo ReAct, herramientas y política
├── frontend/          # Cliente Vue
├── registros/         # Incidentes, bitácoras y videos subidos al agente (ignorado por git)
├── notebooks/         # Exploracion y prototipos
├── tests/             # pytest
├── artifacts/         # Pesos entrenados (ignorados por git)
└── docs/              # Documentacion adicional
```

## Notebooks

| Notebook | Contenido |
|---|---|
| `01_explore_dataset.ipynb` | Metadatos de un video y muestreo de 16 frames. |
| `02_eda_datasets.ipynb` | EDA de los datasets: clases, integridad, duración, fps, resolución. Necesita los videos en `data/raw/`. |
| `03_comparar_frames.ipynb` | Comparación de 8, 16 y 32 frames (cobertura y costo). Lee la tabla que genera el 02 en `data/processed/`, así que se ejecuta después. |

## Instalación

```bash
# 1. Clonar
git clone https://github.com/wdiegow/vigia-agente.git
cd vigia-agente

# 2. Entorno virtual
python -m venv .venv
# Windows:
.venv\Scripts\activate
# Linux / macOS:
source .venv/bin/activate

# 3. Dependencias de Python (modelo, API y agente)
pip install -r requirements.txt

# 4. Configuración del agente: copiar la plantilla y poner la clave de Gemini
#    (https://aistudio.google.com/apikey). .env no se sube a git; la plantilla sí.
cp .env.example .env        # Windows: copy .env.example .env

# 5. Dependencias del frontend (Node.js; probado con la versión 24)
cd frontend && npm install && cd ..
```

**Pesos del modelo.** Vigía carga `artifacts/model_mobilenet_lstm.pt`. Los pesos
no se suben a git (ver [`CLAUDE.md`](CLAUDE.md)): hay que copiarlos en
`artifacts/` o entrenarlos con `python -m src.models.train` (comando completo en
[`docs/informe.md`](docs/informe.md) §4). Sin ellos, Vigía arranca con pesos
aleatorios, `/health` responde `model_loaded: false` y sus veredictos no sirven.

> **Versión de Python:** usar 3.10–3.12. `requirements.txt` fija
> `torch==2.3.1`, que no tiene instalador para Python 3.13/3.14. Con una versión
> más nueva de Python hay que instalar un torch más reciente (en la máquina de
> Grageda, con Python 3.14 y torch 2.14 en CPU, los tests pasan).

Para los notebooks de EDA hacen falta los videos en `data/raw/` (ver
[`data/README.md`](data/README.md)) y ejecutarlos en orden: 02 y luego 03.

## API

```bash
uvicorn api.main:app --reload
```

Abrir http://localhost:8000/docs para probar los endpoints desde el navegador.

| Método | Ruta | Qué hace |
|---|---|---|
| GET | `/health` | Estado de la API, si hay modelo entrenado (`model_loaded`) y `device` |
| GET | `/metrics` | Métricas de test de `artifacts/metrics_<modelo>.json` |
| POST | `/predict` | Video en el campo `file` (+ `threshold` opcional): veredicto y timeline por tramos de 2 s |
| POST | `/predict/clip` | Igual, solo entre `start_sec` y `end_sec` |
| GET | `/preprocessing_demo?video_id=...` | Los 16 frames extraídos de un video ya analizado, en base64 |

- Carga `artifacts/model_mobilenet_lstm.pt` (otro modelo con `MODEL_NAME=resnet_lstm`).
  Si no existe, arranca con pesos random y `/health` responde `model_loaded: false`.
- Rechaza con 400 un video vacío, que no sea `.mp4`/`.avi`/`.mov` o un umbral fuera de
  [0, 1]; con 413 uno de más de 100 MB o 2 minutos; con 415 un cuerpo que no sea multipart.

### Agente (segundo parcial)

El agente corre en su propio servicio, aparte de Vigía. Así, si Vigía se cae,
el agente sigue funcionando y le explica al usuario qué pasó.

Se usa desde la web. Hacen falta tres procesos, cada uno en su terminal y
desde la raíz del proyecto, con el entorno virtual activado:

```bash
uvicorn api.main:app --port 8000            # Vigía, el servicio de predicción
uvicorn api.servicio_agente:app --port 8001 # el agente
cd frontend && npm run dev                  # la web, en http://localhost:5173
```

Después abrir http://localhost:5173/#agente (pestaña **06 Agente**).

- El agente necesita `GEMINI_API_KEY` en `.env` (paso 4 de la instalación; ver `.env.example`).
- Busca a Vigía en `http://localhost:8000`. Para usar otra dirección, define `VIGIA_URL`.
- El frontend llama a Vigía en `http://localhost:8000` y al agente en `http://localhost:8001`.
  Para cambiarlos, define `VITE_API_URL` y `VITE_AGENTE_URL` en `frontend/.env.local`.
- Los incidentes aprobados quedan en `registros/incidentes.jsonl` y la bitácora de
  cada sesión en `registros/bitacoras/`. La carpeta se crea sola.
- Endpoints: `POST /agente`, `POST /agente/{sesion}/responder`, `POST /agente/{sesion}/aprobar`,
  `POST /agente/{sesion}/reintentar` y `GET /incidentes`.
- El informe del agente (patrones, diagrama, matriz de pruebas) está en
  [`docs/informe-agente.md`](docs/informe-agente.md).

## Tests

```bash
pytest                          # backend, modelo y agente (no llaman a Gemini ni a Vigía)
cd frontend && npm test         # frontend
```

## Equipo

Ver [`CONTRIBUCIONES.md`](CONTRIBUCIONES.md) para el detalle del aporte
de cada integrante.

- P1 — Ariany Claure
- P2 — Lorgio
- P3 — Diego
- P4 — Grageda

## Convenciones

- Reglas de código, Git y commits en [`CLAUDE.md`](CLAUDE.md).
- Commits en formato Conventional Commits (en español, título ≤60 chars).
- Nunca pushear directo a `main`: siempre PR desde una rama `feat/*` o
  `fix/*`.
