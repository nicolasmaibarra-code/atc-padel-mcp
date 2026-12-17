"""Catálogo de deportes de ATC Sports.

Copiado del catálogo que trae el JavaScript de atcsports.com.ar (relevado en diciembre de 2026).
La API no lo expone como endpoint. «Fútbol» y «Básquet» son categorías que agrupan subtipos:
la API no devuelve nada si se busca por la categoría, así que se busca por cada subtipo.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Deporte:
    id: int
    nombre: str
    #: duración por defecto del turno (minutos), según ATC
    duracion: int
    #: ids que se consultan en la API (el propio, o los subtipos si es una categoría)
    ids_api: tuple[int, ...] = field(default=())
    alias: tuple[str, ...] = field(default=())

    @property
    def es_categoria(self) -> bool:
        return self.ids_api != (self.id,)


def _d(id_: int, nombre: str, duracion: int, *alias: str, ids: tuple[int, ...] | None = None) -> Deporte:
    return Deporte(id_, nombre, duracion, ids or (id_,), alias)


FUTBOL_SUBTIPOS = (29, 2, 15, 3, 13, 4, 16, 5)
BASQUET_SUBTIPOS = (30, 6)

CATALOGO: tuple[Deporte, ...] = (
    _d(7, "Pádel", 90, "paddle", "padle"),
    _d(28, "Pádel single", 90, "padel singles", "single"),
    _d(8, "Tenis", 60, "tennis"),
    _d(9, "Squash", 60),
    _d(25, "Pickleball", 90),
    _d(22, "Beach tenis", 60, "beach tennis"),
    _d(14, "Padbol", 60),
    _d(17, "Ping pong", 60, "tenis de mesa", "pingpong"),
    _d(21, "Frontón", 60, "fronton", "pelota paleta"),
    _d(1, "Fútbol", 60, "futbol", "fulbito", "soccer", ids=FUTBOL_SUBTIPOS),
    _d(29, "Fútbol 4", 60),
    _d(2, "Fútbol 5", 60),
    _d(15, "Fútbol 6", 60),
    _d(3, "Fútbol 7", 60),
    _d(13, "Fútbol 8", 60),
    _d(4, "Fútbol 9", 60),
    _d(16, "Fútbol 10", 60),
    _d(5, "Fútbol 11", 60),
    _d(19, "Fútgolf", 10, "futgolf", "footgolf"),
    _d(26, "Futvóley", 30, "futvoley", "footvolley"),
    _d(31, "Básquet", 60, "basquet", "basket", "basketball", "basquetbol", ids=BASQUET_SUBTIPOS),
    _d(30, "Básquet 3vs3", 60, "basquet 3x3", "basket 3x3", "basket 3vs3"),
    _d(6, "Básquet 5vs5", 60, "basquet 5x5", "basket 5x5", "basket 5vs5"),
    _d(10, "Vóley", 60, "voley", "volley", "voleibol", "volleyball"),
    _d(33, "Beach volley", 60, "beach voley", "voley playa"),
    _d(12, "Hockey", 60),
    _d(11, "Handball", 120, "handbol", "balonmano"),
    _d(32, "Golf virtual", 60, "simulador de golf"),
    _d(20, "Natación", 60, "natacion", "pileta"),
    _d(18, "Surf", 60),
    _d(34, "Patinaje", 60),
)

_POR_ID = {d.id: d for d in CATALOGO}


def _clave(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s))
    s = "".join(ch for ch in s if not unicodedata.combining(ch)).lower()
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    s = re.sub(r"^f\s*(\d+)$", r"futbol \1", s)              # "f5" -> "futbol 5"
    s = re.sub(r"^(futbol|basquet)\s*(\d)", r"\1 \2", s)      # "futbol5" -> "futbol 5"
    return re.sub(r"(\d)\s*(?:x|vs|v)\s*(\d)", r"\1vs\2", s)  # "3x3", "3 vs 3" -> "3vs3"


_INDICE: dict[str, Deporte] = {}
for _dep in CATALOGO:
    for _k in (_dep.nombre, *_dep.alias):
        _INDICE[_clave(_k)] = _dep


def resolver_deporte(deporte: str | int | Deporte) -> Deporte:
    """Devuelve el :class:`Deporte` para un nombre ("tenis", "fútbol 5", "f5", "básquet 3x3"…) o id."""
    if isinstance(deporte, Deporte):
        return deporte
    if isinstance(deporte, int) and not isinstance(deporte, bool):
        if deporte in _POR_ID:
            return _POR_ID[deporte]
        raise ValueError(f"id de deporte desconocido: {deporte}")
    k = _clave(deporte)
    if k.isdigit() and int(k) in _POR_ID:
        return _POR_ID[int(k)]
    if k in _INDICE:
        return _INDICE[k]
    raise ValueError(f"deporte no reconocido: {deporte!r}. Opciones: {', '.join(d.nombre for d in CATALOGO)}")


def nombre_deporte(sport_id: int | str) -> str:
    d = _POR_ID.get(int(sport_id)) if str(sport_id).isdigit() else None
    return d.nombre if d else str(sport_id)


def listar_deportes() -> list[dict]:
    return [{"deporte": d.nombre, "id": d.id, "duracion_por_defecto_min": d.duracion,
             **({"incluye": [nombre_deporte(i) for i in d.ids_api]} if d.es_categoria else {})}
            for d in CATALOGO]
