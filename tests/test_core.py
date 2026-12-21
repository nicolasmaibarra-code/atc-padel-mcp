import json
from datetime import date, datetime, timedelta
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
AHORA = datetime(2026, 12, 17, 12, 0, tzinfo=core.TZ)  # jueves


@pytest.fixture(autouse=True)
def reloj_fijo(monkeypatch, request):
    """Fija «ahora» para que los tests no dependan del día en que corren (salvo los online)."""
    if "online" not in request.keywords:
        monkeypatch.setattr(core, "ahora", lambda: AHORA)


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
    ("1930", "19:30"), ("930hs", "09:30"), (19.5, "19:30"),
    ("19,30", "19:30"), ("19 30", "19:30"), ("19:30:00", "19:30"), ("mediodía", "12:00"),
    ("Medianoche", "00:00"),
])
def test_normalizar_hora(entrada, esperado):
    assert formatear_hora(normalizar_hora(entrada)) == esperado


@pytest.mark.parametrize("malo", ["", "  ", "25:00", "19:75", "tarde", None, "2500", "-1", "19 300"])
def test_normalizar_hora_invalida(malo):
    with pytest.raises(ValueError):
        normalizar_hora(malo)


def test_parsear_fecha():
    assert parsear_fecha("2026-12-18") == FECHA
    assert parsear_fecha("18/12/2026") == FECHA
    assert parsear_fecha("mañana") == core.hoy() + timedelta(days=1)
    assert parsear_fecha(None) == core.hoy()


@pytest.mark.parametrize("entrada,esperado", [
    ("pasado mañana", date(2026, 12, 19)), ("  Mañana ", date(2026, 12, 18)),
    ("19/12/26", date(2026, 12, 19)), ("19-12-2026", date(2026, 12, 19)),
    ("2026-12-19T20:00", date(2026, 12, 19)), ("02/01", date(2027, 1, 2)),
    ("sábado", date(2026, 12, 19)), ("el viernes", date(2026, 12, 18)),
    ("jueves", date(2026, 12, 17)), ("el próximo jueves", date(2026, 12, 24)),
    ("miércoles que viene", date(2026, 12, 23)),
])
def test_parsear_fecha_formatos(entrada, esperado):
    assert parsear_fecha(entrada) == esperado


@pytest.mark.parametrize("mala,texto", [("29/02/2027", "no existe"), ("31/04", "no existe"),
                                        ("sabadito", "no reconocida"), ("19", "no reconocida")])
def test_parsear_fecha_invalida(mala, texto):
    with pytest.raises(ValueError, match=texto):
        parsear_fecha(mala)


def test_fecha_u_hora_pasada():
    with pytest.raises(ValueError, match="ya pasó"):
        buscar_turnos("GBA Oeste", "2026-12-10", "19", client=FakeClient())
    with pytest.raises(ValueError, match="son las 12:00"):
        buscar_turnos("GBA Oeste", "hoy", "08:00", "11:30", client=FakeClient())
    buscar_turnos("GBA Oeste", "hoy", "08:00", "13:00", client=FakeClient())  # el rango sigue abierto


def test_rango_que_cruza_medianoche():
    with pytest.raises(ValueError, match="medianoche"):
        buscar_turnos("GBA Oeste", FECHA, "22", "1", client=FakeClient())


@pytest.mark.parametrize("deporte,sid", [
    ("padel", 7), ("Pádel", 7), ("paddle", 7), ("tenis", 8), ("fútbol 5", 2), ("futbol7", 3), ("F11", 5),
    ("squash", 9), ("básquet 3x3", 30), ("Basket 5 vs 5", 6), ("vóley", 10), ("ping-pong", 17),
    ("tenis de mesa", 17), ("pickleball", 25), ("Pádel single", 28), ("beach tennis", 22), (8, 8),
])
def test_deportes(deporte, sid):
    assert core._sport_id(deporte) == sid


@pytest.mark.parametrize("nombre,es", [
    ("C4 (Singles 1vs1)", True), ("Cancha 2 (Singles: 1 v 1)", True), ("Cancha 3 Padel Single", True),
    ("CANCHA SINGLE", True), ("Cancha Individual", True), ("Cancha 1", False), ("Cancha 11", False),
    ("Cancha 1 x 120", False), ("Cancha 1 Padel", False), (None, False),
])
def test_es_cancha_single(nombre, es):
    assert core.es_cancha_single(nombre) is es


