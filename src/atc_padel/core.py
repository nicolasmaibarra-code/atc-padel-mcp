"""Cliente y lógica de búsqueda de turnos en ATC Sports (atcsports.com.ar).

Usa la API JSON pública que consume el propio sitio (``https://atcsports.io/api/v3``).
No requiere login ni tokens para consultar disponibilidad. No reserva ni paga.

Endpoints usados (ver ``docs/api.md``):

* ``GET /zones/suggestions?q=&country=AR``: autocompletado de localidades
  (devuelve ``geohash_9``).
* ``GET /availability/sportclubs?date_time=&sport_id=&geohash_9=``: clubes en un
  radio de ~20 km del punto, con los turnos libres en una ventana de ±90 min
  alrededor de ``date_time``. Es lo que usa la página de resultados del sitio.
* ``GET /availability/sportclubs/{id}?date=``: disponibilidad del club para todo
  el día, por cancha.
"""

from __future__ import annotations

import logging
import math
import re
import threading
import time
import unicodedata
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import requests

from .zonas import RADIO_BUSCADOR_KM, ZONAS

__all__ = [
    "API_BASE",
    "DEPORTES",
    "DURACIONES",
    "TIPOS_CANCHA",
    "WEB_BASE",
    "ATCClient",
    "Club",
    "ResultadoBusqueda",
    "Turno",
    "Zona",
    "a_dataframe",
    "buscar_turnos",
    "filtrar_turnos",
    "formatear_hora",
    "listar_zonas",
    "normalizar_hora",
    "normalizar_texto",
    "obtener_clubes_por_zona",
    "obtener_disponibilidad_club",
    "parsear_fecha",
    "resolver_zona",
]

log = logging.getLogger("atc_padel")

API_BASE = "https://atcsports.io/api/v3"
WEB_BASE = "https://atcsports.com.ar"
TZ = ZoneInfo("America/Argentina/Buenos_Aires")
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)

#: Deportes de ATC (id interno). Pádel es 7.
DEPORTES = {"padel": 7, "futbol": 1, "tenis": 2}
#: Duraciones que devuelve la API para pádel (minutos).
DURACIONES = (60, 90, 120, 30)
TIPOS_CANCHA = ("indistinto", "cubierta", "descubierta")
#: Semiancho de la ventana horaria del endpoint de búsqueda (minutos).
SEMIVENTANA_MIN = 90


# ---------------------------------------------------------------------------
# Normalización
# ---------------------------------------------------------------------------

def normalizar_texto(s: str) -> str:
    """Minúsculas, sin tildes y con espacios simples (para comparar nombres)."""
    s = unicodedata.normalize("NFKD", str(s))
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", s).strip().lower()


_HORA_RE = re.compile(
    r"^\s*(\d{1,2})(?:\s*[:.h]\s*(\d{2}))?\s*(?:hs?|hrs?|horas?)?\.?\s*(am|pm|a\.m\.|p\.m\.)?\s*$",
    re.IGNORECASE,
)


def normalizar_hora(valor: Any) -> int:
    """Convierte una hora a minutos desde la medianoche.

    Acepta ``"19:00"``, ``"19"``, ``"19hs"``, ``"19 hs"``, ``"19.30"``,
    ``"19h30"``, ``"7pm"``, ``"7:30 p.m."``, ``datetime.time`` o un entero (hora).
    """
    if valor is None or valor == "":
        raise ValueError("hora vacía")
    if hasattr(valor, "hour") and hasattr(valor, "minute"):
        return valor.hour * 60 + valor.minute
    if isinstance(valor, (int, float)) and not isinstance(valor, bool):
        h = int(valor)
        m = round((float(valor) - h) * 60)
    else:
        m_ = _HORA_RE.match(str(valor))
        if not m_:
            raise ValueError(f"hora no reconocida: {valor!r}")
        h, m = int(m_.group(1)), int(m_.group(2) or 0)
        ampm = (m_.group(3) or "").lower().replace(".", "")
        if ampm == "pm" and h < 12:
            h += 12
        elif ampm == "am" and h == 12:
            h = 0
    if not (0 <= h <= 24 and 0 <= m < 60) or (h == 24 and m > 0):
        raise ValueError(f"hora fuera de rango: {valor!r}")
    return h * 60 + m


