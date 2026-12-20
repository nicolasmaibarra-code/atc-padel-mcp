import asyncio
import hashlib

import pytest

from atc_padel import http_server
from atc_padel.http_server import _Limitador, crear_app, ruta_secreta

TOKEN = "a" * 32


def _pedir(app, path: str, method: str = "GET") -> int:
    """Hace un pedido ASGI mínimo y devuelve el código de estado."""
    estado = {}

    async def receive():
        return {"type": "http.request", "body": b"{}", "more_body": False}

    async def send(msg):
        if msg["type"] == "http.response.start":
            estado["code"] = msg["status"]

    scope = {"type": "http", "method": method, "path": path, "raw_path": path.encode(), "query_string": b"",
             "headers": [(b"host", b"localhost"), (b"content-type", b"application/json")],
             "scheme": "http", "server": ("localhost", 80), "client": ("127.0.0.1", 1), "root_path": "",
             "http_version": "1.1"}
    asyncio.run(app(scope, receive, send))
    return estado["code"]


def test_ruta_secreta():
    assert ruta_secreta(TOKEN) == TOKEN
    raro = "abc/def+ghi=jkl/mno+pqr=stu/vwx"  # base64 con caracteres que no van en una URL
    assert ruta_secreta(raro) == hashlib.sha256(raro.encode()).hexdigest()
    with pytest.raises(ValueError, match="24"):
        ruta_secreta("corta")


def test_salud_y_rutas_sin_clave():
    app = crear_app(TOKEN)
    assert app.ruta == f"/mcp/{TOKEN}"
    assert _pedir(app, "/salud") == 200
    assert _pedir(app, "/") == 404
    assert _pedir(app, "/mcp") == 404
    assert _pedir(app, "/mcp/otra-clave-que-no-es-la-buena-123") == 404


def test_limitador():
    lim = _Limitador(3)
    assert [lim.permitir() for _ in range(4)] == [True, True, True, False]


def test_limite_devuelve_429(monkeypatch):
    app = crear_app(TOKEN, max_por_minuto=0)
    assert _pedir(app, f"/mcp/{TOKEN}", "POST") == 429
    assert _pedir(app, "/salud") == 200  # el límite no afecta /salud


def test_main_sin_token_sale_con_mensaje(monkeypatch):
    monkeypatch.delenv("ATC_MCP_TOKEN", raising=False)
    with pytest.raises(SystemExit, match="ATC_MCP_TOKEN"):
        http_server.main()
