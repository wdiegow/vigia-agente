"""Arranco el agente desde la terminal mientras desarrollo. En la entrega esto lo hace la web.

Uso: python -m agent.main "<pedido>" [video]
"""

import sys

from agent.agente import ejecutar_agente
from agent.herramientas import validar_video


def preguntar_en_terminal(pregunta: str) -> str:
    """Le muestro la pregunta del agente en la terminal y leo lo que escribe el usuario."""
    return input(f"Agente pregunta: {pregunta}\n> ")


def aprobar_en_terminal(propuesta: dict) -> tuple[bool, str | None]:
    """Le muestro al supervisor lo que propone el agente y espero su decisión.

    Returns:
        Si aprueba y, si corrige el resumen, su versión (o None).
    """
    print("\n⚠ El agente propone registrar un incidente:")
    print(f"  Resumen: {propuesta['resumen']}")
    print(f"  Vigía: {propuesta['veredicto']} (confianza {propuesta['confianza']:.0%})")
    decision = input("¿Apruebas, corriges o rechazas el registro? (a/c/r)\n> ").strip().lower()
    if decision == "c":
        return True, input("Escribe el resumen corregido:\n> ")
    return decision == "a", None


if __name__ == "__main__":
    # Recibo el pedido y, si lo hay, el video
    if len(sys.argv) not in (2, 3):
        print('Uso: python -m agent.main "<pedido>" [video]')
        sys.exit(1)
    pedido = sys.argv[1]
    video = sys.argv[2] if len(sys.argv) == 3 else None

    # Si el video de la terminal no sirve, sigo sin video y dejo que el agente lo pida
    if video is not None and (problema := validar_video(video)) is not None:
        print(f"Aviso: {problema} Sigo sin video.")
        video = None

    respuesta, _ = ejecutar_agente(pedido, video, preguntar_en_terminal, aprobar_en_terminal)
    print("\nGemini responde:", respuesta)