def formatear_hora(minutos: int) -> str:
    return f"{minutos // 60:02d}:{minutos % 60:02d}"


def hoy() -> date:
    return datetime.now(TZ).date()


def parsear_fecha(valor: Any = None) -> date:
    """``None``/``"hoy"`` → hoy (hora de Argentina); ``"mañana"``; ``YYYY-MM-DD``; ``DD/MM/YYYY``; ``DD/MM``."""
    if valor is None or (isinstance(valor, str) and valor.strip() == ""):
        return hoy()
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    s = normalizar_texto(valor)
    if s == "hoy":
        return hoy()
    if s in ("manana", "mañana"):
        return hoy() + timedelta(days=1)
    if s in ("pasado manana", "pasado mañana"):
        return hoy() + timedelta(days=2)
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})", s)
    if m:
        d = date(hoy().year, int(m.group(2)), int(m.group(1)))
        return d if d >= hoy() else date(d.year + 1, d.month, d.day)
    raise ValueError(f"fecha no reconocida: {valor!r} (usá AAAA-MM-DD, DD/MM/AAAA, 'hoy' o 'mañana')")


def _normalizar_tipo(tipo: str | None) -> str:
    t = normalizar_texto(tipo or "indistinto")
    if t.startswith("cub") or t in ("techada", "indoor", "techo"):
        return "cubierta"
    if t.startswith("desc") or t in ("aire libre", "outdoor", "sin techo"):
        return "descubierta"
    if t in ("indistinto", "cualquiera", "todas", "ambas", ""):
        return "indistinto"
    raise ValueError(f"tipo de cancha no reconocido: {tipo!r} (cubierta, descubierta o indistinto)")


def _sport_id(deporte: str | int) -> int:
    if isinstance(deporte, int):
        return deporte
    k = normalizar_texto(deporte)
    if k not in DEPORTES:
        raise ValueError(f"deporte no soportado: {deporte!r} (opciones: {', '.join(DEPORTES)})")
    return DEPORTES[k]


def _distancia_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    p = math.pi / 180
    a = (math.sin((lat2 - lat1) * p / 2) ** 2
         + math.cos(lat1 * p) * math.cos(lat2 * p) * math.sin((lng2 - lng1) * p / 2) ** 2)
    return 2 * 6371.0 * math.asin(math.sqrt(a))


# ---------------------------------------------------------------------------
# Cliente HTTP
# ---------------------------------------------------------------------------

class ATCError(RuntimeError):
    pass


