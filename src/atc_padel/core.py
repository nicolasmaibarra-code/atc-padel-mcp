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

import json
import logging
import math
import os
import re
import threading
import time
import unicodedata
import zlib
from collections import OrderedDict
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import requests

from .deportes import (
    CATALOGO,
    PADEL,
    PADEL_SINGLE,
    Deporte,
    es_cancha_single,
    listar_deportes,
    nombre_deporte,
    resolver_deporte,
)
from .zonas import RADIO_BUSCADOR_KM, ZONAS

__all__ = [
    "API_BASE",
    "CATALOGO",
    "DEPORTES",
    "DURACIONES",
    "TIPOS_CANCHA",
    "WEB_BASE",
    "ATCClient",
    "Club",
    "Deporte",
    "ResultadoBusqueda",
    "Turno",
    "Zona",
    "a_dataframe",
    "buscar_turnos",
    "filtrar_turnos",
    "formatear_hora",
    "listar_deportes",
    "listar_zonas",
    "normalizar_hora",
    "normalizar_texto",
    "obtener_clubes_por_zona",
    "obtener_disponibilidad_club",
    "parsear_fecha",
    "resolver_deporte",
    "resolver_zona",
]

log = logging.getLogger("atc_padel")

#: Se puede cambiar con la variable de entorno ATC_API_BASE (sirve para pruebas).
API_BASE = os.environ.get("ATC_API_BASE", "https://atcsports.io/api/v3")
WEB_BASE = "https://atcsports.com.ar"
TZ = ZoneInfo("America/Argentina/Buenos_Aires")
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)

#: Deportes de ATC: nombre normalizado -> id (ver ``deportes.CATALOGO``, que tiene el detalle).
DEPORTES = {d.nombre: d.id for d in CATALOGO}
#: Tope de consultas a la API por búsqueda (cada una tarda ~0,5 s; el cliente MCP corta a los 60 s).
MAX_CONSULTAS = 48
#: Duraciones que devuelve la API para pádel (minutos).
DURACIONES = (60, 90, 120, 30)
TIPOS_CANCHA = ("indistinto", "cubierta", "descubierta")
#: Días hacia adelante con turnos publicados (relevado en diciembre de 2026: hoy + 7).
DIAS_PUBLICADOS = 7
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
    r"^\s*(\d{1,2})(?:(?:\s*[:.,h]\s*|\s+)(\d{2})(?::\d{2})?)?\s*(?:hs?|hrs?|horas?)?\.?\s*"
    r"(am|pm|a\.m\.|p\.m\.)?\s*$",
    re.IGNORECASE,
)


_HORAS_PALABRA = {"mediodia": 12 * 60, "medianoche": 0}


def normalizar_hora(valor: Any) -> int:
    """Convierte una hora a minutos desde la medianoche.

    Acepta ``"19:00"``, ``"19"``, ``"19hs"``, ``"19 hs"``, ``"19.30"``,
    ``"19h30"``, ``"19,30"``, ``"19 30"``, ``"19:30:00"``, ``"1930"``, ``"7pm"``, ``"7:30 p.m."``,
    ``"mediodía"``, ``"medianoche"`` (00:00), ``datetime.time`` o un número (hora).
    """
    if valor is None or (isinstance(valor, str) and not valor.strip()):
        raise ValueError("hora vacía")
    if isinstance(valor, str) and normalizar_texto(valor) in _HORAS_PALABRA:
        return _HORAS_PALABRA[normalizar_texto(valor)]
    if hasattr(valor, "hour") and hasattr(valor, "minute"):
        return valor.hour * 60 + valor.minute
    if isinstance(valor, (int, float)) and not isinstance(valor, bool):
        h = int(valor)
        m = round((float(valor) - h) * 60)
    elif m4 := re.fullmatch(r"\s*(\d{1,2})(\d{2})\s*(?:hs?|hrs?)?\.?\s*", str(valor), re.IGNORECASE):
        h, m = int(m4.group(1)), int(m4.group(2))  # "1930", "930hs"
    else:
        m_ = _HORA_RE.match(str(valor))
        if not m_:
            raise ValueError(f"hora no reconocida: {valor!r} (usá p. ej. '19', '19:30', '7pm' o 'mediodía')")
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


