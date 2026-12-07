"""Servicio del agente: corre en su propio proceso, aparte de Vigía.

Vigía (api/main.py) es el servicio de predicción del primer parcial. El agente
lo llama por HTTP a la dirección de VIGIA_URL. Los separo para que una caída
de Vigía sea real: el agente sigue vivo y le explica al usuario qué pasó, en
vez de caerse junto con Vigía.

Arranque: uvicorn api.servicio_agente:app --port 8001
"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from api.agente import router as agente_router

app = FastAPI(
    title="Agente de Vigía",
    description="Conversa con el usuario, pide análisis a Vigía y propone incidentes.",
)

# El frontend (Vite) corre en otro puerto: sin CORS el navegador bloquea las llamadas
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(agente_router)