class ATCClient:
    """Cliente HTTP mínimo, secuencial y con pausa entre llamadas.

    ``delay``: segundos mínimos entre dos requests (por defecto 0,5 s).
    ``cache_ttl``: segundos que se reutiliza una respuesta idéntica (0 = sin caché).
    """

    def __init__(self, delay: float = 0.5, timeout: float = 20.0, reintentos: int = 2,
                 cache_ttl: float = 120.0, user_agent: str = USER_AGENT,
                 session: requests.Session | None = None, api_base: str = API_BASE):
        self.delay = delay
        self.timeout = timeout
        self.reintentos = reintentos
        self.cache_ttl = cache_ttl
        self.api_base = api_base.rstrip("/")
        self.session = session or requests.Session()
        self.session.headers.update({
            "User-Agent": user_agent,
            "Accept": "application/json",
            "Accept-Language": "es-AR,es;q=0.9",
            "Origin": WEB_BASE,
            "Referer": WEB_BASE + "/",
        })
        self._lock = threading.Lock()
        self._ultimo = 0.0
        self._cache: dict[tuple, tuple[float, Any]] = {}
        self.llamadas = 0

    def get(self, path: str, params: dict | None = None) -> Any:
        params = {k: v for k, v in (params or {}).items() if v is not None}
        clave = (path, tuple(sorted(params.items())))
        ahora = time.monotonic()
        if self.cache_ttl and clave in self._cache and ahora - self._cache[clave][0] < self.cache_ttl:
            return self._cache[clave][1]
        url = f"{self.api_base}/{path.lstrip('/')}"
        ultimo_error: Exception | None = None
        for intento in range(self.reintentos + 1):
            with self._lock:
                espera = self.delay - (time.monotonic() - self._ultimo)
                if espera > 0:
                    time.sleep(espera)
                self._ultimo = time.monotonic()
                self.llamadas += 1
            try:
                r = self.session.get(url, params=params, timeout=self.timeout)
                if r.status_code == 404:
                    raise ATCError(f"404 en {path}")
                if r.status_code == 429 or r.status_code >= 500:
                    raise requests.HTTPError(f"HTTP {r.status_code}", response=r)
                r.raise_for_status()
                datos = r.json()
                if self.cache_ttl:
                    self._cache[clave] = (time.monotonic(), datos)
                return datos
            except ATCError:
                raise
            except (requests.RequestException, ValueError) as e:
                ultimo_error = e
                if intento < self.reintentos:
                    time.sleep(1.5 * (2 ** intento))
        raise ATCError(f"falló GET {path} {params}: {ultimo_error}")

    # --- endpoints -------------------------------------------------------
    def sugerir_localidades(self, texto: str, pais: str = "AR") -> list[dict]:
        return self.get("zones/suggestions", {"q": texto, "country": pais}).get("zones", [])

    def buscar_cerca(self, geohash_9: str, fecha: date, minutos: int, sport_id: int) -> list[dict]:
        dt = f"{fecha.isoformat()}T{formatear_hora(min(minutos, 23 * 60 + 59))}"
        return self.get("availability/sportclubs",
                        {"date_time": dt, "sport_id": sport_id, "geohash_9": geohash_9}).get("sportclubs", [])

    def disponibilidad(self, club_id: str | int, fecha: date) -> dict:
        return self.get(f"availability/sportclubs/{club_id}", {"date": fecha.isoformat()})


# ---------------------------------------------------------------------------
# Modelos
# ---------------------------------------------------------------------------

@dataclass
class Club:
    id: str
    nombre: str
    permalink: str
    direccion: str
    localidad: str
    lat: float | None = None
    lng: float | None = None
    telefono: str | None = None

    @classmethod
    def desde_api(cls, c: dict) -> Club:
        loc = c.get("location") or {}
        return cls(
            id=str(c["id"]), nombre=(c.get("name") or "").strip(), permalink=c.get("permalink") or "",
            direccion=(loc.get("name") or "").strip(),
            localidad=((loc.get("zone") or {}).get("name") or "").strip(),
            lat=loc.get("lat"), lng=loc.get("lng"), telefono=c.get("phone"),
        )

    def link(self, fecha: date | None = None, hora: str | None = None, sport_id: int = 7) -> str:
        url = f"{WEB_BASE}/venues/{self.permalink}"
        q = []
        if fecha:
            q.append(f"dia={fecha.isoformat()}")
        if hora:
            q.append(f"horario={hora}")
        q.append(f"tipoDeporte={sport_id}")
        return url + "?" + "&".join(q)


@dataclass
class Turno:
    club: str
    direccion: str
    localidad: str
    cancha: str
    cubierta: bool | None
    fecha: str
    hora_inicio: str
    duracion_min: int
    precio: float | None
    moneda: str
    link: str
    club_id: str = ""
    cancha_id: str = ""
    superficie: str | None = None
    iluminacion: bool | None = None

    @property
    def tipo(self) -> str:
        return {True: "Cubierta", False: "Descubierta"}.get(self.cubierta, "s/d")

    def a_dict(self) -> dict:
        d = asdict(self)
        d["tipo"] = self.tipo
        return d


