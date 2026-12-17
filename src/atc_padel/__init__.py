"""Turnos libres de pádel en ATC Sports (atcsports.com.ar): cliente Python y servidor MCP."""

__version__ = "0.3.0"

from .core import (
    ATCClient,
    a_dataframe,
    buscar_turnos,
    filtrar_turnos,
    listar_zonas,
    normalizar_hora,
    obtener_clubes_por_zona,
    obtener_disponibilidad_club,
    parsear_fecha,
)

__all__ = [
    "ATCClient", "a_dataframe", "buscar_turnos", "filtrar_turnos", "listar_zonas",
    "normalizar_hora", "obtener_clubes_por_zona", "obtener_disponibilidad_club", "parsear_fecha",
]