def ahora() -> datetime:
    """Fecha y hora actuales en Argentina."""
    return datetime.now(TZ)


def hoy() -> date:
    return ahora().date()


_DIAS = {"lunes": 0, "martes": 1, "miercoles": 2, "jueves": 3, "viernes": 4, "sabado": 5, "domingo": 6}
_FECHA_NUM = re.compile(r"(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2}|\d{4}))?")


def parsear_fecha(valor: Any = None) -> date:
    """Convierte una fecha.

    Acepta ``None``/``"hoy"`` (hoy en Argentina), ``"mañana"``, ``"pasado mañana"``, un día de la
    semana (``"sábado"``, ``"el viernes"``, ``"el próximo lunes"``: el próximo que caiga, hoy
    incluido salvo con «próximo»), ``AAAA-MM-DD`` (con o sin hora), ``DD/MM/AAAA``,
    ``DD/MM/AA``, ``DD-MM-AAAA`` y ``DD/MM`` (este año, o el que viene si ya pasó).
    """
    if valor is None or (isinstance(valor, str) and valor.strip() == ""):
        return hoy()
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    s = normalizar_texto(valor)
    if s == "hoy":
        return hoy()
    if s == "manana":
        return hoy() + timedelta(days=1)
    if s == "pasado manana":
        return hoy() + timedelta(days=2)
    dia = re.sub(r"^(el |la |este |esta )?(proximo |que viene )?", "", s).removesuffix(" que viene")
    if dia in _DIAS:
        delta = (_DIAS[dia] - hoy().weekday()) % 7
        if delta == 0 and ("proximo" in s or "que viene" in s):
            delta = 7
        return hoy() + timedelta(days=delta)
    if m := re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})(?:[t ]\d{1,2}:\d{2}.*)?", s):
        a, me, d = (int(x) for x in m.groups())
    elif m := _FECHA_NUM.fullmatch(s):
        d, me = int(m.group(1)), int(m.group(2))
        a = int(m.group(3)) if m.group(3) else None
        if a is not None and a < 100:
            a += 2000
    else:
        raise ValueError(f"fecha no reconocida: {valor!r} (usá AAAA-MM-DD, DD/MM, un día de la semana, "
                         "'hoy' o 'mañana')")
    try:
        if a is None:
            f = date(hoy().year, me, d)
            return f if f >= hoy() else date(f.year + 1, me, d)
        return date(a, me, d)
    except ValueError:
        raise ValueError(f"fecha inválida: {valor!r} (ese día no existe)") from None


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
    """Id de ATC del deporte (para una categoría como «Fútbol», el de la categoría)."""
    return resolver_deporte(deporte).id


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
    ``cache_max_mb``: tope de la caché. Guarda el JSON comprimido (no los objetos de Python, que
    ocupan de 5 a 10 veces más), borra lo vencido y, si se pasa del tope, lo más viejo. Importa en
    el servidor HTTP, que corre días seguidos con 512 MB.
    """

    def __init__(self, delay: float = 0.5, timeout: float = 20.0, reintentos: int = 2,
                 cache_ttl: float = 120.0, user_agent: str = USER_AGENT,
                 session: requests.Session | None = None, api_base: str = API_BASE,
                 cache_max_mb: float = 32.0):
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
        self._cache: OrderedDict[tuple, tuple[float, bytes]] = OrderedDict()
        self._cache_bytes = 0
        self._cache_max = int(cache_max_mb * 1024 * 1024)
        self._cache_lock = threading.Lock()
        self.llamadas = 0

    def _cache_leer(self, clave: tuple) -> Any | None:
        if not self.cache_ttl:
            return None
        with self._cache_lock:
            self._cache_purgar()
            entrada = self._cache.get(clave)
            if entrada is None or time.monotonic() - entrada[0] >= self.cache_ttl:
                return None
            comprimido = entrada[1]
        return json.loads(zlib.decompress(comprimido))

    def _cache_guardar(self, clave: tuple, crudo: bytes) -> None:
        if not self.cache_ttl:
            return
        comprimido = zlib.compress(crudo, 1)
        if len(comprimido) > self._cache_max:
            return
        with self._cache_lock:
            viejo = self._cache.pop(clave, None)
            if viejo:
                self._cache_bytes -= len(viejo[1])
            self._cache[clave] = (time.monotonic(), comprimido)
            self._cache_bytes += len(comprimido)
            self._cache_purgar()
            while self._cache_bytes > self._cache_max and self._cache:
                _, (_, b) = self._cache.popitem(last=False)
                self._cache_bytes -= len(b)

    def _cache_purgar(self) -> None:
        """Borra lo vencido (con el lock tomado). El orden de inserción es el de antigüedad."""
        ahora = time.monotonic()
        while self._cache:
            clave, (t, b) = next(iter(self._cache.items()))
            if ahora - t < self.cache_ttl:
                break
            del self._cache[clave]
            self._cache_bytes -= len(b)

    def get(self, path: str, params: dict | None = None) -> Any:
        params = {k: v for k, v in (params or {}).items() if v is not None}
        clave = (path, tuple(sorted(params.items())))
        en_cache = self._cache_leer(clave)
        if en_cache is not None:
            return en_cache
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
                if r.status_code >= 400:  # pedido rechazado: reintentar no cambia nada
                    raise ATCError(f"HTTP {r.status_code} en {path}")
                datos = r.json()
                self._cache_guardar(clave, r.content)
                return datos
            except ATCError:
                raise
            except (requests.RequestException, ValueError) as e:
                ultimo_error = e
                if intento < self.reintentos:
                    time.sleep(1.5 * (2 ** intento))
        raise ATCError(f"no se pudo consultar {path}: {ultimo_error}")

    # --- endpoints -------------------------------------------------------
    def sugerir_localidades(self, texto: str, pais: str = "AR") -> list[dict]:
        return self.get("zones/suggestions", {"q": texto, "country": pais}).get("zones", [])

    def buscar_cerca(self, geohash_9: str, fecha: date, minutos: int, sport_id: int) -> list[dict]:
        dt = f"{fecha.isoformat()}T{formatear_hora(min(minutos, 23 * 60 + 59))}"
        return self.get("availability/sportclubs",
                        {"date_time": dt, "sport_id": sport_id, "geohash_9": geohash_9}).get("sportclubs", [])

    def disponibilidad(self, club_id: str | int, fecha: date) -> dict:
        cid = str(club_id).strip()
        if not cid.isdigit():
            raise ValueError(f"club_id inválido: {club_id!r}. Es el número de id del club "
                             "(lo devuelven buscar_clubes y buscar_turnos), no el nombre.")
        try:
            return self.get(f"availability/sportclubs/{cid}", {"date": fecha.isoformat()})
        except ATCError as e:
            if str(e).startswith("404"):
                raise ValueError(f"no existe un club con id {cid}") from None
            raise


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

    def link(self, fecha: date | None = None, hora: str | None = None,
             sport_id: int | None = 7) -> str:
        url = f"{WEB_BASE}/venues/{self.permalink}"
        q = []
        if fecha:
            q.append(f"dia={fecha.isoformat()}")
        if hora:
            q.append(f"horario={hora}")
        if sport_id is not None:
            q.append(f"tipoDeporte={sport_id}")
        return url + ("?" + "&".join(q) if q else "")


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
    deporte: str = ""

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
    #: si se define, filtra por distancia al primer centro (y suma los clubes de ``localidades``, si hay)
    radio_km: float | None = None
    centro_latlng: tuple[float, float] | None = None

    def contiene(self, club: Club) -> bool:
        en_localidad = normalizar_texto(club.localidad) in self.localidades
        if self.radio_km is not None and not en_localidad:
            if self.centro_latlng is None or club.lat is None or club.lng is None:
                return False
            return _distancia_km(*self.centro_latlng, club.lat, club.lng) <= self.radio_km
        return en_localidad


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
        aviso = (" ATENCIÓN: resultado incompleto, algunas consultas a ATC fallaron o no llegaron a hacerse; "
                 "puede haber más turnos.") if self.errores else ""
        return self._mensaje() + aviso

    def _mensaje(self) -> str:
        r = self.resumen()
        p = self.parametros
        rango = p["hora_desde"] if p["hora_desde"] == p["hora_hasta"] else f"{p['hora_desde']} a {p['hora_hasta']}"
        dep = p.get("deporte", "Pádel")
        base = f"{dep} | {p['zona']} | {p['fecha']} | {rango} | {p['duracion_min']} min | {p['tipo_cancha']}: "
        n_cl = r["clubes_consultados"]
        clubes = f"{n_cl} club{'es' if n_cl != 1 else ''}"
        if not self.clubes_consultados:
            return base + (f"no hay clubes de {dep} en ATC en esa zona. Si la zona es correcta, probá un "
                           "radio mayor (radio_km) u otra zona.")
        if not self.turnos:
            verbo = "se consultó" if n_cl == 1 else "se consultaron"
            ninguno = "no tiene" if n_cl == 1 else "ninguno tiene"
            de = ("de Pádel (los clubes suelen cargar ahí la cancha single)"
                  if dep == nombre_deporte(PADEL_SINGLE) else f"de {dep}")
            que = "turnos de single libres" if dep == nombre_deporte(PADEL_SINGLE) else "turnos libres"
            msg = f"{verbo} {clubes} {de} y {ninguno} {que} con esos filtros."
            sugerencias = []
            if p["duracion_min"] != "cualquiera":
                sugerencias.append("con cualquier duración (los clubes ofrecen distintas)")
            if p["hora_desde"] == p["hora_hasta"]:
                sugerencias.append("con un rango horario")
            if sugerencias:
                msg += " Probá " + " o ".join(sugerencias) + "."
            if date.fromisoformat(p["fecha"]) > hoy() + timedelta(days=DIAS_PUBLICADOS):
                msg += (f" Ojo: los clubes suelen publicar turnos con hasta {DIAS_PUBLICADOS} días de "
                        "anticipación, así que para esa fecha probablemente todavía no hay nada cargado.")
            return base + msg + self._nota_madrugada()
        con = r["clubes_con_disponibilidad"]
        return base + f"{r['turnos_encontrados']} turnos en {con} de {clubes} consultados." + self._nota_madrugada()

    def _nota_madrugada(self) -> str:
        """Aviso cuando se pide la madrugada: «00:00 del 18» es la noche que empieza al terminar el 17."""
        p = self.parametros
        if p["hora_desde"] >= "06:00" or p["hora_hasta"] > "06:00":  # un rango amplio no es ambiguo
            return ""
        anterior = date.fromisoformat(p["fecha"]) - timedelta(days=1)
        return (f" Ojo: de 00:00 a 06:00 del {p['fecha']} es la madrugada que sigue a la noche del "
                f"{anterior.isoformat()}; si buscás la noche de ese día, usá la fecha siguiente.")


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
    filtra por distancia. Sin ``radio_km`` entran los clubes a menos de 5 km y también los que
    declaran esa localidad: en una ciudad grande muchos quedan más lejos del centro (en Córdoba, 22 de
    35). Con ``radio_km`` vale solo la distancia.
    """
    if isinstance(zona, Zona):
        return zona
    if not str(zona).strip():
        raise ValueError(f"falta la zona. Zonas predefinidas: {', '.join(ZONAS)}; o una localidad/barrio.")
    radio = None
    if radio_km is not None:
        radio = float(radio_km)
        if radio <= 0:
            raise ValueError("radio_km tiene que ser mayor que 0")
        radio = min(radio, RADIO_BUSCADOR_KM)
    clave = normalizar_texto(zona)
    nombre = _ALIAS.get(clave) or next((n for n in ZONAS if normalizar_texto(n) == clave), None)
    if nombre:
        z = ZONAS[nombre]
        if radio is None:
            return Zona(nombre, dict(z["centros"]), {normalizar_texto(x) for x in z["localidades"]})
        centro, gh = next(iter(z["centros"].items()))
        return Zona(f"{centro} ({nombre}), radio {radio:g} km", {centro: gh},
                    radio_km=radio, centro_latlng=_geohash_a_latlng(gh))
    client = client or ATCClient()
    sugerencias = client.sugerir_localidades(zona)
    if not sugerencias:
        raise ValueError(f"no se encontró la zona o localidad {zona!r}. Zonas: {', '.join(ZONAS)}")
    s = _elegir_sugerencia(sugerencias, clave)
    nombre_loc = s.get("main_text") or zona
    localidades = {normalizar_texto(nombre_loc)} if radio is None else set()
    radio = radio if radio is not None else 5.0
    lat, lng = _geohash_a_latlng(s["geohash_9"])
    return Zona(s.get("description") or zona, {nombre_loc: s["geohash_9"]}, localidades,
                radio_km=radio, centro_latlng=(lat, lng))