class ClienteSingle(FakeClient):
    """Un club con una cancha común y una single cargada como pádel; otro con el deporte 28."""

    def get(self, path, params=None):
        def club(cid, canchas):
            base = self.busqueda["sportclubs"][0]
            return {**base, "id": cid, "name": f"Club {cid}",
                    "courts": {k: {"id": k, "name": n, "is_roofed": True, "sport_ids": sp}
                               for k, n, sp in canchas},
                    "available_slots": [{"court_id": k, "start": "2026-12-18T19:00-03:00", "duration": 60}
                                        for k, _, _ in canchas]}

        a = club("1", [("10", "Cancha 1", ["7"]), ("11", "Cancha 2 (Singles 1vs1)", ["7"])])
        b = club("2", [("20", "La chica", ["28"])])
        c = club("3", [("30", "Cancha 1", ["7"])])
        if path.startswith("availability/sportclubs/"):
            return {**a, "available_courts": [{**x, "available_slots": [
                s for s in a["available_slots"] if s["court_id"] == k]} for k, x in a["courts"].items()]}
        return {"sportclubs": [a, c] if params["sport_id"] == 7 else [b] if params["sport_id"] == 28 else []}


def test_padel_single_busca_en_los_dos_deportes():
    r = buscar_turnos("GBA Oeste", FECHA, "19", deporte="padel single", client=ClienteSingle())
    assert {t.cancha for t in r.turnos} == {"Cancha 2 (Singles 1vs1)", "La chica"}
    assert {t.deporte for t in r.turnos} == {"Pádel single"}
    links = {t.cancha: t.link for t in r.turnos}
    assert "tipoDeporte=7" in links["Cancha 2 (Singles 1vs1)"] and "tipoDeporte=28" in links["La chica"]
    clubes, _ = core.obtener_clubes_por_zona("GBA Oeste", None, "padel single", ClienteSingle())
    assert {c.id for c in clubes} == {"1", "2"}
    _, ts = obtener_disponibilidad_club("1", FECHA, "padel single", ClienteSingle())
    assert [t.cancha for t in ts] == ["Cancha 2 (Singles 1vs1)"]


def test_padel_comun_etiqueta_las_single():
    r = buscar_turnos("GBA Oeste", FECHA, "19", None, None, client=ClienteSingle())
    assert {(t.cancha, t.deporte) for t in r.turnos} == {
        ("Cancha 1", "Pádel"), ("Cancha 2 (Singles 1vs1)", "Pádel single")}


def test_catalogo_completo_y_sin_duplicados():
    ids = [d.id for d in core.CATALOGO]
    assert len(ids) == len(set(ids)) == 31
    assert core.resolver_deporte("fútbol").ids_api == (29, 2, 15, 3, 13, 4, 16, 5)
    assert core.resolver_deporte("basquet").ids_api == (30, 6)
    assert core.resolver_deporte("tenis").ids_api == (8,)
    with pytest.raises(ValueError, match="Opciones"):
        core.resolver_deporte("quidditch")


class ClientePorDeporte(FakeClient):
    """Un club con una cancha de cada deporte; el buscador devuelve solo las del sport_id pedido."""

    def __init__(self):
        super().__init__()
        self.CANCHAS = {"10": (["2", "15"], True), "11": (["3"], False), "12": (["8"], True),
                        "13": (["7"], True)}
        self.pedidos: list[int] = []

    def get(self, path, params=None):
        if path != "availability/sportclubs":
            return super().get(path, params)
        self.llamadas += 1
        sid = str(params["sport_id"])
        self.pedidos.append(int(sid))
        canchas = {k: {"id": k, "name": f"Cancha {k}", "is_roofed": r, "sport_ids": sp}
                   for k, (sp, r) in self.CANCHAS.items() if sid in sp}
        if not canchas:
            return {"sportclubs": []}
        base = self.busqueda["sportclubs"][0]
        slots = [{"court_id": k, "start": "2026-12-18T19:00:00-03:00", "duration": 60,
                  "price": {"cents": 1000000, "currency": "ARS"}} for k in canchas]
        return {"sportclubs": [{**base, "courts": canchas, "available_slots": slots}]}


