# API de ATC Sports (relevada en diciembre de 2026)

No es una API documentada. Se relevó leyendo el JavaScript de `atcsports.com.ar` (Next.js) y
probando las llamadas. Base: `https://atcsports.io/api/v3`. Las consultas de disponibilidad no
requieren autenticación; las de reservas, pagos y perfil sí (no se usan).

## `GET /zones/suggestions`

Autocompletado de localidades del buscador.

| Parámetro | Ejemplo |
|---|---|
| `q` | `Moron` |
| `country` | `AR` |

```json
{"zones": [{"description": "Morón, Provincia de Buenos Aires, Argentina", "main_text": "Morón",
            "place_id": "ChIJ…", "geohash_9": "69y6f5hdg"}]}
```

## `GET /availability/sportclubs`

Buscador de clubes (página `/results` del sitio).

| Parámetro | Ejemplo | Nota |
|---|---|---|
| `date_time` | `2026-12-18T19:00` | Hora local. La respuesta trae turnos que empiezan entre `date_time − 90 min` y `date_time + 90 min`. |
| `sport_id` | `7` | Id del deporte (pádel = 7, tenis = 8...; catálogo abajo). Solo devuelve clubes con ese deporte y turnos de canchas de ese deporte. Las categorías «Fútbol» (1) y «Básquet» (31) no devuelven nada: hay que buscar por cada tipo. |
| `geohash_9` | `69y6f5hdg` | Centro de la búsqueda. Radio observado: ~20 km. |
| `duration` | — | Se ignora: la respuesta trae todas las duraciones. |

Respuesta (recortada):

```json
{"sportclubs": [{
  "id": "1248", "name": "LA CATEDRAL PADEL Y FUTBOL", "permalink": "la-catedral-padel-y-futbol",
  "location": {"name": "MONSEÑOR BUFANO 2 A", "lat": -34.66, "lng": -58.59,
               "zone": {"name": "Villa Luzuriaga", "timezone": "America/Buenos_Aires"}},
  "courts": {"4488": {"id": "4488", "name": "Cancha 1 Padel", "is_roofed": true,
                      "has_lighting": true, "surface_type": "blindex-synthetic", "sport_ids": ["7"]}},
  "available_slots": [{"court_id": "4488", "start": "2026-12-18T20:00-03:00", "duration": 60,
                       "price": {"cents": 3600000, "currency": "ARS"}}]
}]}
```

## `GET /availability/sportclubs/{id}`

Disponibilidad de un club para un día completo (página `/venues/{permalink}`).

| Parámetro | Ejemplo |
|---|---|
| `date` | `2026-12-18` |

Trae `available_courts[]`, cada una con `is_roofed`, `sport_ids` (incluye canchas de otros deportes)
y `available_slots[]` (`start`, `duration`, `price`).

## Link al club

`https://atcsports.com.ar/venues/{permalink}?dia=AAAA-MM-DD&horario=HH:MM&tipoDeporte=7`

## Observaciones

- `price.cents / 100` = precio del turno en ARS.
- Las duraciones de pádel que aparecen son 30, 60, 90 y 120 min; cada club decide cuáles ofrece en cada horario.
- `location.zone.name` lo carga cada club y no es uniforme («Capital Federal», «CABA», «GBA Oeste», localidades).
- Las dos vías (buscador y detalle por club) dieron los mismos turnos en la validación.

## Horizonte

Los clubes publican turnos con hasta 7 días de anticipación (relevado el 17/12/2026: hoy + 7 trae
turnos; hoy + 8 en adelante, los clubes aparecen pero sin turnos).

## Deportes

No hay endpoint con el catálogo: está embebido en el JavaScript del sitio (`_app-*.js`, objetos
`{id, name, default_duration, durations, parent_id, ...}`). Copia en
[`src/atc_padel/deportes.py`](../src/atc_padel/deportes.py). Relevado el 17/12/2026; se probó cada id
contra `/availability/sportclubs` en AMBA, Córdoba y Mar del Plata.

| Id | Deporte | Duración habitual (min) |
|---|---|---|
| 7 | Pádel | 90 |
| 28 | Pádel single (ver nota) | 90 |
| 8 | Tenis | 60 |
| 9 | Squash | 60 |
| 25 | Pickleball | 90 |
| 22 | Beach tenis | 60 |
| 14 | Padbol | 60 |
| 17 | Ping pong | 60 |
| 21 | Frontón | 60 |
| 1 | Fútbol (categoría: 29, 2, 15, 3, 13, 4, 16, 5) | 60 |
| 29 / 2 / 15 / 3 / 13 / 4 / 16 / 5 | Fútbol 4 / 5 / 6 / 7 / 8 / 9 / 10 / 11 | 60 |
| 19 | Fútgolf | 10 |
| 26 | Futvóley | 30 |
| 31 | Básquet (categoría: 30, 6) | 60 |
| 30 / 6 | Básquet 3vs3 / 5vs5 | 60 |
| 10 | Vóley | 60 |
| 33 | Beach volley | 60 |
| 12 | Hockey | 60 |
| 11 | Handball | 120 |
| 32 | Golf virtual | 60 |
| 20 | Natación | 60 |
| 18 | Surf | 60 |
| 34 | Patinaje | 60 |

**Pádel single.** La mayoría de los clubes no usa el id 28: carga la cancha como pádel (7) y pone
«single», «singles» o «1vs1» en el nombre (9 de las 11 canchas encontradas el 21/12/2026 en AMBA,
Córdoba, La Plata y Mendoza). Por eso se consultan los dos ids y del 7 se toman las canchas cuyo nombre
lo dice. Como 4 de las 11 se alquilan solo por 60 min, sin indicar duración se busca cualquiera.
