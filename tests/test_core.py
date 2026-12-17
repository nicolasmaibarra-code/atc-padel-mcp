import json
from datetime import date, timedelta
from pathlib import Path

import pytest

from atc_padel import core
from atc_padel.core import (
    ATCClient,
    Zona,
    _geohash_a_latlng,
    _ventanas,
    a_dataframe,
    buscar_turnos,
    filtrar_turnos,
    formatear_hora,
    normalizar_hora,
    obtener_disponibilidad_club,
    parsear_fecha,
    resolver_zona,
)

FIX = Path(__file__).parent / "fixtures"
FECHA = date(2026, 12, 18)


class FakeClient(ATCClient):
    """Cliente que responde con fixtures grabados de la API real (sin red)."""

    def __init__(self):
        super().__init__(delay=0, cache_ttl=0)
        self.busqueda = json.loads((FIX / "busqueda_moron_19.json").read_text(encoding="utf-8"))
        self.club = json.loads((FIX / "club_1248.json").read_text(encoding="utf-8"))
        self.falla_club: set[str] = set()

    def get(self, path, params=None):
        self.llamadas += 1
        if path == "availability/sportclubs":
            return self.busqueda
        if path.startswith("availability/sportclubs/"):
            cid = path.rsplit("/", 1)[1]
            if cid in self.falla_club:
                raise core.ATCError("boom")
            return self.club if cid == "1248" else {**self.club, "id": cid, "available_courts": []}
        if path == "zones/suggestions":
            return {"zones": [{"description": "Morón, Buenos Aires", "main_text": "Morón",
                               "geohash_9": "69y6f5hdg"}]}
        raise AssertionError(path)


@pytest.mark.parametrize("entrada,esperado", [
    ("19:00", "19:00"), ("19", "19:00"), ("19hs", "19:00"), ("19 hs", "19:00"), ("19Hs.", "19:00"),
    ("19.30", "19:30"), ("19h30", "19:30"), ("7pm", "19:00"), ("7:30 p.m.", "19:30"),
    ("12am", "00:00"), (19, "19:00"), ("0:00", "00:00"), ("24:00", "24:00"),
])
def test_normalizar_hora(entrada, esperado):
    assert formatear_hora(normalizar_hora(entrada)) == esperado


@pytest.mark.parametrize("malo", ["", "25:00", "19:75", "tarde", None])
def test_normalizar_hora_invalida(malo):
    with pytest.raises(ValueError):
        normalizar_hora(malo)


def test_parsear_fecha():
    assert parsear_fecha("2026-12-18") == FECHA
    assert parsear_fecha("18/12/2026") == FECHA
    assert parsear_fecha("mañana") == core.hoy() + timedelta(days=1)
    assert parsear_fecha(None) == core.hoy()
    with pytest.raises(ValueError):
        parsear_fecha("el jueves")


def test_ventanas_cubren_el_rango():
    for desde, hasta in [(19 * 60, 19 * 60), (18 * 60, 21 * 60), (8 * 60, 23 * 60)]:
        centros = _ventanas(desde, hasta)
        cubierto = set()
        for c in centros:
            cubierto |= set(range(c - 90, c + 91))
        assert all(m in cubierto for m in range(desde, hasta + 1))
    assert len(_ventanas(18 * 60, 21 * 60)) == 1


def test_geohash():
    lat, lng = _geohash_a_latlng("69y6f5hdg")
    assert abs(lat - -34.653) < 0.01 and abs(lng - -58.62) < 0.01


def test_zona_alias():
    assert resolver_zona("zona oeste").nombre == "GBA Oeste"
    assert resolver_zona("Capital").nombre == "CABA"


def test_buscar_rapido_filtra_y_ordena():
    r = buscar_turnos("GBA Oeste", FECHA, "17:30", "20:30", None, client=FakeClient())
    assert r.turnos, "debería haber turnos"
    horas = [(t.hora_inicio, t.club) for t in r.turnos]
    assert horas == sorted(horas, key=lambda x: (x[0], core.normalizar_texto(x[1])))
    assert {c.id for c in r.clubes_consultados} == {"1248", "2310", "477"}
    assert r.localidades_no_clasificadas == {"Localidad Rara": 1}
    assert all(t.link.startswith("https://atcsports.com.ar/venues/") for t in r.turnos)


def test_filtro_duracion_y_tipo():
    c = FakeClient()
    r90 = buscar_turnos("GBA Oeste", FECHA, "17:30", "20:30", 90, client=c)
    assert r90.turnos and all(t.duracion_min == 90 for t in r90.turnos)
    rd = buscar_turnos("GBA Oeste", FECHA, "17:30", "20:30", None, "descubierta", client=c)
    assert all(t.cubierta is False for t in rd.turnos)
    rc = buscar_turnos("GBA Oeste", FECHA, "17:30", "20:30", None, "cubierta", client=c)
    assert all(t.cubierta is True for t in rc.turnos)


def test_sin_resultados_mensaje_explicito():
    r = buscar_turnos("GBA Oeste", FECHA, "03:00", None, 90, client=FakeClient())
    assert r.turnos == []
    assert "ninguno tiene turnos" in r.mensaje()


def test_modo_detallado_sigue_si_falla_un_club():
    c = FakeClient()
    c.falla_club = {"2310"}
    r = buscar_turnos("GBA Oeste", FECHA, "15:00", "23:30", None, modo="detallado", client=c)
    assert any("2310" in e for e in r.errores)
    assert any(t.club_id == "1248" for t in r.turnos)


def test_disponibilidad_club_solo_padel():
    club, ts = obtener_disponibilidad_club("1248", FECHA, client=FakeClient())
    assert club.nombre.startswith("LA CATEDRAL")
    assert ts and all(t.cancha_id in {"4488", "4489", "4490"} for t in ts)
    f = filtrar_turnos(ts, FECHA, normalizar_hora("20"), normalizar_hora("20"), 60)
    assert next((t.cancha, t.hora_inicio, t.precio) for t in f) == ("Cancha 1 Padel", "20:00", 36000.0)


def test_localidad_por_radio():
    z = resolver_zona("Morón", FakeClient(), radio_km=3)
    assert isinstance(z, Zona) and z.radio_km == 3


def test_dataframe():
    pd = pytest.importorskip("pandas")
    r = buscar_turnos("GBA Oeste", FECHA, "17:30", "20:30", None, client=FakeClient())
    df = a_dataframe(r)
    assert isinstance(df, pd.DataFrame)
    assert list(df.columns[:11]) == core.COLUMNAS
    assert len(df) == len(r.turnos)


@pytest.mark.online
def test_api_real():
    r = buscar_turnos("GBA Oeste", "mañana", "19:00", None, 90)
    assert r.clubes_consultados, r.errores


def test_versiones_coinciden():
    import re

    import atc_padel

    raiz = Path(__file__).resolve().parent.parent
    manifest = json.loads((raiz / "manifest.json").read_text(encoding="utf-8"))
    pyproject = re.search(r'^version = "([^"]+)"', (raiz / "pyproject.toml").read_text(encoding="utf-8"), re.MULTILINE)
    assert manifest["version"] == pyproject.group(1) == atc_padel.__version__
