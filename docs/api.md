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
| `sport_id` | `7` | Pádel = 7, tenis = 8, squash = 9, fútbol 5 = 2, fútbol 6 = 15, fútbol 7 = 3, fútbol 8 = 13, fútbol 9 = 4, fútbol 11 = 5 (deducidos de los nombres de las canchas; la API no publica el catálogo). Solo devuelve clubes con ese deporte y turnos de canchas de ese deporte. |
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
