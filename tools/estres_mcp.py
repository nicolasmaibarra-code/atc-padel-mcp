"""Pruebas adversariales del servidor MCP: entradas raras, tipos incorrectos, casos límite,
llamadas en paralelo y API caída. No valida resultados exactos: registra qué devuelve cada
caso (error claro, resultado, excepción, tiempo) para revisarlo a mano.

Uso:
    python tools/estres_mcp.py              # todos los casos contra la API real
    python tools/estres_mcp.py --filtro fecha
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path

from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

RAIZ = Path(__file__).resolve().parent.parent

B = "buscar_turnos"
D = "disponibilidad_club"
C = "buscar_clubes"
Z = "listar_zonas"

# (grupo, descripción, herramienta, argumentos)
CASOS: list[tuple[str, str, str, dict]] = [
    # --- fechas
    ("fecha", "pasado mañana", B, {"zona": "CABA", "fecha": "pasado mañana", "hora_desde": "20"}),
    ("fecha", "DD/MM/AA (año de 2 dígitos)", B, {"zona": "CABA", "fecha": "19/12/26", "hora_desde": "20"}),
    ("fecha", "DD-MM-AAAA", B, {"zona": "CABA", "fecha": "19-12-2026", "hora_desde": "20"}),
    ("fecha", "fecha pasada", B, {"zona": "CABA", "fecha": "2026-01-10", "hora_desde": "20"}),
    ("fecha", "fecha muy lejana", B, {"zona": "CABA", "fecha": "2027-06-01", "hora_desde": "20"}),
    ("fecha", "día de la semana ('sábado')", B, {"zona": "CABA", "fecha": "sábado", "hora_desde": "20"}),
    ("fecha", "'Mañana' con mayúscula y espacios", B, {"zona": "CABA", "fecha": "  Mañana ", "hora_desde": "20"}),
    ("fecha", "29/02 (año no bisiesto)", B, {"zona": "CABA", "fecha": "29/02", "hora_desde": "20"}),
    ("fecha", "fecha como número", B, {"zona": "CABA", "fecha": 19, "hora_desde": "20"}),
    ("fecha", "ISO con hora", B, {"zona": "CABA", "fecha": "2026-12-19T20:00", "hora_desde": "20"}),
    # --- horas
    ("hora", "hora como entero (19)", B, {"zona": "CABA", "fecha": "mañana", "hora_desde": 19}),
    ("hora", "hora como float (19.5)", B, {"zona": "CABA", "fecha": "mañana", "hora_desde": 19.5}),
    ("hora", "'7pm'", B, {"zona": "CABA", "fecha": "mañana", "hora_desde": "7pm"}),
    ("hora", "'19:30hs'", B, {"zona": "CABA", "fecha": "mañana", "hora_desde": "19:30hs"}),
    ("hora", "'1930'", B, {"zona": "CABA", "fecha": "mañana", "hora_desde": "1930"}),
    ("hora", "'25:00'", B, {"zona": "CABA", "fecha": "mañana", "hora_desde": "25:00"}),
    ("hora", "'19:15' (no es múltiplo de 30)", B, {"zona": "CABA", "fecha": "mañana", "hora_desde": "19:15"}),
    ("hora", "'00:00'", B, {"zona": "CABA", "fecha": "mañana", "hora_desde": "00:00"}),
    ("hora", "'23:30'", B, {"zona": "CABA", "fecha": "mañana", "hora_desde": "23:30"}),
    ("hora", "rango que cruza la medianoche (22 a 1)", B,
     {"zona": "CABA", "fecha": "mañana", "hora_desde": "22", "hora_hasta": "1"}),
    ("hora", "hora_hasta < hora_desde", B, {"zona": "CABA", "fecha": "mañana", "hora_desde": "21", "hora_hasta": "18"}),
    ("hora", "día completo (0 a 24), cualquier duración", B,
     {"zona": "GBA Oeste", "fecha": "mañana", "hora_desde": "0", "hora_hasta": "24", "duracion_min": None}),
    ("hora", "hoy a una hora que ya pasó", B, {"zona": "CABA", "fecha": "hoy", "hora_desde": "08:00"}),
    ("hora", "'tarde'", B, {"zona": "CABA", "fecha": "mañana", "hora_desde": "tarde"}),
    # --- zonas
    ("zona", "zona inexistente", B, {"zona": "Narnia", "fecha": "mañana", "hora_desde": "20"}),
    ("zona", "zona vacía", B, {"zona": "", "fecha": "mañana", "hora_desde": "20"}),
    ("zona", "alias 'zona sur'", B, {"zona": "zona sur", "fecha": "mañana", "hora_desde": "20"}),
    ("zona", "otra provincia (Córdoba)", B, {"zona": "Córdoba", "fecha": "mañana", "hora_desde": "20"}),
    ("zona", "localidad ambigua (San Martín)", B, {"zona": "San Martín", "fecha": "mañana", "hora_desde": "20"}),
    ("zona", "localidad sin tildes (ramos mejia)", B, {"zona": "ramos mejia", "fecha": "mañana", "hora_desde": "20"}),
    ("zona", "texto muy largo", B, {"zona": "x" * 3000, "fecha": "mañana", "hora_desde": "20"}),
    ("zona", "caracteres raros", B, {"zona": "'; DROP TABLE--<script>", "fecha": "mañana", "hora_desde": "20"}),
    ("zona", "radio_km negativo", B, {"zona": "Castelar", "fecha": "mañana", "hora_desde": "20", "radio_km": -5}),
    ("zona", "radio_km 0", B, {"zona": "Castelar", "fecha": "mañana", "hora_desde": "20", "radio_km": 0}),
    ("zona", "radio_km 500", B, {"zona": "Castelar", "fecha": "mañana", "hora_desde": "20", "radio_km": 500}),
    ("zona", "radio_km con zona predefinida", B,
     {"zona": "GBA Norte", "fecha": "mañana", "hora_desde": "20", "radio_km": 3}),
    # --- otros parámetros
    ("param", "duración como string '90'", B, {"zona": "CABA", "fecha": "mañana", "hora_desde": "20", "duracion_min": "90"}),
    ("param", "tipo_cancha 'techada'", B, {"zona": "CABA", "fecha": "mañana", "hora_desde": "20", "tipo_cancha": "techada"}),
    ("param", "deporte fútbol", B, {"zona": "CABA", "fecha": "mañana", "hora_desde": "20", "deporte": "futbol",
                                    "duracion_min": None}),
    ("param", "deporte tenis", B, {"zona": "CABA", "fecha": "mañana", "hora_desde": "10", "deporte": "tenis",
                                   "duracion_min": None}),
    ("param", "max_resultados 0", B, {"zona": "CABA", "fecha": "mañana", "hora_desde": "20", "max_resultados": 0}),
    ("param", "max_resultados negativo", B, {"zona": "CABA", "fecha": "mañana", "hora_desde": "20", "max_resultados": -3}),
    ("param", "parámetro desconocido", B, {"zona": "CABA", "fecha": "mañana", "hora_desde": "20", "precio_max": 10000}),
    ("param", "sin argumentos (todo por defecto)", B, {}),
    # --- disponibilidad_club / buscar_clubes
    ("club", "club_id vacío", D, {"club_id": "", "fecha": "mañana"}),
    ("club", "club_id inexistente numérico", D, {"club_id": "99999999", "fecha": "mañana"}),
    ("club", "club_id con path traversal", D, {"club_id": "../../zones/suggestions?q=a", "fecha": "mañana"}),
    ("club", "club_id como entero", D, {"club_id": 1234, "fecha": "mañana"}),
    ("club", "club_id = nombre del club", D, {"club_id": "PadelHaus", "fecha": "mañana"}),
    ("club", "rango horario en un club", D, {"club_id": "__PRIMER_CLUB__", "fecha": "mañana",
                                             "hora_desde": "18", "hora_hasta": "22", "duracion_min": 90}),
    ("club", "buscar_clubes nombre sin coincidencias", C, {"zona": "CABA", "nombre": "zzzzzz"}),
    ("club", "buscar_clubes por localidad", C, {"zona": "Palermo"}),
    ("club", "listar_zonas con argumento extra", Z, {"x": 1}),
    ("deporte", "listar_deportes", "listar_deportes", {}),
    ("deporte", "deporte inexistente", B, {"zona": "CABA", "fecha": "mañana", "hora_desde": "20", "deporte": "quidditch"}),
    ("deporte", "fútbol (todos los tipos) en GBA Oeste", B,
     {"zona": "GBA Oeste", "fecha": "mañana", "hora_desde": "20", "deporte": "futbol"}),
    ("deporte", "fútbol todo el día en GBA Oeste (demasiadas consultas)", B,
     {"zona": "GBA Oeste", "fecha": "mañana", "hora_desde": "0", "hora_hasta": "24", "deporte": "futbol"}),
    ("deporte", "básquet en un club (disponibilidad_club)", D, {"club_id": "__PRIMER_CLUB__", "fecha": "mañana",
                                                                "deporte": "basquet"}),
    ("deporte", "buscar_clubes de tenis en CABA", C, {"zona": "CABA", "deporte": "tenis"}),
]

# Cada deporte del catálogo, en CABA mañana de 18 a 21 con la duración habitual.
sys.path.insert(0, str(RAIZ / "src"))
from atc_padel.deportes import CATALOGO

CASOS += [("deportes", f"{d.nombre} (CABA, 18 a 21)", B,
           {"zona": "CABA", "fecha": "mañana", "hora_desde": "18", "hora_hasta": "21", "deporte": d.nombre})
          for d in CATALOGO]


def _resumen(res) -> tuple[str, str]:
    err = bool(getattr(res, "is_error", getattr(res, "isError", False)))
    sc = getattr(res, "structured_content", None) or getattr(res, "structuredContent", None)
    if not isinstance(sc, dict):
        txt = " ".join(getattr(c, "text", "") for c in res.content)
        try:
            sc = json.loads(txt)
        except json.JSONDecodeError:
            return ("ERROR_MCP" if err else "TEXTO"), txt[:300]
    if err:
        return "ERROR_MCP", json.dumps(sc, ensure_ascii=False)[:300]
    if "error" in sc:
        return "error", str(sc["error"])[:300]
    partes = []
    if "mensaje" in sc:
        partes.append(sc["mensaje"])
    if "cantidad" in sc:
        partes.append(f"{sc['cantidad']} clubes")
    if "club" in sc:
        partes.append(f"{sc['club'].get('nombre')} {sc.get('fecha')}: {len(sc.get('turnos', []))} turnos")
    if "turnos" in sc and "mensaje" in sc:
        partes.append(f"devueltos={len(sc['turnos'])}")
    for k in ("truncado", "errores", "localidades_no_clasificadas"):
        if sc.get(k):
            partes.append(f"{k}={str(sc[k])[:120]}")
    if "zonas" in sc:
        partes.append(f"{len(sc['zonas'])} zonas")
    return "ok", " | ".join(partes)[:400]


async def _llamar(s, tool, args, timeout=120):
    t0 = time.monotonic()
    try:
        res = await asyncio.wait_for(s.call_tool(tool, args), timeout)
        estado, det = _resumen(res)
    except Exception as e:  # noqa: BLE001
        estado, det = "EXCEPCION", f"{type(e).__name__}: {e}"[:300]
    return estado, det, time.monotonic() - t0


async def correr(filtro: str | None, api_caida: bool) -> None:
    env = dict(os.environ)
    if api_caida:
        # puerto cerrado (rechaza al instante); con ESTRES_API_BASE=https://10.255.255.1/api/v3 se
        # prueba una IP que no responde (timeout)
        env["ATC_API_BASE"] = os.environ.get("ESTRES_API_BASE", "https://127.0.0.1:9/api/v3")
    p = StdioServerParameters(command=sys.executable, args=[str(RAIZ / "src" / "server.py")],
                              cwd=str(RAIZ), env=env)
    async with stdio_client(p) as streams, ClientSession(streams[0], streams[1], read_timeout_seconds=300) as s:
        await s.initialize()
        primer = await s.call_tool(C, {"zona": "GBA Oeste"})
        sc = getattr(primer, "structured_content", None) or json.loads(primer.content[0].text)
        primer_id = (sc.get("clubes") or [{}])[0].get("id", "1")

        casos = [c for c in CASOS if not filtro or filtro in c[0] or filtro in c[1]]
        if api_caida:
            casos = [("caida", "API caída: buscar_turnos", B, {"zona": "CABA", "fecha": "mañana", "hora_desde": "20"}),
                     ("caida", "API caída: localidad", B, {"zona": "Castelar", "fecha": "mañana", "hora_desde": "20"}),
                     ("caida", "API caída: buscar_clubes", C, {"zona": "CABA"}),
                     ("caida", "API caída: disponibilidad_club", D, {"club_id": "123", "fecha": "mañana"})]
        for grupo, desc, tool, args in casos:
            args = {k: (primer_id if v == "__PRIMER_CLUB__" else v) for k, v in args.items()}
            estado, det, dt = await _llamar(s, tool, args)
            print(f"[{grupo}] {desc}\n    {estado} ({dt:.1f} s): {det}")

        if not filtro and not api_caida:
            print("\n[paralelo] 4 búsquedas simultáneas (como cuando Claude llama varias herramientas a la vez)")
            t0 = time.monotonic()
            res = await asyncio.gather(*[
                _llamar(s, B, {"zona": z, "fecha": "mañana", "hora_desde": "20", "duracion_min": None})
                for z in ("GBA Oeste", "GBA Norte", "GBA Sur", "CABA")])
            for (estado, det, dt) in res:
                print(f"    {estado} ({dt:.1f} s): {det[:150]}")
            print(f"    total {time.monotonic() - t0:.1f} s")
            estado, det, dt = await _llamar(s, Z, {})
            print(f"[paralelo] el servidor sigue vivo: {estado} ({dt:.1f} s)")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--filtro")
    ap.add_argument("--api-caida", action="store_true", help="apunta el servidor a una API inexistente")
    a = ap.parse_args()
    asyncio.run(correr(a.filtro, a.api_caida))
    return 0


if __name__ == "__main__":
    sys.exit(main())