def _elegir_sugerencia(sugerencias: list[dict], clave: str) -> dict:
    """Elige la localidad entre las que sugiere ATC.

    Prioridad: la que coincide con lo escrito incluida la provincia («San Martín, Mendoza»), el
    nombre exacto, y que esté en el AMBA (ATC devuelve primero «San Martín de los Andes» para
    «San Martín»). Ante empate, el orden de ATC.
    """
    amba = ("provincia de buenos aires", "ciudad autonoma de buenos aires")

    def puntaje(s: dict) -> tuple[bool, bool, bool]:
        desc = normalizar_texto(s.get("description") or "")
        return ("," in clave and desc.startswith(clave),
                normalizar_texto(s.get("main_text") or "") == clave.split(",")[0].strip(),
                any(a in desc for a in amba))

    return max(sugerencias, key=puntaje)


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


_SIN_CONEXION = ("No se pudo consultar ATC Sports (atcsports.io): puede ser un problema de conexión "
                 "o que el servicio no esté respondiendo. Probá de nuevo en unos minutos.")


#: Fallas seguidas (cada una ya con sus reintentos) a partir de las que se deja de insistir.
_MAX_FALLAS_SEGUIDAS = 2


def _consultar_zona(client: ATCClient, zona: Zona, fecha: date, horas: Iterable[int],
                    sport_ids: Iterable[int], errores: list[str],
                    vence: float | None = None) -> dict[str, dict]:
    """Llama al buscador por cada deporte, hora y centro. Devuelve {club_id: club_api (slots acumulados)}.

    ``vence``: instante (``time.monotonic()``) a partir del que no se hacen más consultas. Lo que
    quede sin consultar se informa en ``errores``.
    """
    clubes: dict[str, dict] = {}
    exitos = seguidas = 0
    consultas = [(sid, hora, nc, gh) for sid in sport_ids for hora in horas for nc, gh in zona.centros.items()]
    for i, (sport_id, hora, nombre_centro, gh) in enumerate(consultas):
        if vence is not None and time.monotonic() >= vence:
            errores.append(f"se acabó el tiempo: quedaron {len(consultas) - i} de {len(consultas)} consultas "
                           "sin hacer (acotá el horario o la zona)")
            break
        try:
            lista = client.buscar_cerca(gh, fecha, hora, sport_id)
            exitos += 1
            seguidas = 0
        except Exception as e:  # noqa: BLE001 - se loguea y se sigue
            msg = f"búsqueda desde {nombre_centro} a las {formatear_hora(hora)}: {e}"
            log.warning(msg)
            errores.append(msg)
            if not exitos:
                # Si la primera consulta falla (con sus reintentos), la API no responde: no
                # tiene sentido esperar a que fallen todas las demás.
                raise ATCError(_SIN_CONEXION + f" Detalle: {e}") from None
            seguidas += 1
            if seguidas >= _MAX_FALLAS_SEGUIDAS:
                errores.append(f"ATC dejó de responder: quedaron {len(consultas) - i - 1} de {len(consultas)} "
                               "consultas sin hacer")
                break
            continue
        for c in lista:
            if not c.get("id"):
                continue
            cid = str(c["id"])
            if cid not in clubes:
                clubes[cid] = {**c, "available_slots": [], "courts": {}}
            clubes[cid]["available_slots"].extend(c.get("available_slots") or [])
            clubes[cid]["courts"].update(c.get("courts") or {})
    return clubes


