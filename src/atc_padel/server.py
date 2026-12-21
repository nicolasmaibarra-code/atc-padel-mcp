"""Servidor MCP (stdio) para consultar turnos libres en ATC Sports.

Solo lectura: busca disponibilidad; no reserva ni paga.
"""

from __future__ import annotations

import logging
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from . import __version__
from .core import (
    CATALOGO,
    PADEL_SINGLE,
    ZONAS,
    ATCClient,
    ATCError,
    _chequear_no_paso,
    _normalizar_duracion,
    _rango_horario,
    filtrar_turnos,
    formatear_hora,
    normalizar_texto,
    obtener_clubes_por_zona,
    obtener_disponibilidad_club,
    parsear_fecha,
    resolver_deporte,
)
from .core import buscar_turnos as _buscar_turnos
from .core import listar_deportes as _listar_deportes
from .core import listar_zonas as _listar_zonas

logging.basicConfig(stream=sys.stderr, level=logging.WARNING)
log = logging.getLogger("atc_padel.server")

INSTRUCCIONES = f"""\
Consulta turnos libres de canchas en ATC Sports (atcsports.com.ar), Argentina: pádel por defecto y
todos los demás deportes de ATC (tenis, fútbol, squash, básquet, vóley, pickleball, etc.).
- Para «quiero jugar en X a tal hora» usá `buscar_turnos`. `zona` acepta una zona predefinida
  ({", ".join(ZONAS)}) o el nombre de una localidad/barrio (p. ej. "Castelar"), que busca en
  5 km a la redonda más los clubes que declaran esa localidad (o solo por distancia, con `radio_km`).
- Fechas: "hoy", "mañana", "sábado", AAAA-MM-DD o DD/MM. ATC publica turnos hasta 7 días adelante. Horas: "19", "19:30", "19hs", "7pm".
  Si el usuario da un rango ("entre 18 y 21") usá hora_desde y hora_hasta (hora de inicio).
- Medianoche y madrugada: 00:00 de una fecha es el comienzo de ese día. «Mañana a la noche tarde,
  a las 0» = fecha de pasado mañana con hora 00:00. Un rango que cruza la medianoche se busca en
  dos llamadas (hasta las 24 de un día y desde las 0 del siguiente).
- Si la localidad que se resolvió (campo `parametros.zona`) no es la que quiso el usuario, repetí la
  búsqueda con «Localidad, Provincia» (p. ej. "San Martín, Mendoza").
- Deportes (parámetro `deporte`): {", ".join(d.nombre for d in CATALOGO)}. «Fútbol» y «Básquet»
  buscan en todos sus tipos; si el usuario dice «fútbol 5» o «básquet 3vs3», pasá el tipo.
  Ver `listar_deportes`.
- Pádel single (1 contra 1): pasá deporte="padel single". Busca en los dos lugares donde los clubes lo
  cargan: el deporte «Pádel single» y las canchas de «Pádel» que dicen single en el nombre. Si el
  usuario pide pádel común, los turnos con `deporte` «Pádel single» son canchas para 2: aclaralo.
- Si no se indica duración, se usa la habitual del deporte (pádel 90 min, tenis y fútbol 60…).
  La duración cambia disponibilidad y precio: un club puede ofrecer 60 y 120 min a una hora y no
  90; si no hay resultados, probá duracion_min=null (cualquier duración). Precios en ARS por turno
  completo (no por persona).
- Mostrá los resultados como tabla: hora, club, localidad, cancha, cubierta/descubierta, precio, link.
- Esta herramienta no reserva: para reservar el usuario entra al link del club.
"""

mcp = MCPServer(
    name="atc-padel",
    title="ATC Sports: turnos de pádel y otros deportes",
    instructions=INSTRUCCIONES,
    version=__version__,
)

# Timeout y reintentos acotados: si ATC no responde, el error tiene que llegar antes de que el
# cliente MCP corte la llamada.
_client = ATCClient(delay=0.4, cache_ttl=120, timeout=15, reintentos=1, cache_max_mb=32)
# Como mucho dos búsquedas a la vez: cada una puede armar decenas de MB de respuestas de ATC y en la
# nube hay 512 MB. Las demás esperan su turno (las llamadas a ATC ya son secuenciales igual).
_PESADAS = threading.BoundedSemaphore(2)
#: Segundos que puede tardar una herramienta, contando la espera de turno. Pasado eso devuelve lo que
#: tenga con un aviso, en vez de dejar que el cliente MCP corte la llamada sin respuesta.
LIMITE_S = 45
_HORA = str | int | float | None
_LECTURA = ToolAnnotations(readOnlyHint=True, openWorldHint=True, idempotentHint=True)


