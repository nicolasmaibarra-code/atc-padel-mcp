"""Pruebas de horarios raros × deportes contra el servidor MCP real.

Para cada combinación llama a buscar_turnos por stdio (como Claude Desktop) y clasifica:
- OK: devolvió turnos y TODOS cumplen lo pedido (fecha, hora de inicio en rango, deporte).
- VACIO: sin turnos, con mensaje.
- ERROR: mensaje de error claro (entrada inválida).
- FALLA: excepción, error del protocolo MCP, respuesta que viola lo pedido o tarda demasiado.

Uso:
    python tools/horarios_mcp.py                # todos los casos
    python tools/horarios_mcp.py --filtro tenis
Sale con código 1 si hay alguna FALLA.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from datetime import timedelta
from pathlib import Path

from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "src"))
from atc_padel.core import hoy, normalizar_texto
from atc_padel.deportes import resolver_deporte

LENTO_S = 45  # más que esto se considera falla (Claude Desktop corta cerca de los 60 s)

DEPORTES = ["padel", "padel single", "tenis", "futbol 5", "futbol", "squash", "basquet", "pickleball", "voley"]

# (descripción, hora_desde, hora_hasta, duracion_min); "omitir" = no se manda el parámetro
HORARIOS: list[tuple[str, object, object, object]] = [
    ("medianoche exacta", "00:00", "omitir", "omitir"),
    ("madrugada 3 a 6", "3", "6", None),
    ("6am", "6am", "omitir", "omitir"),
    ("12am (= 00:00)", "12am", "omitir", "omitir"),
    ("12pm (= mediodía)", "12pm", "omitir", "omitir"),
    ("23:59", "23:59", "omitir", "omitir"),
    ("24 como inicio", "24", "omitir", "omitir"),
    ("23:30 a 24:00", "23:30", "24:00", None),
    ("rango 0 a 24, cualquier duración", "0", "24", None),
    ("minutos raros 19:07", "19:07", "omitir", "omitir"),
    ("rango con minutos raros 18:07 a 19:53", "18:07", "19:53", None),
    ("hora como número 7.5", 7.5, "omitir", "omitir"),
    ("hora como entero 0", 0, "omitir", "omitir"),
    ("hora con coma 19,30", "19,30", "omitir", "omitir"),
    ("hora con espacio 19 30", "19 30", "omitir", "omitir"),
    ("19:30:00 con segundos", "19:30:00", "omitir", "omitir"),
    ("hora_hasta igual a hora_desde", "20", "20", "omitir"),
    ("rango invertido 22 a 8", "22", "8", "omitir"),
    ("hora negativa", "-1", "omitir", "omitir"),
    ("hora 99", "99", "omitir", "omitir"),
    ("hora vacía", "", "omitir", "omitir"),
    ("'mediodía'", "mediodía", "omitir", "omitir"),
    ("duración 45 (no estándar)", "20", "omitir", 45),
    ("duración 30", "20", "21", 30),
    ("duración 120 de noche", "22", "23:30", 120),
]


def _datos(res) -> tuple[bool, dict]:
    err = bool(getattr(res, "is_error", getattr(res, "isError", False)))
    sc = getattr(res, "structured_content", None) or getattr(res, "structuredContent", None)
    if not isinstance(sc, dict):
        txt = " ".join(getattr(c, "text", "") for c in res.content)
        try:
            sc = json.loads(txt)
        except json.JSONDecodeError:
            sc = {"_texto": txt}
    return err, sc


def _min(h: str) -> int:
    hh, mm = h.split(":")[:2]
    return int(hh) * 60 + int(mm)


def _verificar(sc: dict, deporte: str) -> list[str]:
    """Problemas de coherencia entre lo pedido (sc['parametros']) y los turnos devueltos."""
    p = sc.get("parametros") or {}
    problemas = []
    if not p:
        return ["respuesta sin parámetros"]
    desde, hasta = _min(p["hora_desde"]), _min(p["hora_hasta"])
    dep = resolver_deporte(deporte)
    validos = {normalizar_texto(resolver_deporte(i).nombre) for i in dep.ids_api}
    if dep.nombre == "Pádel":
        validos.add("padel single")  # canchas de pádel que dicen single en el nombre
    for t in sc.get("turnos", []):
        if t["fecha"] != p["fecha"]:
            problemas.append(f"fecha {t['fecha']} != {p['fecha']}")
        if not desde <= _min(t["hora_inicio"]) <= hasta:
            problemas.append(f"hora {t['hora_inicio']} fuera de {p['hora_desde']}-{p['hora_hasta']}")
        if normalizar_texto(t.get("deporte", "")) not in validos:
            problemas.append(f"deporte {t.get('deporte')!r} no es {dep.nombre}")
        if isinstance(p["duracion_min"], int) and t["duracion_min"] != p["duracion_min"]:
            problemas.append(f"duración {t['duracion_min']} != {p['duracion_min']}")
    return sorted(set(problemas))[:3]


async def correr(filtro: str | None) -> int:
    env = dict(os.environ)
    srv = StdioServerParameters(command=sys.executable, args=[str(RAIZ / "src" / "server.py")],
                                cwd=str(RAIZ), env=env)
    fecha = (hoy() + timedelta(days=1)).isoformat()
    conteo = {"OK": 0, "VACIO": 0, "ERROR": 0, "FALLA": 0}
    fallas = []
    async with stdio_client(srv) as st, ClientSession(st[0], st[1], read_timeout_seconds=300) as s:
        await s.initialize()
        for deporte in DEPORTES:
            for desc, hd, hh, dur in HORARIOS:
                nombre = f"{deporte} | {desc}"
                if filtro and filtro not in nombre:
                    continue
                args = {"zona": "CABA", "fecha": fecha, "deporte": deporte, "hora_desde": hd}
                if hh != "omitir":
                    args["hora_hasta"] = hh
                if dur != "omitir":
                    args["duracion_min"] = dur
                t0 = time.monotonic()
                try:
                    err, sc = _datos(await asyncio.wait_for(s.call_tool("buscar_turnos", args), 120))
                    dt = time.monotonic() - t0
                    if err:
                        clase, det = "FALLA", f"error MCP: {str(sc)[:160]}"
                    elif "error" in sc:
                        clase, det = "ERROR", sc["error"][:160]
                    else:
                        probs = _verificar(sc, deporte)
                        n = len(sc.get("turnos", []))
                        if probs:
                            clase, det = "FALLA", "; ".join(probs)
                        else:
                            clase = "OK" if n else "VACIO"
                            det = sc.get("mensaje", "")[:160]
                    if dt > LENTO_S:
                        clase, det = "FALLA", f"tardó {dt:.0f} s. {det}"
                except Exception as e:  # noqa: BLE001
                    dt = time.monotonic() - t0
                    clase, det = "FALLA", f"{type(e).__name__}: {e}"[:160]
                conteo[clase] += 1
                if clase == "FALLA":
                    fallas.append(f"{nombre}: {det}")
                print(f"{clase:6} {dt:5.1f}s  {nombre}\n        {det}")
    print(f"\nFecha de prueba: {fecha} | " + " | ".join(f"{k}: {v}" for k, v in conteo.items()))
    for f in fallas:
        print("  FALLA", f)
    return 1 if fallas else 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--filtro")
    a = ap.parse_args()
    return asyncio.run(correr(a.filtro))


if __name__ == "__main__":
    sys.exit(main())
