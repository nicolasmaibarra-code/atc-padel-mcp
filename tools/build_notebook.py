"""Genera notebooks/atc_padel_colab.ipynb a partir del código del paquete.

El notebook es autocontenido (no instala el paquete): la celda «Código» es una copia
de src/atc_padel/zonas.py + deportes.py + core.py. Correr después de cambiar el paquete:

    python tools/build_notebook.py
"""

from __future__ import annotations

import json
import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
SRC = RAIZ / "src" / "atc_padel"
SALIDA = RAIZ / "notebooks" / "atc_padel_colab.ipynb"


def _codigo_embebido() -> str:
    partes = []
    for nombre in ("zonas.py", "deportes.py", "core.py"):
        txt = (SRC / nombre).read_text(encoding="utf-8")
        txt = re.sub(r"^from __future__ import annotations\n", "", txt, flags=re.MULTILINE)
        txt = re.sub(r"^from \.\w+ import (?:\([^)]*\)|.*)\n", "", txt, flags=re.MULTILINE)
        partes.append(f"# {'=' * 70}\n# {nombre}\n# {'=' * 70}\n{txt}")
    cabecera = (
        "# @title Código (generado desde src/atc_padel; no hace falta tocarlo)\n"
        "from __future__ import annotations\n"
    )
    return cabecera + "\n".join(partes)


def md(texto: str) -> dict:
    return {"cell_type": "markdown", "metadata": {}, "source": texto.strip("\n").splitlines(True)}


def code(texto: str, form: bool = False) -> dict:
    meta = {"cellView": "form"} if form else {}
    return {"cell_type": "code", "metadata": meta, "execution_count": None, "outputs": [],
            "source": texto.strip("\n").splitlines(True)}


INTRO = """
# Turnos libres de pádel y otros deportes en ATC Sports

Consulta [atcsports.com.ar](https://atcsports.com.ar/) y lista **todas** las canchas libres de una zona
según los filtros, sin entrar club por club.

**Uso:** cambiá la celda de parámetros y hacé *Entorno de ejecución → Ejecutar todo*.

Solo lectura: no reserva ni paga. Para reservar, entrá al link de cada turno.
Proyecto no oficial, sin relación con ATC; usa la misma API pública que consume su web.
La disponibilidad cambia en tiempo real.
"""

PARAMS = """
# @title Parámetros de búsqueda
# Deporte: elegí de la lista o escribí otro de ATC (p. ej. "Fútbol 7", "Básquet 3vs3", "Padbol")
DEPORTE = "Pádel"  # @param ["Pádel", "Tenis", "Fútbol", "Fútbol 5", "Fútbol 7", "Squash", "Pickleball", "Básquet", "Vóley", "Hockey", "Ping pong", "Pádel single"] {allow-input: true}
# Zona predefinida, o escribí una localidad o barrio (p. ej. "Castelar", "Palermo")
ZONA = "GBA Oeste"  # @param ["GBA Oeste", "GBA Norte", "GBA Sur", "CABA"] {allow-input: true}
# Solo si ZONA es una localidad: distancia máxima en km (0 = 5 km más los clubes que declaran esa localidad)
RADIO_KM = 0  # @param {type:"slider", min:0, max:20, step:1}
# "hoy", "mañana", AAAA-MM-DD o DD/MM/AAAA
FECHA = "mañana"  # @param {type:"string"}
# Hora de inicio: "19:00", "19", "19hs", "7pm"...
HORA_DESDE = "19:00"  # @param {type:"string"}
# Vacío = hora exacta. Con valor = rango de hora de INICIO (p. ej. 18:00 a 21:00)
HORA_HASTA = ""  # @param {type:"string"}
TIPO_CANCHA = "Indistinto"  # @param ["Indistinto", "Cubierta", "Descubierta"]
# "Habitual" = la duración típica del deporte (pádel 90, tenis y fútbol 60...)
DURACION_MIN = "Habitual"  # @param ["Habitual", "60", "90", "120", "30", "Cualquiera"]
# rapido: buscador por zona (pocas llamadas). detallado: una llamada por club (más lento).
MODO = "rapido"  # @param ["rapido", "detallado"]
EXPORTAR_CSV = False  # @param {type:"boolean"}
"""

DOC = """
## Cómo funciona

El sitio es una SPA (Next.js) que consume una API JSON pública en `https://atcsports.io/api/v3`.
Para consultar disponibilidad no hace falta login, token ni cookies: alcanza con un `User-Agent` normal.

| Endpoint | Parámetros | Devuelve |
|---|---|---|
| `GET /zones/suggestions` | `q` (texto), `country=AR` | Localidades con su `geohash_9` (autocompletado del buscador) |
| `GET /availability/sportclubs` | `date_time=AAAA-MM-DDTHH:MM`, `sport_id`, `geohash_9` | Clubes en un radio de ~20 km del punto, con canchas (`courts`) y turnos libres (`available_slots`) en una ventana de **±90 min** alrededor de `date_time` |
| `GET /availability/sportclubs/{id}` | `date=AAAA-MM-DD` | Disponibilidad del club para todo el día, por cancha (`available_courts[].available_slots`) |

**Cómo se mapean los filtros**

| Filtro | Cómo se aplica |
|---|---|
| Deporte | `sport_id` (pádel = 7, tenis = 8...; catálogo en `deportes.py`). «Fútbol» y «Básquet» son categorías: se consulta cada tipo (fútbol 4 a 11, básquet 3vs3 y 5vs5). Se descartan canchas de otros deportes del mismo club. |
| Zona | ATC no tiene un catálogo de zonas: busca por punto + radio. Cada zona predefinida tiene varios **centros** (geohash) y una **lista de localidades**; un club entra si su localidad (`location.zone.name`) está en la lista. Si escribís una localidad, se resuelve con `/zones/suggestions` y entran los clubes a menos de 5 km más los que declaran esa localidad, o solo por distancia si se fija `RADIO_KM`. Los clubes con localidades que no figuran en ninguna zona se informan al final para poder agregarlas. |
| Fecha y horario | La fecha va en `date_time`. Como la ventana es de ±90 min, un rango largo se cubre con varias consultas. Se filtra por **hora de inicio** dentro de [desde, hasta]. |
| Cubierta | Es un atributo **de cada cancha** (`is_roofed`), no del club: un club puede tener canchas de los dos tipos. |
| Duración | La API devuelve cada turno con su duración (30, 60, 90 o 120 min) y su precio. **La duración cambia el precio y la disponibilidad**: a la misma hora un club puede ofrecer 60 y 120 min y no 90. El filtro es por duración exacta. |
| Precio | `price.cents / 100`, en ARS, por el turno completo. |
| Link | `https://atcsports.com.ar/venues/{permalink}?dia=…&horario=…&tipoDeporte=7` (la página del club con el día y la hora). |

Las llamadas son secuenciales, con 0,5 s de pausa entre una y otra.
"""