def _chequear_consultas(n: int, dep: Deporte) -> None:
    if n > MAX_CONSULTAS:
        consejo = (f"«{dep.nombre}» incluye {len(dep.ids_api)} tipos ("
                   + ", ".join(nombre_deporte(i) for i in dep.ids_api)
                   + "): indicá uno, o acotá" if dep.es_categoria else "Acotá")
        raise ValueError(f"la búsqueda necesita {n} consultas a ATC y tardaría demasiado (máximo "
                         f"{MAX_CONSULTAS}). {consejo} el rango horario o usá una localidad en vez de una "
                         "zona entera.")


def obtener_clubes_por_zona(zona: str | Zona, fecha: Any = None, deporte: str | int = "padel",
                            client: ATCClient | None = None,
                            radio_km: float | None = None, errores: list[str] | None = None,
                            vence: float | None = None) -> tuple[list[Club], dict[str, int]]:
    """Clubes de la zona que tienen el deporte. Devuelve (clubes, localidades_no_clasificadas).

    Si se pasa ``errores``, ahí quedan las consultas que fallaron (la lista puede estar incompleta).
    """
    client = client or ATCClient()
    z = resolver_zona(zona, client, radio_km)
    errores = [] if errores is None else errores
    dep = resolver_deporte(deporte)
    f, horas = parsear_fecha(fecha), [12 * 60]
    if dep.id == PADEL_SINGLE:
        # La API solo lista las canchas con algún turno libre en la ventana, y acá hace falta ver sus
        # nombres: se miran varias horas, y desde mañana (las de hoy pueden haber pasado).
        f, horas = max(f, hoy() + timedelta(days=1)), [10 * 60, 15 * 60, 20 * 60 + 30]
    _chequear_consultas(len(dep.ids_api) * len(z.centros) * len(horas), dep)
    crudos = _consultar_zona(client, z, f, horas, dep.ids_api, errores, vence)
    if dep.id == PADEL_SINGLE:
        crudos = {k: c for k, c in crudos.items()
                  if any(dep.id_de_cancha(x) for x in (c.get("courts") or {}).values())}
    if errores and not crudos:
        raise ATCError(_SIN_CONEXION + " Detalle: " + errores[0])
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
    """Turno de una cancha; ``sport_id`` es el deporte con el que se encontró (link y etiqueta)."""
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
        # una single cargada como «Pádel» se etiqueta igual como single, también al buscar pádel
        deporte=nombre_deporte(PADEL_SINGLE if sport_id == PADEL and es_cancha_single(cancha.get("name"))
                               else sport_id),
    )


