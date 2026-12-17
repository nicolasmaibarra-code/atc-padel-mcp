"""Servidor MCP (stdio) para consultar turnos libres en ATC Sports.

Solo lectura: busca disponibilidad; no reserva ni paga.
"""

from __future__ import annotations

import logging
import sys
from typing import Literal

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from . import __version__
from .core import (
    ZONAS,
    ATCClient,
    filtrar_turnos,
    normalizar_hora,
    obtener_clubes_por_zona,
    obtener_disponibilidad_club,
    parsear_fecha,
)
from .core import buscar_turnos as _buscar_turnos
from .core import listar_zonas as _listar_zonas

logging.basicConfig(stream=sys.stderr, level=logging.WARNING)

INSTRUCCIONES = f"""\
Consulta turnos libres de canchas (pádel por defecto) en ATC Sports (atcsports.com.ar), Argentina.
- Para «quiero jugar en X a tal hora» usá `buscar_turnos`. `zona` acepta una zona predefinida
  ({", ".join(ZONAS)}) o el nombre de una localidad/barrio (p. ej. "Castelar"), que se busca en
  un radio `radio_km` (5 km por defecto).
- Fechas: "hoy", "mañana", AAAA-MM-DD o DD/MM. Horas: "19", "19:30", "19hs", "7pm".
  Si el usuario da un rango ("entre 18 y 21") usá hora_desde y hora_hasta (hora de inicio).
- La duración cambia la disponibilidad y el precio: un club puede ofrecer 60 y 120 min a una
  hora y no 90. Precios en ARS por turno completo (no por persona).
- Mostrá los resultados como tabla: hora, club, localidad, cancha, cubierta/descubierta, precio, link.
- Esta herramienta no reserva: para reservar el usuario entra al link del club.
"""

mcp = MCPServer(
    name="atc-padel",
    title="ATC Sports: turnos de pádel",
    instructions=INSTRUCCIONES,
    version=__version__,
)

_client = ATCClient(delay=0.4, cache_ttl=120)
_LECTURA = ToolAnnotations(readOnlyHint=True, openWorldHint=True, idempotentHint=True)


def _err(e: Exception) -> dict:
    return {"error": str(e)}


@mcp.tool(title="Listar zonas", annotations=_LECTURA)
def listar_zonas() -> dict:
    """Zonas predefinidas (GBA Oeste, GBA Norte, GBA Sur, CABA) y las localidades que incluye cada una.

    También se puede buscar por cualquier localidad o barrio pasando su nombre como zona.
    """
    return {"zonas": _listar_zonas(),
            "nota": "Cualquier otra localidad se acepta como zona y se busca por radio (radio_km)."}