RUN = """
# @title Buscar
import logging

logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s", force=True)

cliente = ATCClient(delay=0.5)
_zona = ZONA.strip()
_es_predefinida = _zona in ZONAS or normalizar_texto(_zona) in _ALIAS
try:
    resultado = buscar_turnos(
        zona=_zona,
        fecha=FECHA,
        hora_desde=HORA_DESDE,
        hora_hasta=HORA_HASTA or None,
        duracion_min={"Cualquiera": None, "Habitual": "auto"}.get(DURACION_MIN, DURACION_MIN),
        tipo_cancha=TIPO_CANCHA,
        deporte=DEPORTE,
        modo=MODO,
        radio_km=None if _es_predefinida or not RADIO_KM else RADIO_KM,
        client=cliente,
    )
except (ValueError, ATCError) as e:  # parámetro inválido o ATC sin responder: mensaje sin traceback
    raise SystemExit(f"No se pudo buscar: {e}") from None
print(resultado.mensaje())
for e in resultado.errores:
    print("  error:", e)
"""

TABLA = """
# @title Resultados
import html

import pandas as pd
from IPython.display import HTML, display

df = a_dataframe(resultado)

if df.empty:
    print("SIN RESULTADOS:", resultado.mensaje())
    if resultado.clubes_consultados:
        print("Probá con otra duración (DURACION_MIN = 'Cualquiera'), un rango horario (HORA_HASTA) "
              "o TIPO_CANCHA = 'Indistinto'.")
else:
    vista = df.drop(columns=["club_id", "cancha_id", "superficie", "moneda"]).copy()
    vista["precio"] = vista["precio"].map(lambda p: "" if pd.isna(p) else f"$ {p:,.0f}".replace(",", "."))
    for col in vista.columns:
        if col != "link":
            vista[col] = vista[col].map(lambda v: html.escape(str(v)))
    vista["link"] = vista["link"].map(
        lambda u: f'<a href="{html.escape(u)}" target="_blank" rel="noopener">Reservar</a>')
    vista = vista.rename(columns={
        "deporte": "Deporte", "club": "Club", "direccion": "Dirección", "localidad": "Localidad",
        "cancha": "Cancha", "tipo": "Tipo", "fecha": "Fecha", "hora_inicio": "Hora",
        "duracion_min": "Duración (min)", "precio": "Precio", "link": "Link"})
    display(HTML(vista.to_html(index=False, escape=False)))
"""

RESUMEN = """
# @title Resumen
r = resultado.resumen()
print(f"Clubes consultados:         {r['clubes_consultados']}")
print(f"Clubes con disponibilidad:  {r['clubes_con_disponibilidad']}")
print(f"Turnos encontrados:         {r['turnos_encontrados']}")
print(f"Errores:                    {r['errores']}")
print(f"Llamadas a la API:          {r['llamadas_api']}")
if resultado.localidades_no_clasificadas:
    print("\\nLocalidades que la API devolvió y no están en ninguna zona (se pueden agregar en ZONAS):")
    for loc, n in sorted(resultado.localidades_no_clasificadas.items()):
        print(f"  - {loc} ({n} club/es)")
"""

CSV = """
# @title Exportar a CSV
if EXPORTAR_CSV:
    if df.empty:
        print("No hay resultados para exportar.")
    else:
        p = resultado.parametros
        _slug = re.sub(r"[^a-z0-9]+", "_", normalizar_texto(f"{p['deporte']} {p['zona']}")).strip("_")[:40]
        nombre = f"turnos_{_slug}_{p['fecha']}.csv"
        df.to_csv(nombre, index=False, encoding="utf-8-sig")
        print("Guardado:", nombre)
        try:
            from google.colab import files
            files.download(nombre)
        except ImportError:
            pass
else:
    print("EXPORTAR_CSV está desactivado.")
"""


def main() -> None:
    nb = {
        "nbformat": 4,
        "nbformat_minor": 0,
        "metadata": {
            "colab": {"provenance": [], "toc_visible": True},
            "kernelspec": {"name": "python3", "display_name": "Python 3"},
            "language_info": {"name": "python"},
        },
        "cells": [
            md(INTRO), code(PARAMS, form=True), md(DOC), code(_codigo_embebido(), form=True),
            code(RUN, form=True), code(TABLA, form=True), code(RESUMEN, form=True),
            code(CSV, form=True),
        ],
    }
    SALIDA.parent.mkdir(parents=True, exist_ok=True)
    SALIDA.write_text(json.dumps(nb, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("escrito", SALIDA.relative_to(RAIZ))


if __name__ == "__main__":
    main()