def _turnos_de_busqueda(c: dict, dep: Deporte) -> list[Turno]:
    club = Club.desde_api(c)
    canchas = c.get("courts") or {}
    out = []
    for s in c.get("available_slots") or []:
        cancha = canchas.get(str(s.get("court_id"))) or {"id": s.get("court_id")}
        sid = dep.id_de_cancha(cancha)
        if sid is None:
            if cancha.get("sport_ids") or dep.id == PADEL_SINGLE:
                continue
            sid = dep.ids_api[0]  # la API no dijo el deporte de la cancha: vale el que se pidió
        t = _turno(club, cancha, s, sid)
        if t:
            out.append(t)
    return out


def obtener_disponibilidad_club(club: str | int | Club, fecha: Any = None,
                                deporte: str | int = "padel",
                                client: ATCClient | None = None) -> tuple[Club, list[Turno]]:
    """Todos los turnos libres del día para un club (por id numérico)."""
    client = client or ATCClient()
    dep = resolver_deporte(deporte)
    cid = club.id if isinstance(club, Club) else str(club)
    datos = client.disponibilidad(cid, parsear_fecha(fecha))
    info = Club.desde_api(datos)
    out = []
    for cancha in datos.get("available_courts") or []:
        sid = dep.id_de_cancha(cancha)
        if sid is None:
            continue
        for s in cancha.get("available_slots") or []:
            t = _turno(info, cancha, s, sid)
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