@mcp.tool(title="Buscar turnos libres", annotations=_LECTURA)
def buscar_turnos(
    zona: str = "GBA Oeste",
    fecha: str = "hoy",
    hora_desde: str = "19:00",
    hora_hasta: str | None = None,
    duracion_min: Literal[30, 60, 90, 120] | None = 90,
    tipo_cancha: Literal["indistinto", "cubierta", "descubierta"] = "indistinto",
    radio_km: float | None = None,
    deporte: Literal["padel", "futbol", "tenis"] = "padel",
    max_resultados: int = 80,
) -> dict:
    """Busca turnos libres en todos los clubes de una zona y devuelve la lista ordenada por hora y club.

    Args:
        zona: zona predefinida (ver listar_zonas) o nombre de localidad/barrio, p. ej. "Ramos Mejía".
        fecha: "hoy", "mañana", AAAA-MM-DD o DD/MM.
        hora_desde: hora de inicio buscada ("19", "19:30", "7pm").
        hora_hasta: si se indica, busca turnos que EMPIECEN entre hora_desde y hora_hasta.
        duracion_min: 30, 60, 90 o 120; None = cualquier duración.
        tipo_cancha: "cubierta", "descubierta" o "indistinto".
        radio_km: radio alrededor de la localidad (máx. 20). Si se pasa con una zona
            predefinida, se usa su primer centro.
        deporte: "padel" por defecto.
        max_resultados: tope de turnos devueltos (el resumen cuenta todos).
    """
    try:
        r = _buscar_turnos(zona=zona, fecha=fecha, hora_desde=hora_desde, hora_hasta=hora_hasta,
                           duracion_min=duracion_min, tipo_cancha=tipo_cancha, deporte=deporte,
                           radio_km=radio_km, client=_client)
    except Exception as e:  # noqa: BLE001
        return _err(e)
    turnos = [
        {k: v for k, v in t.a_dict().items() if k not in ("cubierta", "club_id", "cancha_id")}
        for t in r.turnos[:max_resultados]
    ]
    out = {
        "mensaje": r.mensaje(),
        "parametros": r.parametros,
        "resumen": r.resumen(),
        "turnos": turnos,
    }
    if len(r.turnos) > max_resultados:
        out["truncado"] = f"Se muestran {max_resultados} de {len(r.turnos)} turnos; acotá el horario o la zona."
    if r.errores:
        out["errores"] = r.errores
    if r.localidades_no_clasificadas:
        out["localidades_no_clasificadas"] = r.localidades_no_clasificadas
    return out


@mcp.tool(title="Disponibilidad de un club", annotations=_LECTURA)
def disponibilidad_club(
    club_id: str,
    fecha: str = "hoy",
    hora_desde: str | None = None,
    hora_hasta: str | None = None,
    duracion_min: Literal[30, 60, 90, 120] | None = None,
    tipo_cancha: Literal["indistinto", "cubierta", "descubierta"] = "indistinto",
    deporte: Literal["padel", "futbol", "tenis"] = "padel",
) -> dict:
    """Todos los turnos libres de un club en un día, por cancha. El club_id sale de buscar_clubes o buscar_turnos."""
    try:
        f = parsear_fecha(fecha)
        club, ts = obtener_disponibilidad_club(club_id, f, deporte, _client)
        desde = normalizar_hora(hora_desde) if hora_desde else 0
        hasta = normalizar_hora(hora_hasta) if hora_hasta else 24 * 60
        ts = filtrar_turnos(ts, f, desde, hasta, duracion_min, tipo_cancha)
    except Exception as e:  # noqa: BLE001
        return _err(e)
    return {
        "club": {"id": club.id, "nombre": club.nombre, "direccion": club.direccion,
                 "localidad": club.localidad, "telefono": club.telefono,
                 "link": club.link(f)},
        "fecha": f.isoformat(),
        "turnos": [{k: v for k, v in t.a_dict().items()
                    if k in ("cancha", "tipo", "hora_inicio", "duracion_min", "precio", "moneda", "superficie")}
                   for t in ts],
    }


@mcp.tool(title="Buscar clubes", annotations=_LECTURA)
def buscar_clubes(zona: str = "GBA Oeste", radio_km: float | None = None,
                  nombre: str | None = None,
                  deporte: Literal["padel", "futbol", "tenis"] = "padel") -> dict:
    """Lista los clubes de una zona (con id, dirección y link). Opcionalmente filtra por parte del nombre."""
    try:
        clubes, _ = obtener_clubes_por_zona(zona, None, deporte, _client, radio_km)
    except Exception as e:  # noqa: BLE001
        return _err(e)
    if nombre:
        from .core import normalizar_texto
        n = normalizar_texto(nombre)
        clubes = [c for c in clubes if n in normalizar_texto(c.nombre)]
    return {"cantidad": len(clubes),
            "clubes": [{"id": c.id, "nombre": c.nombre, "direccion": c.direccion,
                        "localidad": c.localidad, "link": c.link()} for c in clubes]}


def main() -> None:
    mcp.run("stdio")


if __name__ == "__main__":
    main()
