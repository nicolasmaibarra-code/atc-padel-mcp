"""Herramientas del servidor MCP, llamadas directo y con la API reemplazada por fixtures."""

import pytest

from atc_padel import core, server
from atc_padel.core import ATCClient, ATCError

from .test_core import AHORA, FakeClient


@pytest.fixture(autouse=True)
def cliente(monkeypatch):
    c = FakeClient()
    monkeypatch.setattr(core, "ahora", lambda: AHORA)
    monkeypatch.setattr(server, "_client", c)
    return c


class ClienteQueSeCae(FakeClient):
    """Responde las primeras ``vivas`` consultas y después falla siempre."""

    def __init__(self, vivas, vacio=False):
        super().__init__()
        self.vivas, self.vacio = vivas, vacio

    def get(self, path, params=None):
        if self.llamadas >= self.vivas:
            self.llamadas += 1
            raise ATCError("timeout")
        r = super().get(path, params)
        return {"sportclubs": []} if self.vacio else r


def test_disponibilidad_club_rangos_y_auto():
    ok = server.disponibilidad_club("1248", "2026-12-18", hora_desde="20", duracion_min=60)
    assert ok["turnos"] and all(t["hora_inicio"] >= "20:00" for t in ok["turnos"])
    assert "turnos libres" in ok["mensaje"] and ok["turnos"][0]["deporte"] == "Pádel"
    auto = server.disponibilidad_club("1248", "2026-12-18", duracion_min="auto")
    assert "error" not in auto and {t["duracion_min"] for t in auto["turnos"]} <= {90}
    assert "medianoche" in server.disponibilidad_club("1248", "2026-12-18", "22", "8")["error"]
    assert "ya pasó" in server.disponibilidad_club("1248", "2026-12-01")["error"]
    # hora_hasta=0 es medianoche, no «sin límite»
    assert all(t["hora_inicio"] == "00:00" for t in
               server.disponibilidad_club("1248", "2026-12-18", hora_hasta=0)["turnos"])


def test_links_con_el_deporte_buscado():
    assert "tipoDeporte=8" in server.buscar_clubes("GBA Oeste", deporte="tenis")["clubes"][0]["link"]
    assert "tipoDeporte" not in server.buscar_clubes("GBA Oeste", deporte="fútbol")["clubes"][0]["link"]
    assert "tipoDeporte=8" in server.disponibilidad_club("1248", "2026-12-18", deporte="tenis")["club"]["link"]


def test_atc_se_cae_a_mitad_corta_y_avisa(monkeypatch):
    c = ClienteQueSeCae(vivas=3)
    monkeypatch.setattr(server, "_client", c)
    r = server.buscar_turnos("GBA Oeste", "2026-12-18", "0", "24", None)
    assert c.llamadas == 5, "3 buenas + 2 fallas seguidas y corta"
    assert r["turnos"] and "incompleto" in r["mensaje"] and "dejó de responder" in r["errores"][-1]


def test_atc_se_cae_sin_datos_no_dice_que_no_hay_clubes(monkeypatch):
    monkeypatch.setattr(server, "_client", ClienteQueSeCae(vivas=1, vacio=True))
    assert "No se pudo consultar" in server.buscar_turnos("GBA Oeste", "2026-12-18", "0", "24")["error"]


def test_buscar_clubes_avisa_lista_incompleta(monkeypatch):
    monkeypatch.setattr(server, "_client", ClienteQueSeCae(vivas=1))
    r = server.buscar_clubes("GBA Oeste")
    assert r["clubes"] and "incompleta" in r["aviso"]


def test_limite_de_tiempo_devuelve_lo_que_hay(monkeypatch, cliente):
    reloj = iter(range(0, 10_000, 20))  # cada lectura del reloj avanza 20 s
    monkeypatch.setattr(core.time, "monotonic", lambda: next(reloj))
    r = server.buscar_turnos("GBA Oeste", "2026-12-18", "0", "24", None)
    assert cliente.llamadas < 5 and "se acabó el tiempo" in str(r.get("errores", r))


def test_respuesta_inesperada_da_error_entendible(monkeypatch):
    class Raro(FakeClient):
        def get(self, path, params=None):
            return {"sin": "id"}

    monkeypatch.setattr(server, "_client", Raro())
    assert "cambiado su API" in server.disponibilidad_club("1248", "2026-12-18")["error"]


def test_4xx_no_se_reintenta():
    class Resp:
        status_code, content = 400, b"{}"

    class Sesion:
        headers, n = {}, 0

        def get(self, *a, **k):
            self.n += 1
            return Resp()

    ses = Sesion()
    with pytest.raises(ATCError, match="HTTP 400"):
        ATCClient(delay=0, reintentos=2, session=ses).get("x")
    assert ses.n == 1