def _chequear_no_paso(f: date, hasta_min: int) -> None:
    """Error claro si la fecha (u hora de hoy) ya pasó, en vez de «no hay turnos»."""
    ya = ahora()
    if f < ya.date():
        raise ValueError(f"la fecha {f:%d/%m/%Y} ya pasó (hoy es {ya:%d/%m/%Y} en Argentina)")
    if f == ya.date() and hasta_min < ya.hour * 60 + ya.minute:
        raise ValueError(f"ese horario de hoy ya pasó: en Argentina son las {ya:%H:%M}")


def _rango_horario(hora_desde: Any, hora_hasta: Any) -> tuple[int, int]:
    """(desde, hasta) en minutos; sin ``hora_hasta`` es la hora exacta."""
    desde = normalizar_hora(hora_desde)
    hasta = normalizar_hora(hora_hasta) if hora_hasta not in (None, "") else desde
    if desde >= 24 * 60:
        raise ValueError("las 24:00 son las 00:00 del día siguiente: buscá con la fecha siguiente y "
                         "hora_desde 00:00.")
    if hasta < desde:
        raise ValueError("hora_hasta tiene que ser posterior a hora_desde. Para un rango que cruza la "
                         "medianoche hacé dos búsquedas: hasta las 24 de ese día y desde las 0 del siguiente.")
    return desde, hasta


