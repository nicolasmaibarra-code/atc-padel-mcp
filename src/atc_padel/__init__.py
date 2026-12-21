"""Turnos libres de pádel y otros deportes en ATC Sports (atcsports.com.ar): cliente Python y servidor MCP."""

__version__ = "0.5.3"

from .core import (
    ATCClient,
    a_dataframe,
    buscar_turnos,
    filtrar_turnos,
    listar_deportes,
    listar_zonas,
    normalizar_hora,
    obtener_clubes_por_zona,
    obtener_disponibilidad_club,
    parsear_fecha,
)

__all__ = [
    "ATCClient", "a_dataframe", "buscar_turnos", "filtrar_turnos",
    "listar_deportes", "listar_zonas",
    "normalizar_hora", "obtener_clubes_por_zona", "obtener_disponibilidad_club", "parsear_fecha",
]