@dataclass
class Zona:
    nombre: str
    centros: dict[str, str]
    localidades: set[str] = field(default_factory=set)
    #: si se define, filtra por distancia al primer centro en vez de por localidad
    radio_km: float | None = None
    centro_latlng: tuple[float, float] | None = None

    def contiene(self, club: Club) -> bool:
        if self.radio_km is not None:
            if self.centro_latlng is None or club.lat is None or club.lng is None:
                return False
            return _distancia_km(*self.centro_latlng, club.lat, club.lng) <= self.radio_km
        return normalizar_texto(club.localidad) in self.localidades


@dataclass
class ResultadoBusqueda:
    parametros: dict
    turnos: list[Turno]
    clubes_consultados: list[Club]
    errores: list[str]
    localidades_no_clasificadas: dict[str, int]
    llamadas_api: int

    @property
    def clubes_con_disponibilidad(self) -> int:
        return len({t.club_id for t in self.turnos})

    def resumen(self) -> dict:
        return {
            "clubes_consultados": len(self.clubes_consultados),
            "clubes_con_disponibilidad": self.clubes_con_disponibilidad,
            "turnos_encontrados": len(self.turnos),
            "errores": len(self.errores),
            "llamadas_api": self.llamadas_api,
        }

    def mensaje(self) -> str:
        r = self.resumen()
        p = self.parametros
        rango = p["hora_desde"] if p["hora_desde"] == p["hora_hasta"] else f"{p['hora_desde']} a {p['hora_hasta']}"
        base = (f"{p['zona']} | {p['fecha']} | {rango} | {p['duracion_min']} min | {p['tipo_cancha']}: ")
        if not self.clubes_consultados:
            return base + "no se encontró ningún club en la zona (revisá la zona o la localidad)."
        if not self.turnos:
            return base + (f"se consultaron {r['clubes_consultados']} clubes y ninguno tiene turnos "
                           "libres con esos filtros.")
        return base + (f"{r['turnos_encontrados']} turnos en {r['clubes_con_disponibilidad']} de "
                       f"{r['clubes_consultados']} clubes consultados.")


# ---------------------------------------------------------------------------
# Zonas
# ---------------------------------------------------------------------------

def listar_zonas() -> list[dict]:
    return [{"zona": n, "centros": list(z["centros"]), "localidades": z["localidades"]}
            for n, z in ZONAS.items()]


_ALIAS = {
    "oeste": "GBA Oeste", "zona oeste": "GBA Oeste", "gba oeste": "GBA Oeste",
    "norte": "GBA Norte", "zona norte": "GBA Norte", "gba norte": "GBA Norte",
    "sur": "GBA Sur", "zona sur": "GBA Sur", "gba sur": "GBA Sur",
    "caba": "CABA", "capital": "CABA", "capital federal": "CABA",
    "ciudad de buenos aires": "CABA",
}