def _err(e: Exception) -> dict:
    msg = str(e)
    if isinstance(e, ATCError) and not msg.startswith("No se pudo consultar ATC"):
        msg = ("No se pudo consultar ATC Sports (atcsports.io): puede ser un problema de conexión o que "
               f"el servicio no esté respondiendo. Probá de nuevo en unos minutos. Detalle: {msg}")
    elif not isinstance(e, (ATCError, ValueError)):
        log.exception("error inesperado")
        msg = (f"Error inesperado ({type(e).__name__}: {msg}). Puede que ATC haya cambiado su API; si se "
               "repite, avisá en https://github.com/nicolasmaibarra-code/atc-padel-mcp/issues")
    return {"error": msg}


@contextmanager
def _turno_pesado() -> Iterator[float]:
    """Espera lugar para una búsqueda y devuelve el instante en que se le acaba el tiempo."""
    vence = time.monotonic() + LIMITE_S
    if not _PESADAS.acquire(timeout=LIMITE_S):
        raise ValueError("hay otras búsquedas en curso y no se liberó lugar a tiempo; probá de nuevo.")
    try:
        yield vence
    finally:
        _PESADAS.release()


@mcp.tool(title="Listar zonas", annotations=_LECTURA)
def listar_zonas() -> dict:
    """Zonas predefinidas (GBA Oeste, GBA Norte, GBA Sur, CABA) y las localidades que incluye cada una.

    También se puede buscar por cualquier localidad o barrio pasando su nombre como zona.
    """
    return {"zonas": _listar_zonas(),
            "nota": "Cualquier otra localidad se acepta como zona y se busca por radio (radio_km)."}


@mcp.tool(title="Listar deportes", annotations=_LECTURA)
def listar_deportes() -> dict:
    """Deportes de ATC Sports con su duración de turno habitual; las categorías dicen qué tipos incluyen."""
    return {"deportes": _listar_deportes()}