def test_categoria_futbol_consulta_cada_tipo_y_etiqueta():
    c = ClientePorDeporte()
    r = buscar_turnos("GBA Oeste", FECHA, "19", deporte="fútbol", client=c)
    assert set(c.pedidos) == {29, 2, 15, 3, 13, 4, 16, 5}
    assert {(t.cancha, t.deporte) for t in r.turnos} == {("Cancha 10", "Fútbol 5"), ("Cancha 11", "Fútbol 7")}
    assert r.parametros["deporte"] == "Fútbol"
    assert all("tipoDeporte=" in t.link for t in r.turnos)


def test_duracion_auto_usa_la_del_deporte():
    r = buscar_turnos("GBA Oeste", FECHA, "19", deporte="tenis", client=ClientePorDeporte())
    assert r.parametros["duracion_min"] == 60 and [t.deporte for t in r.turnos] == ["Tenis"]
    r2 = buscar_turnos("GBA Oeste", FECHA, "19", deporte="padel", client=ClientePorDeporte())
    assert r2.parametros["duracion_min"] == 90 and r2.turnos == []  # el slot falso dura 60


def test_busqueda_demasiado_grande_da_error_claro():
    with pytest.raises(ValueError, match="indicá uno"):
        buscar_turnos("GBA Oeste", FECHA, "0", "24", deporte="fútbol", client=ClientePorDeporte())


@pytest.mark.parametrize("dur,esperado", [(90, 90), ("90", 90), ("90 min", 90), (None, None),
                                          ("cualquiera", None), (0, None)])
def test_duracion(dur, esperado):
    assert core._normalizar_duracion(dur) == esperado


@pytest.mark.parametrize("mala", ["noventa", -30, 1000])
def test_duracion_invalida(mala):
    with pytest.raises(ValueError):
        core._normalizar_duracion(mala)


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


def test_zona_predefinida_con_radio():
    z = resolver_zona("GBA Norte", radio_km=3)
    assert z.radio_km == 3 and len(z.centros) == 1 and "GBA Norte" in z.nombre


@pytest.mark.parametrize("radio", [0, -5])
def test_radio_invalido(radio):
    with pytest.raises(ValueError, match="radio_km"):
        resolver_zona("Castelar", FakeClient(), radio_km=radio)


def test_zona_vacia():
    with pytest.raises(ValueError, match="falta la zona"):
        resolver_zona("  ", FakeClient())


SUG_SAN_MARTIN = [
    {"main_text": "San Martín de los Andes", "description": "San Martín de los Andes, Neuquén, Argentina"},
    {"main_text": "San Martín", "description": "San Martín, Provincia de Buenos Aires, Argentina"},
    {"main_text": "San Martín", "description": "San Martín, Mendoza, Argentina"},
]


@pytest.mark.parametrize("texto,esperado", [
    ("san martin", "San Martín, Provincia de Buenos Aires, Argentina"),
    ("san martin, mendoza", "San Martín, Mendoza, Argentina"),
    ("san martin de los andes", "San Martín de los Andes, Neuquén, Argentina"),
])
def test_elegir_localidad(texto, esperado):
    assert core._elegir_sugerencia(SUG_SAN_MARTIN, texto)["description"] == esperado


@pytest.mark.parametrize("club_id", ["", "PadelHaus", "../../zones/suggestions?q=a", "12/34"])
def test_club_id_invalido(club_id):
    with pytest.raises(ValueError, match="club_id inválido"):
        obtener_disponibilidad_club(club_id, FECHA, client=FakeClient())


def test_club_inexistente():
    class Cliente404(FakeClient):
        def get(self, path, params=None):
            raise core.ATCError(f"404 en {path}")

    with pytest.raises(ValueError, match="no existe un club con id 999"):
        obtener_disponibilidad_club("999", FECHA, client=Cliente404())