def resolver_zona(zona: str | Zona, client: ATCClient | None = None,
                  radio_km: float | None = None) -> Zona:
    """Devuelve una :class:`Zona`.

    Si ``zona`` es una zona predefinida (o un alias: "oeste", "zona norte", "capital"...)
    se usa su lista de localidades. Si no, se interpreta como una localidad
    ("Castelar", "Palermo"...): se resuelve con el autocompletado de ATC y se
    filtra por distancia (``radio_km``, 5 km por defecto).
    """
    if isinstance(zona, Zona):
        return zona
    clave = normalizar_texto(zona)
    nombre = _ALIAS.get(clave) or next((n for n in ZONAS if normalizar_texto(n) == clave), None)
    if nombre and radio_km is None:
        z = ZONAS[nombre]
        return Zona(nombre, dict(z["centros"]), {normalizar_texto(x) for x in z["localidades"]})
    client = client or ATCClient()
    sugerencias = client.sugerir_localidades(zona)
    if not sugerencias:
        raise ValueError(f"no se encontró la zona o localidad {zona!r}. Zonas: {', '.join(ZONAS)}")
    s = sugerencias[0]
    radio = float(radio_km if radio_km is not None else 5.0)
    radio = min(radio, RADIO_BUSCADOR_KM)
    lat, lng = _geohash_a_latlng(s["geohash_9"])
    return Zona(s.get("description") or zona, {s.get("main_text") or zona: s["geohash_9"]},
                radio_km=radio, centro_latlng=(lat, lng))


_BASE32 = "0123456789bcdefghjkmnpqrstuvwxyz"


def _geohash_a_latlng(gh: str) -> tuple[float, float]:
    lat, lng = [-90.0, 90.0], [-180.0, 180.0]
    par = True
    for ch in gh:
        bits = _BASE32.index(ch)
        for i in range(4, -1, -1):
            rng = lng if par else lat
            mid = (rng[0] + rng[1]) / 2
            if bits >> i & 1:
                rng[0] = mid
            else:
                rng[1] = mid
            par = not par
    return (lat[0] + lat[1]) / 2, (lng[0] + lng[1]) / 2


# ---------------------------------------------------------------------------
# Consultas
# ---------------------------------------------------------------------------

def _ventanas(desde: int, hasta: int) -> list[int]:
    """Horas de consulta cuyas ventanas de ±90 min cubren [desde, hasta]."""
    paso = 2 * SEMIVENTANA_MIN - 30  # se solapan 30 min por seguridad
    centros, t = [], desde + SEMIVENTANA_MIN
    while True:
        centros.append(min(t, 23 * 60 + 59))
        if t + SEMIVENTANA_MIN >= hasta or t >= 23 * 60 + 59:
            return centros
        t += paso


def _consultar_zona(client: ATCClient, zona: Zona, fecha: date, horas: Iterable[int],
                    sport_id: int, errores: list[str]) -> dict[str, dict]:
    """Llama al buscador desde cada centro y hora. Devuelve {club_id: club_api (slots acumulados)}."""
    clubes: dict[str, dict] = {}
    for hora in horas:
        for nombre_centro, gh in zona.centros.items():
            try:
                lista = client.buscar_cerca(gh, fecha, hora, sport_id)
            except Exception as e:  # noqa: BLE001 - se loguea y se sigue
                msg = f"búsqueda desde {nombre_centro} a las {formatear_hora(hora)}: {e}"
                log.warning(msg)
                errores.append(msg)
                continue
            for c in lista:
                cid = str(c["id"])
                if cid not in clubes:
                    clubes[cid] = {**c, "available_slots": list(c.get("available_slots") or []),
                                   "courts": dict(c.get("courts") or {})}
                else:
                    clubes[cid]["available_slots"].extend(c.get("available_slots") or [])
                    clubes[cid]["courts"].update(c.get("courts") or {})
    return clubes


def obtener_clubes_por_zona(zona: str | Zona, fecha: Any = None, deporte: str | int = "padel",
                            client: ATCClient | None = None,
                            radio_km: float | None = None) -> tuple[list[Club], dict[str, int]]:
    """Clubes de la zona que tienen el deporte. Devuelve (clubes, localidades_no_clasificadas)."""
    client = client or ATCClient()
    z = resolver_zona(zona, client, radio_km)
    errores: list[str] = []
    crudos = _consultar_zona(client, z, parsear_fecha(fecha), [12 * 60], _sport_id(deporte), errores)
    if errores and not crudos:
        raise ATCError("; ".join(errores))
    return _separar_por_zona(crudos, z)


