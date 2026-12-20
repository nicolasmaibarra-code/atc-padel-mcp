"""Servidor MCP por HTTP (streamable HTTP) para tenerlo en la nube, p. ej. en Render.

Uso personal: el endpoint MCP vive en una ruta secreta, ``/mcp/<clave>``, y la clave sale de la
variable de entorno ``ATC_MCP_TOKEN``. Sin la clave, cualquier otra ruta responde 404.
``/salud`` responde «ok» sin consultar ATC (para el chequeo de Render y el despertador).

Variables de entorno:

* ``ATC_MCP_TOKEN`` (obligatoria): clave de al menos 24 caracteres.
* ``PORT``: puerto (Render lo define; 8000 por defecto).
* ``ATC_MAX_POR_MINUTO``: tope de pedidos MCP por minuto (60 por defecto), para no saturar a ATC.

Ver ``docs/nube.md``.
"""

from __future__ import annotations

import hashlib
import os
import re
import sys
import threading
import time
from collections import deque

from mcp.server.transport_security import TransportSecuritySettings
from starlette.types import ASGIApp, Receive, Scope, Send

from .server import mcp

_CLAVE_OK = re.compile(r"[A-Za-z0-9_-]{24,}")


def ruta_secreta(token: str) -> str:
    """Parte secreta de la URL. Si la clave no sirve tal cual en una URL (p. ej. base64 con «/»),
    se usa su hash SHA-256: sigue siendo secreta y siempre es válida."""
    token = token.strip()
    if len(token) < 24:
        raise ValueError("ATC_MCP_TOKEN tiene que tener al menos 24 caracteres")
    return token if _CLAVE_OK.fullmatch(token) else hashlib.sha256(token.encode()).hexdigest()


class _Limitador:
    """Ventana deslizante de 60 s compartida por todos los pedidos."""

    def __init__(self, max_por_minuto: int):
        self.max = max_por_minuto
        self._marcas: deque[float] = deque()
        self._lock = threading.Lock()

    def permitir(self) -> bool:
        ahora = time.monotonic()
        with self._lock:
            while self._marcas and ahora - self._marcas[0] > 60:
                self._marcas.popleft()
            if len(self._marcas) >= self.max:
                return False
            self._marcas.append(ahora)
            return True


async def _texto(send: Send, status: int, cuerpo: str, cabeceras: list | None = None) -> None:
    datos = cuerpo.encode()
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", b"text/plain; charset=utf-8"),
                            (b"content-length", str(len(datos)).encode()), *(cabeceras or [])]})
    await send({"type": "http.response.body", "body": datos})


def crear_app(token: str, max_por_minuto: int = 60) -> ASGIApp:
    """App ASGI: /salud, límite de pedidos y el MCP en /mcp/<clave>."""
    ruta = f"/mcp/{ruta_secreta(token)}"
    app_mcp = mcp.streamable_http_app(
        streamable_http_path=ruta,
        stateless_http=True,   # sin sesiones en memoria: sobrevive reinicios del contenedor
        json_response=True,
        # La protección contra DNS rebinding es para servidores locales; acá el acceso lo controla
        # la ruta secreta, y prendida rechazaría pedidos con Host u Origin no listados.
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
        host="0.0.0.0",
    )
    limitador = _Limitador(max_por_minuto)

    async def app(scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await app_mcp(scope, receive, send)  # lifespan
            return
        path = scope.get("path", "")
        if path == "/salud":
            await _texto(send, 200, "ok")
            return
        if path.rstrip("/") == ruta and scope.get("method") == "POST" and not limitador.permitir():
            await _texto(send, 429, "Demasiados pedidos: probá de nuevo en un minuto.",
                         [(b"retry-after", b"60")])
            return
        await app_mcp(scope, receive, send)

    app.ruta = ruta  # type: ignore[attr-defined]
    return app


def main() -> None:
    token = os.environ.get("ATC_MCP_TOKEN", "")
    if not token:
        sys.exit("Falta la variable de entorno ATC_MCP_TOKEN (la clave secreta de la URL).")
    try:
        app = crear_app(token, int(os.environ.get("ATC_MAX_POR_MINUTO", "60")))
    except ValueError as e:
        sys.exit(str(e))
    puerto = int(os.environ.get("PORT", "8000"))
    host_publico = os.environ.get("RENDER_EXTERNAL_HOSTNAME")
    base = f"https://{host_publico}" if host_publico else f"http://localhost:{puerto}"
    # La URL completa queda en los logs del servicio, que solo ve el dueño de la cuenta.
    # (print y no logging: server.py deja el logging en WARNING para no ensuciar el modo stdio.)
    print(f"URL del conector para Claude: {base}{app.ruta}", file=sys.stderr, flush=True)

    import uvicorn

    # access_log=False: el log de accesos escribiría la ruta secreta en cada pedido.
    uvicorn.run(app, host="0.0.0.0", port=puerto, access_log=False, proxy_headers=True,
                forwarded_allow_ips="*")


if __name__ == "__main__":
    main()