def test_api_caida_da_error_claro_y_corta_rapido():
    class ClienteCaido(FakeClient):
        def get(self, path, params=None):
            self.llamadas += 1
            if path == "zones/suggestions":
                return super().get(path, params)
            raise core.ATCError("no se pudo consultar: Connection refused")

    c = ClienteCaido()
    with pytest.raises(core.ATCError, match="No se pudo consultar ATC"):
        buscar_turnos("GBA Oeste", FECHA, "0", "24", None, client=c)
    assert c.llamadas == 1, "tiene que cortar después de la primera consulta fallida"


def test_localidad_incluye_a_los_que_la_declaran_aunque_esten_lejos():
    def club(loc, lat):
        return core.Club("1", "x", "x", "x", loc, lat, -58.62)

    lejos = -34.653 - 0.1  # ~11 km al sur del centro
    z = resolver_zona("Morón", FakeClient())
    assert z.contiene(club("moron", lejos)) and z.contiene(club("Otra", -34.66))
    assert not z.contiene(club("Otra", lejos))
    assert not resolver_zona("Morón", FakeClient(), radio_km=5).contiene(club("Morón", lejos))


def test_localidad_por_radio():
    z = resolver_zona("Morón", FakeClient(), radio_km=3)
    assert isinstance(z, Zona) and z.radio_km == 3


def test_dataframe():
    pd = pytest.importorskip("pandas")
    r = buscar_turnos("GBA Oeste", FECHA, "17:30", "20:30", None, client=FakeClient())
    df = a_dataframe(r)
    assert isinstance(df, pd.DataFrame)
    assert list(df.columns[:len(core.COLUMNAS)]) == core.COLUMNAS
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


def test_fecha_lejana_avisa_que_no_hay_turnos_publicados():
    r = buscar_turnos("GBA Oeste", "2027-01-20", "03:00", None, 90, client=FakeClient())
    assert r.turnos == [] and "días de anticipación" in r.mensaje()
    r2 = buscar_turnos("GBA Oeste", FECHA, "03:00", None, 90, client=FakeClient())
    assert "anticipación" not in r2.mensaje()


def test_24_como_inicio_explica_que_es_el_dia_siguiente():
    with pytest.raises(ValueError, match="día siguiente"):
        buscar_turnos("GBA Oeste", FECHA, "24", client=FakeClient())
    buscar_turnos("GBA Oeste", FECHA, "23", "24", None, client=FakeClient())  # como fin de rango sí


def test_madrugada_avisa_la_noche_anterior():
    r = buscar_turnos("GBA Oeste", FECHA, "00:00", "03:00", None, client=FakeClient())
    assert "madrugada que sigue a la noche del 2026-12-17" in r.mensaje()
    r2 = buscar_turnos("GBA Oeste", FECHA, "19", client=FakeClient())
    assert "madrugada" not in r2.mensaje()


class _Resp:
    status_code = 200

    def __init__(self, n):
        self.content = json.dumps({"x": "a" * n}).encode()

    def raise_for_status(self):
        pass

    def json(self):
        return json.loads(self.content)


class _Sesion:
    def __init__(self, n=10):
        self.headers, self.pedidos, self.n = {}, 0, n

    def get(self, url, params=None, timeout=None):
        self.pedidos += 1
        return _Resp(self.n)


def test_cache_reusa_vence_y_respeta_el_tope(monkeypatch):
    reloj = [1000.0]
    monkeypatch.setattr(core.time, "monotonic", lambda: reloj[0])
    ses = _Sesion()
    c = ATCClient(delay=0, cache_ttl=120, session=ses)
    c.get("a")
    c.get("a")
    assert ses.pedidos == 1  # segunda vez sale de la caché
    reloj[0] += 121
    c.get("a")
    assert ses.pedidos == 2  # vencida: se vuelve a pedir
    # tope: con un máximo diminuto, solo entra lo último
    ses2 = _Sesion(n=50_000)
    c2 = ATCClient(delay=0, cache_ttl=120, session=ses2, cache_max_mb=0.0005)
    for k in "abc":
        c2.get(k)
    assert c2._cache_bytes <= c2._cache_max
    reloj[0] += 500
    c.get("z")
    assert list(c._cache) == [("z", ())]  # lo vencido se purgó