def _separar_por_zona(crudos: dict[str, dict], z: Zona) -> tuple[list[Club], dict[str, int]]:
    clubes, fuera = [], {}
    todas = {normalizar_texto(l) for zz in ZONAS.values() for l in zz["localidades"]}
    for c in crudos.values():
        club = Club.desde_api(c)
        if z.contiene(club):
            clubes.append(club)
        elif z.radio_km is None and normalizar_texto(club.localidad) not in todas:
            fuera[club.localidad] = fuera.get(club.localidad, 0) + 1
    clubes.sort(key=lambda c: normalizar_texto(c.nombre))
    return clubes, fuera


def _turno(club: Club, cancha: dict, slot: dict, sport_id: int) -> Turno | None:
    inicio = slot.get("start") or ""
    try:
        dt = datetime.fromisoformat(inicio)
    except ValueError:
        return None
    precio = (slot.get("price") or {}).get("cents")
    hora = dt.strftime("%H:%M")
    return Turno(
        club=club.nombre, direccion=club.direccion, localidad=club.localidad,
        cancha=(cancha.get("name") or "").strip(),
        cubierta=cancha.get("is_roofed"),
        fecha=dt.date().isoformat(), hora_inicio=hora,
        duracion_min=int(slot.get("duration") or 0),
        precio=None if precio is None else precio / 100,
        moneda=(slot.get("price") or {}).get("currency") or "ARS",
        link=club.link(dt.date(), hora, sport_id),
        club_id=club.id, cancha_id=str(cancha.get("id") or slot.get("court_id") or ""),
        superficie=cancha.get("surface_type"), iluminacion=cancha.get("has_lighting"),
    )


def _turnos_de_busqueda(c: dict, sport_id: int) -> list[Turno]:
    club = Club.desde_api(c)
    canchas = c.get("courts") or {}
    out = []
    for s in c.get("available_slots") or []:
        cancha = canchas.get(str(s.get("court_id"))) or {"id": s.get("court_id")}
        if cancha.get("sport_ids") and str(sport_id) not in [str(x) for x in cancha["sport_ids"]]:
            continue
        t = _turno(club, cancha, s, sport_id)
        if t:
            out.append(t)
    return out


def obtener_disponibilidad_club(club: str | int | Club, fecha: Any = None,
                                deporte: str | int = "padel",
                                client: ATCClient | None = None) -> tuple[Club, list[Turno]]:
    """Todos los turnos libres del día para un club (por id numérico)."""
    client = client or ATCClient()
    sport_id = _sport_id(deporte)
    cid = club.id if isinstance(club, Club) else str(club)
    datos = client.disponibilidad(cid, parsear_fecha(fecha))
    info = Club.desde_api(datos)
    out = []
    for cancha in datos.get("available_courts") or []:
        if str(sport_id) not in [str(x) for x in cancha.get("sport_ids") or []]:
            continue
        for s in cancha.get("available_slots") or []:
            t = _turno(info, cancha, s, sport_id)
            if t:
                out.append(t)
    return info, out


def filtrar_turnos(turnos: Iterable[Turno], fecha: date, desde: int, hasta: int,
                   duracion_min: int | None, tipo_cancha: str = "indistinto") -> list[Turno]:
    tipo = _normalizar_tipo(tipo_cancha)
    vistos, out = set(), []
    for t in turnos:
        if t.fecha != fecha.isoformat():
            continue
        if not desde <= normalizar_hora(t.hora_inicio) <= hasta:
            continue
        if duracion_min and t.duracion_min != int(duracion_min):
            continue
        if tipo == "cubierta" and t.cubierta is not True:
            continue
        if tipo == "descubierta" and t.cubierta is not False:
            continue
        clave = (t.club_id, t.cancha_id, t.fecha, t.hora_inicio, t.duracion_min)
        if clave in vistos:
            continue
        vistos.add(clave)
        out.append(t)
    out.sort(key=lambda t: (t.fecha, t.hora_inicio, normalizar_texto(t.club), t.cancha, t.duracion_min))
    return out