@mcp.tool(title="Buscar turnos libres", annotations=_LECTURA)
def buscar_turnos(
    zona: str = "GBA Oeste",
    fecha: str | int = "hoy",
    hora_desde: _HORA = "19:00",
    hora_hasta: _HORA = None,
    duracion_min: int | str | None = "auto",
    tipo_cancha: str = "indistinto",
    radio_km: float | None = None,
    deporte: str = "padel",
    max_resultados: int = 80,
) -> dict:
    """Busca turnos libres en todos los clubes de una zona y devuelve la lista ordenada por hora y club.

    Args:
        zona: zona predefinida (ver listar_zonas) o nombre de localidad/barrio, p. ej. "Ramos Mejía".
        fecha: "hoy", "mañana", "pasado mañana", día de la semana ("sábado"), AAAA-MM-DD o DD/MM.
        hora_desde: hora de inicio buscada ("19", "19:30", "7pm").
        hora_hasta: si se indica, busca turnos que EMPIECEN entre hora_desde y hora_hasta.
        duracion_min: minutos (60, 90, 120...); "auto" (por defecto) = la habitual del deporte;
            None = cualquier duración.
        tipo_cancha: "cubierta", "descubierta" o "indistinto".
        radio_km: solo clubes a esa distancia de la localidad (máx. 20). Sin indicarlo: 5 km más los
            clubes que declaran esa localidad. Con una zona predefinida se usa su primer centro.
        deporte: "padel" (por defecto), "tenis", "futbol", "futbol 5", "squash", "basquet",
            "voley", "pickleball"... (ver listar_deportes).
        max_resultados: tope de turnos devueltos, 1 a 300 (el resumen cuenta todos).
    """
    max_resultados = max(1, min(int(max_resultados), 300))
    try:
        with _turno_pesado() as vence:
            r = _buscar_turnos(zona=zona, fecha=fecha, hora_desde=hora_desde, hora_hasta=hora_hasta,
                               duracion_min=duracion_min, tipo_cancha=tipo_cancha, deporte=deporte,
                               radio_km=radio_km, client=_client, vence=vence)
    except Exception as e:  # noqa: BLE001
        return _err(e)
    turnos = [
        {k: v for k, v in t.a_dict().items() if k not in ("cubierta", "cancha_id")}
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
    club_id: str | int,
    fecha: str | int = "hoy",
    hora_desde: _HORA = None,
    hora_hasta: _HORA = None,
    duracion_min: int | str | None = None,
    tipo_cancha: str = "indistinto",
    deporte: str = "padel",
) -> dict:
    """Todos los turnos libres de un club en un día, por cancha.

    Args:
        club_id: id numérico del club (sale de buscar_clubes o buscar_turnos).
        fecha: igual que en buscar_turnos.
        hora_desde: desde qué hora de inicio (opcional; sin hora_hasta, hasta el final del día).
        hora_hasta: hasta qué hora de inicio (opcional).
        duracion_min: minutos; None (por defecto) = cualquier duración; "auto" = la habitual.
        tipo_cancha: "cubierta", "descubierta" o "indistinto".
        deporte: igual que en buscar_turnos.
    """
    try:
        f = parsear_fecha(fecha)
        desde, hasta = _rango_horario("0" if hora_desde in (None, "") else hora_desde,
                                      "24" if hora_hasta in (None, "") else hora_hasta)
        _chequear_no_paso(f, hasta)
        dep = resolver_deporte(deporte)
        duracion = _normalizar_duracion(duracion_min, dep)
        with _turno_pesado():
            club, ts = obtener_disponibilidad_club(club_id, f, dep, _client)
        ts = filtrar_turnos(ts, f, desde, hasta, duracion, tipo_cancha)
    except Exception as e:  # noqa: BLE001
        return _err(e)
    return {
        "mensaje": (f"{club.nombre} | {dep.nombre} | {f.isoformat()} | {formatear_hora(desde)} a "
                    f"{formatear_hora(hasta)} | {duracion or 'cualquiera'} min: "
                    + (f"{len(ts)} turnos libres." if ts else "sin turnos libres con esos filtros.")),
        "club": {"id": club.id, "nombre": club.nombre, "direccion": club.direccion,
                 "localidad": club.localidad, "telefono": club.telefono,
                 "link": club.link(f, sport_id=dep.id_link)},
        "fecha": f.isoformat(),
        "turnos": [{k: v for k, v in t.a_dict().items()
                    if k in ("deporte", "cancha", "tipo", "hora_inicio", "duracion_min", "precio", "moneda", "superficie")}
                   for t in ts],
    }


@mcp.tool(title="Buscar clubes", annotations=_LECTURA)
def buscar_clubes(zona: str = "GBA Oeste", radio_km: float | None = None,
                  nombre: str | None = None,
                  deporte: str = "padel") -> dict:
    """Lista los clubes de una zona que tienen el deporte (con id, dirección y link).

    Args:
        zona: zona predefinida o localidad/barrio, como en buscar_turnos.
        radio_km: radio alrededor de la localidad (máx. 20).
        nombre: filtra por parte del nombre del club (sin distinguir mayúsculas ni tildes).
        deporte: igual que en buscar_turnos.
    """
    errores: list[str] = []
    try:
        dep = resolver_deporte(deporte)
        with _turno_pesado() as vence:
            clubes, _ = obtener_clubes_por_zona(zona, None, dep, _client, radio_km, errores, vence)
    except Exception as e:  # noqa: BLE001
        return _err(e)
    if nombre:
        n = normalizar_texto(nombre)
        clubes = [c for c in clubes if n in normalizar_texto(c.nombre)]
    out = {"cantidad": len(clubes),
           "clubes": [{"id": c.id, "nombre": c.nombre, "direccion": c.direccion,
                       "localidad": c.localidad, "link": c.link(sport_id=dep.id_link)} for c in clubes]}
    if dep.id == PADEL_SINGLE:
        out["nota"] = ("Clubes con alguna cancha single libre mañana en los horarios revisados; uno que la "
                       "tenga toda ocupada puede no aparecer.")
    if errores:
        out["aviso"] = "Lista incompleta: algunas consultas a ATC fallaron."
        out["errores"] = errores
    return out


def main() -> None:
    mcp.run("stdio")


if __name__ == "__main__":
    main()