def _normalizar_duracion(duracion_min: Any, dep: Deporte | None = None) -> int | None:
    """Minutos, o ``None`` = cualquiera. ``"auto"`` es la duración habitual de ``dep``."""
    if duracion_min is None or duracion_min in ("", 0, "0"):
        return None
    if dep and isinstance(duracion_min, str) and normalizar_texto(duracion_min) in ("auto", "por defecto",
                                                                                     "habitual"):
        return dep.duracion
    if isinstance(duracion_min, str) and normalizar_texto(duracion_min) in ("cualquiera", "indistinto",
                                                                             "todas"):
        return None
    try:
        d = int(float(str(duracion_min).lower().replace("min", "").strip()))
    except ValueError:
        raise ValueError(f"duración no reconocida: {duracion_min!r} (minutos, p. ej. 60, 90 o 120)") from None
    if not 0 < d <= 600:
        raise ValueError(f"duración fuera de rango: {duracion_min!r} (minutos, p. ej. 60, 90 o 120)")
    return d


def buscar_turnos(zona: str | Zona = "GBA Oeste", fecha: Any = None, hora_desde: Any = "19:00",
                  hora_hasta: Any = None, duracion_min: int | str | None = "auto",
                  tipo_cancha: str = "indistinto", deporte: str | int = "padel",
                  modo: str = "rapido", radio_km: float | None = None,
                  client: ATCClient | None = None, vence: float | None = None) -> ResultadoBusqueda:
    """Busca turnos libres.

    * ``hora_hasta`` vacío → hora de inicio exacta; si no, rango [desde, hasta] de
      **hora de inicio**.
    * ``duracion_min`` ``"auto"`` → la duración habitual del deporte (pádel 90, tenis y fútbol 60…);
      ``None`` → cualquier duración.
    * ``modo="rapido"``: usa el buscador por zona (pocas llamadas, una por centro y
      ventana de 3 h). ``modo="detallado"``: lista los clubes y pide la
      disponibilidad de cada uno (una llamada por club; más lento).
    * ``vence`` (``time.monotonic()``): pasado ese instante devuelve lo que haya, con el aviso en
      ``errores``.
    """
    client = client or ATCClient()
    llamadas0 = client.llamadas
    f = parsear_fecha(fecha)
    desde, hasta = _rango_horario(hora_desde, hora_hasta)
    _chequear_no_paso(f, hasta)
    tipo = _normalizar_tipo(tipo_cancha)
    dep = resolver_deporte(deporte)
    duracion_min = _normalizar_duracion(duracion_min, dep)
    z = resolver_zona(zona, client, radio_km)
    errores: list[str] = []
    ventanas = _ventanas(desde, hasta)
    _chequear_consultas(len(dep.ids_api) * len(ventanas) * len(z.centros), dep)

    crudos = _consultar_zona(client, z, f, ventanas, dep.ids_api, errores, vence)
    if errores and not crudos:  # no decir «no hay clubes» cuando en realidad no se pudo consultar
        raise ATCError(_SIN_CONEXION + " Detalle: " + errores[0])
    clubes, fuera = _separar_por_zona(crudos, z)
    turnos: list[Turno] = []
    if normalizar_texto(modo).startswith("det"):
        for club in clubes:
            try:
                _, ts = obtener_disponibilidad_club(club, f, dep, client)
                turnos.extend(ts)
            except Exception as e:  # noqa: BLE001
                msg = f"{club.nombre} (id {club.id}): {e}"
                log.warning(msg)
                errores.append(msg)
    else:
        ids = {c.id for c in clubes}
        for cid, c in crudos.items():
            if cid in ids:
                turnos.extend(_turnos_de_busqueda(c, dep))

    turnos = filtrar_turnos(turnos, f, desde, hasta, duracion_min, tipo)
    params = {"zona": z.nombre, "fecha": f.isoformat(), "hora_desde": formatear_hora(desde),
              "hora_hasta": formatear_hora(hasta), "duracion_min": duracion_min or "cualquiera",
              "tipo_cancha": tipo, "deporte": dep.nombre, "modo": modo}
    return ResultadoBusqueda(params, turnos, clubes, errores, fuera, client.llamadas - llamadas0)


# ---------------------------------------------------------------------------
# pandas (opcional)
# ---------------------------------------------------------------------------

COLUMNAS = ["deporte", "club", "direccion", "localidad", "cancha", "tipo", "fecha", "hora_inicio",
            "duracion_min", "precio", "moneda", "link"]


def a_dataframe(resultado: ResultadoBusqueda | Iterable[Turno]):
    """DataFrame ordenado por horario y club (requiere pandas)."""
    import pandas as pd

    turnos = resultado.turnos if isinstance(resultado, ResultadoBusqueda) else list(resultado)
    df = pd.DataFrame([t.a_dict() for t in turnos], columns=COLUMNAS + ["club_id", "cancha_id",
                                                                        "superficie", "iluminacion"])
    df = df[COLUMNAS + ["superficie", "club_id", "cancha_id"]]
    df["_club"] = df["club"].map(normalizar_texto)
    df = df.sort_values(["fecha", "hora_inicio", "_club", "cancha"], kind="stable")
    return df.drop(columns="_club").reset_index(drop=True)