def buscar_turnos(zona: str | Zona = "GBA Oeste", fecha: Any = None, hora_desde: Any = "19:00",
                  hora_hasta: Any = None, duracion_min: int | None = 90,
                  tipo_cancha: str = "indistinto", deporte: str | int = "padel",
                  modo: str = "rapido", radio_km: float | None = None,
                  client: ATCClient | None = None) -> ResultadoBusqueda:
    """Busca turnos libres.

    * ``hora_hasta`` vacío → hora de inicio exacta; si no, rango [desde, hasta] de
      **hora de inicio**.
    * ``duracion_min`` ``None`` → cualquier duración.
    * ``modo="rapido"``: usa el buscador por zona (pocas llamadas, una por centro y
      ventana de 3 h). ``modo="detallado"``: lista los clubes y pide la
      disponibilidad de cada uno (una llamada por club; más lento).
    """
    client = client or ATCClient()
    llamadas0 = client.llamadas
    f = parsear_fecha(fecha)
    desde = normalizar_hora(hora_desde)
    hasta = normalizar_hora(hora_hasta) if hora_hasta not in (None, "") else desde
    if hasta < desde:
        raise ValueError("hora_hasta tiene que ser posterior a hora_desde")
    tipo = _normalizar_tipo(tipo_cancha)
    sport_id = _sport_id(deporte)
    if duracion_min not in (None, "", 0):
        duracion_min = int(duracion_min)
    else:
        duracion_min = None
    z = resolver_zona(zona, client, radio_km)
    errores: list[str] = []

    crudos = _consultar_zona(client, z, f, _ventanas(desde, hasta), sport_id, errores)
    clubes, fuera = _separar_por_zona(crudos, z)
    turnos: list[Turno] = []
    if normalizar_texto(modo).startswith("det"):
        for club in clubes:
            try:
                _, ts = obtener_disponibilidad_club(club, f, sport_id, client)
                turnos.extend(ts)
            except Exception as e:  # noqa: BLE001
                msg = f"{club.nombre} (id {club.id}): {e}"
                log.warning(msg)
                errores.append(msg)
    else:
        ids = {c.id for c in clubes}
        for cid, c in crudos.items():
            if cid in ids:
                turnos.extend(_turnos_de_busqueda(c, sport_id))

    turnos = filtrar_turnos(turnos, f, desde, hasta, duracion_min, tipo)
    params = {"zona": z.nombre, "fecha": f.isoformat(), "hora_desde": formatear_hora(desde),
              "hora_hasta": formatear_hora(hasta), "duracion_min": duracion_min or "cualquiera",
              "tipo_cancha": tipo, "deporte": deporte, "modo": modo}
    return ResultadoBusqueda(params, turnos, clubes, errores, fuera, client.llamadas - llamadas0)


# ---------------------------------------------------------------------------
# pandas (opcional)
# ---------------------------------------------------------------------------

COLUMNAS = ["club", "direccion", "localidad", "cancha", "tipo", "fecha", "hora_inicio",
            "duracion_min", "precio", "moneda", "link"]


def a_dataframe(resultado: ResultadoBusqueda | Iterable[Turno]):
    """DataFrame ordenado por horario y club (requiere pandas)."""
    import pandas as pd

    turnos = resultado.turnos if isinstance(resultado, ResultadoBusqueda) else list(resultado)
    df = pd.DataFrame([t.a_dict() for t in turnos], columns=COLUMNAS + ["club_id", "cancha_id",
                                                                        "superficie", "iluminacion"])
    df = df[COLUMNAS + ["superficie", "club_id", "cancha_id"]]
    return df.sort_values(["fecha", "hora_inicio", "club", "cancha"], kind="stable").reset_index(drop=True)
