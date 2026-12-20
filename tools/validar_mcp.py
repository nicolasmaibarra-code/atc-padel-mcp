"""Validación de punta a punta del servidor MCP contra la API real de ATC.

Levanta el servidor como subproceso por stdio (igual que Claude Desktop), hace el
handshake MCP y llama a cada herramienta con consultas reales, verificando que las
respuestas sean coherentes con los parámetros pedidos.

Uso:
    python tools/validar_mcp.py                 # servidor local (src/server.py, como la extensión .mcpb)
    python tools/validar_mcp.py --modo uvx      # instalado desde GitHub con uvx (como el instalador)
    python tools/validar_mcp.py --completo      # además prueba las 4 zonas predefinidas
    python tools/validar_mcp.py --modo http     # servidor HTTP local (como en la nube), con clave al azar
    python tools/validar_mcp.py --url https://atc-padel-mcp.onrender.com/mcp/<clave>   # el de la nube

Hace unas 20 llamadas a la API, secuenciales y con pausas. Sale con código 0 si todo pasa.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
import secrets
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.client.streamable_http import streamable_http_client

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from atc_padel.core import normalizar_texto

RAIZ = Path(__file__).resolve().parent.parent
HERRAMIENTAS = {"buscar_turnos", "disponibilidad_club", "buscar_clubes", "listar_zonas", "listar_deportes"}
REPO = "git+https://github.com/nicolasmaibarra-code/atc-padel-mcp"


class Validador:
    def __init__(self) -> None:
        self.ok = 0
        self.fallas: list[str] = []

    def check(self, cond: bool, desc: str, detalle: str = "") -> bool:
        if cond:
            self.ok += 1
            print(f"  OK    {desc}")
        else:
            self.fallas.append(desc)
            print(f"  FALLA {desc}" + (f" -> {detalle}" if detalle else ""))
        return cond


def _datos(res) -> dict:
    """Saca el dict de la respuesta (structured content o, si no, el texto JSON)."""
    sc = getattr(res, "structured_content", None) or getattr(res, "structuredContent", None)
    if isinstance(sc, dict):
        return sc.get("result", sc) if set(sc) == {"result"} else sc
    for c in res.content:
        if getattr(c, "type", "") == "text":
            try:
                return json.loads(c.text)
            except json.JSONDecodeError:
                return {"_texto": c.text}
    return {}


def _min(h: str) -> int:
    hh, mm = h.split(":")[:2]
    return int(hh) * 60 + int(mm)


# El cliente MCP arranca el servidor con un entorno mínimo; se le pasa el entorno completo para
# conservar proxies y certificados (REQUESTS_CA_BUNDLE, SSL_CERT_FILE, HTTPS_PROXY) si los hay.
_ENV = dict(os.environ)


def _params(modo: str) -> StdioServerParameters:
    if modo == "uvx":
        return StdioServerParameters(command="uvx", args=["--from", REPO, "atc-padel-mcp"], env=_ENV)
    return StdioServerParameters(command=sys.executable, args=[str(RAIZ / "src" / "server.py")],
                                 cwd=str(RAIZ), env=_ENV)


def _get(url: str) -> int:
    try:
        with urllib.request.urlopen(url, timeout=90) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


@contextlib.contextmanager
def _servidor_http_local():
    """Levanta atc_padel.http_server en un puerto libre con una clave al azar; devuelve la URL MCP."""
    with socket.socket() as so:
        so.bind(("127.0.0.1", 0))
        puerto = so.getsockname()[1]
    token = secrets.token_urlsafe(32)
    env = {**_ENV, "ATC_MCP_TOKEN": token, "PORT": str(puerto), "PYTHONPATH": str(RAIZ / "src")}
    proc = subprocess.Popen([sys.executable, "-m", "atc_padel.http_server"], env=env, cwd=str(RAIZ),
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    base = f"http://127.0.0.1:{puerto}"
    try:
        for _ in range(100):
            with contextlib.suppress(OSError):
                if _get(base + "/salud") == 200:
                    break
            time.sleep(0.1)
        else:
            raise RuntimeError("el servidor HTTP no arrancó: " + (proc.stderr.read() if proc.stderr else ""))
        yield f"{base}/mcp/{token}"
    finally:
        proc.terminate()
        proc.wait(10)


@contextlib.asynccontextmanager
async def _transporte(modo: str, url: str | None):
    if url:
        async with streamable_http_client(url) as streams:
            yield streams, url
    elif modo == "http":
        with _servidor_http_local() as u:
            print(f"Servidor HTTP local en {u.rsplit('/', 1)[0]}/<clave>")
            async with streamable_http_client(u) as streams:
                yield streams, u
    else:
        async with stdio_client(_params(modo)) as streams:
            yield streams, None


def _chequear_http(v: Validador, url: str) -> None:
    """Lo que tiene que pasar alrededor del endpoint: /salud abierta, sin la clave no hay nada."""
    base, _, _ = url.rpartition("/mcp/")
    print("\n[0] Rutas HTTP")
    v.check(_get(base + "/salud") == 200, "/salud responde 200")
    v.check(_get(base + "/mcp/clave-equivocada-1234567890") == 404, "clave equivocada -> 404")
    v.check(_get(base + "/mcp") == 404, "/mcp sin clave -> 404")
    v.check(_get(base + "/") == 404, "/ -> 404")


async def validar(modo: str, completo: bool, url: str | None = None) -> Validador:
    v = Validador()
    t0 = time.monotonic()
    async with _transporte(modo, url) as (streams, url_http):
        if url_http:
            _chequear_http(v, url_http)
        read, write = streams[0], streams[1]
        async with ClientSession(read, write, read_timeout_seconds=180) as s:
            print("\n[1] Handshake")
            init = await s.initialize()
            info = init.server_info if hasattr(init, "server_info") else init.serverInfo
            v.check(info.name == "atc-padel", f"nombre del servidor = {info.name}")
            v.check(bool(info.version), f"versión informada = {info.version}")
            v.check(bool(init.instructions), "trae instrucciones para el modelo")

            print("\n[2] Herramientas expuestas")
            tools = {t.name: t for t in (await s.list_tools()).tools}
            v.check(set(tools) == HERRAMIENTAS, f"las {len(HERRAMIENTAS)} herramientas: {sorted(tools)}")
            for t in tools.values():
                ann = t.annotations
                ro = getattr(ann, "read_only_hint", None) if ann else None
                ro = ro if ro is not None else (getattr(ann, "readOnlyHint", None) if ann else None)
                v.check(ro is True, f"{t.name}: marcada como solo lectura")
                v.check(bool(t.description), f"{t.name}: tiene descripción")

            print("\n[3] listar_zonas")
            z = _datos(await s.call_tool("listar_zonas", {}))
            nombres = [x.get("nombre", x) if isinstance(x, dict) else x for x in z.get("zonas", [])]
            v.check(len(nombres) >= 4, f"devuelve las zonas predefinidas ({len(nombres)})", str(z)[:200])

            print("\n[4] buscar_clubes (GBA Oeste)")
            c = _datos(await s.call_tool("buscar_clubes", {"zona": "GBA Oeste"}))
            clubes = c.get("clubes", [])
            v.check("error" not in c, "sin error", str(c.get("error")))
            v.check(c.get("cantidad", 0) >= 10, f"encuentra clubes ({c.get('cantidad')})")
            v.check(all(x.get("id") and x.get("link", "").startswith("https://") for x in clubes),
                    "todos con id y link https")
            por_nombre = {x["nombre"]: x["id"] for x in clubes}

            print("\n[5] buscar_turnos: mañana 19:00, GBA Oeste, 90 min")
            b = _datos(await s.call_tool("buscar_turnos", {
                "zona": "GBA Oeste", "fecha": "mañana", "hora_desde": "19:00", "duracion_min": 90}))
            turnos = b.get("turnos", [])
            v.check("error" not in b, "sin error", str(b.get("error")))
            print(f"        {b.get('mensaje')}")
            v.check(b.get("resumen", {}).get("clubes_consultados", 0) >= 10, "consulta los clubes de la zona")
            v.check(len(turnos) > 0, f"encuentra turnos ({len(turnos)})")
            v.check(bool(turnos) and all(t["hora_inicio"].startswith("19:00") for t in turnos), "todos empiezan a las 19:00")
            v.check(all(t["duracion_min"] == 90 for t in turnos), "todos duran 90 min")
            v.check(all(t.get("precio") is None or t["precio"] > 0 for t in turnos), "precios positivos")
            v.check(all(t["link"].startswith("https://") for t in turnos), "todos con link")
            orden = [(t["hora_inicio"], normalizar_texto(t["club"])) for t in turnos]
            v.check(orden == sorted(orden), "ordenados por hora y club (sin distinguir mayúsculas ni tildes)")
            v.check(not b.get("errores"), "sin errores parciales de la API", str(b.get("errores"))[:200])

            print("\n[6] buscar_turnos: rango 18-21, cubierta, por localidad (Ramos Mejía)")
            r = _datos(await s.call_tool("buscar_turnos", {
                "zona": "Ramos Mejía", "fecha": "mañana", "hora_desde": "18", "hora_hasta": "21",
                "duracion_min": None, "tipo_cancha": "cubierta"}))
            tr = r.get("turnos", [])
            v.check("error" not in r, "sin error", str(r.get("error")))
            print(f"        {r.get('mensaje')}")
            v.check(bool(tr) and all(t["tipo"] == "Cubierta" for t in tr), f"todas cubiertas ({len(tr)} turnos)")
            v.check(all(18 * 60 <= _min(t["hora_inicio"]) <= 21 * 60 for t in tr), "todas empiezan entre 18 y 21")

            print("\n[7] disponibilidad_club (cruce con el paso 5)")
            muestra = next((t for t in turnos if t["club"] in por_nombre), None)
            if v.check(muestra is not None, "hay un turno del paso 5 con club identificable"):
                d = _datos(await s.call_tool("disponibilidad_club", {
                    "club_id": por_nombre[muestra["club"]], "fecha": "mañana"}))
                v.check("error" not in d, f"sin error ({muestra['club']})", str(d.get("error")))
                v.check(d.get("club", {}).get("nombre") == muestra["club"], "devuelve el club pedido")
                dia = d.get("turnos", [])
                v.check(len(dia) >= 1, f"trae el día completo ({len(dia)} turnos)")
                hit = any(t["cancha"] == muestra["cancha"] and t["hora_inicio"] == muestra["hora_inicio"]
                          and t["duracion_min"] == 90 for t in dia)
                v.check(hit, f"el turno {muestra['hora_inicio']} {muestra['cancha']} figura en el día del club")

            print("\n[8] Manejo de errores")
            e1 = _datos(await s.call_tool("buscar_turnos", {"zona": "GBA Oeste", "fecha": "30/02"}))
            v.check("error" in e1, "fecha inválida -> mensaje de error, no se cae", str(e1)[:150])
            e2 = _datos(await s.call_tool("buscar_turnos", {"zona": "GBA Oeste", "fecha": "mañana",
                                                            "tipo_cancha": "flotante"}))
            v.check("error" in e2, "tipo de cancha inválido -> mensaje de error", str(e2)[:150])
            h = _datos(await s.call_tool("buscar_turnos", {"zona": "CABA", "fecha": "mañana",
                                                           "hora_desde": 20, "duracion_min": "90"}))
            v.check("error" not in h and h.get("parametros", {}).get("hora_desde") == "20:00",
                    "acepta hora como número y duración como texto", str(h)[:150])
            e3 = _datos(await s.call_tool("disponibilidad_club", {"club_id": "no-existe-123", "fecha": "hoy"}))
            v.check("error" in e3 or not e3.get("turnos"), "club inexistente -> error o vacío", str(e3)[:150])
            z2 = _datos(await s.call_tool("listar_zonas", {}))
            v.check(bool(z2.get("zonas")), "el servidor sigue respondiendo después de los errores")

            if completo:
                print("\n[9] Zonas predefinidas (mañana 20:00, cualquier duración)")
                for zona in ("GBA Norte", "GBA Sur", "CABA"):
                    q = _datos(await s.call_tool("buscar_turnos", {
                        "zona": zona, "fecha": "mañana", "hora_desde": "20:00", "duracion_min": None}))
                    v.check("error" not in q and q.get("resumen", {}).get("clubes_consultados", 0) > 0,
                            f"{zona}: {q.get('mensaje') or q.get('error')}")

    print(f"\nTiempo total: {time.monotonic() - t0:.0f} s")
    return v


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--modo", choices=["local", "uvx", "http"], default="local")
    ap.add_argument("--url", help="URL MCP de un servidor ya desplegado (incluye la clave)")
    ap.add_argument("--completo", action="store_true")
    a = ap.parse_args()
    print(f"Validando servidor MCP atc-padel ({'URL remota' if a.url else 'modo ' + a.modo})")
    v = asyncio.run(validar(a.modo, a.completo, a.url))
    print(f"\nResultado: {v.ok} OK, {len(v.fallas)} fallas")
    for f in v.fallas:
        print(f"  - {f}")
    return 1 if v.fallas else 0


if __name__ == "__main__":
    sys.exit(main())
