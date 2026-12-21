# atc-padel-mcp

Consultá turnos libres de pádel, tenis, fútbol y cualquier otro deporte de [ATC Sports](https://atcsports.com.ar/) (Alquilá Tu Cancha) sin
entrar club por club. Se puede usar de varias formas:

- **Servidor MCP** para Claude (Desktop, Claude Code, o en la nube para la web y el iPhone): le pedís *«quiero jugar mañana a las 19 en zona
  oeste, 90 minutos, cubierta»* y te devuelve la lista de turnos libres con precio y link.
- **Notebook de Google Colab**: parámetros en un formulario, *Ejecutar todo*, tabla y CSV.
- **Librería Python** (`atc_padel`).

> **Proyecto no oficial.** No tiene relación con ATC Sports. Usa la misma API JSON pública que consume
> su sitio web, que no está documentada y puede cambiar sin aviso. Es de solo lectura: **no reserva
> ni paga**; para reservar se entra al link del club. La disponibilidad cambia en tiempo real.

[![Abrir en Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/nicolasmaibarra-code/atc-padel-mcp/blob/main/notebooks/atc_padel_colab.ipynb)

## Instalación en Claude Desktop

Tres formas, de la más simple a la más manual. Con una alcanza.

### Opción 1: extensión de un clic (recomendada)

1. Descargá [`atc-padel-mcp.mcpb`](https://github.com/nicolasmaibarra-code/atc-padel-mcp/raw/main/extension/atc-padel-mcp.mcpb)
   (el navegador lo baja directo; si lo abre como texto, clic derecho → *Guardar enlace como…*).
2. Hacé doble clic en el archivo. Claude Desktop abre una ventana con los datos de la extensión: tocá **Install**.
   (También podés arrastrar el archivo a la ventana de Claude Desktop, o ir a
   *Settings → Extensions → Advanced settings → Install Extension…*.)
3. Abrí un chat nuevo y probá: *«¿Qué canchas de pádel hay libres mañana a las 19 en zona oeste?»*

Claude Desktop se encarga de Python y las dependencias. La primera consulta puede tardar un poco más
porque se instala todo en ese momento.

> Este formato de extensión para Python (`server.type: "uv"`) figura como experimental en la
> especificación de MCPB. Si la instalación falla, usá la opción 2.

### Opción 2: instalador automático

Instala [`uv`](https://docs.astral.sh/uv/) si hace falta, descarga el servidor, lo prueba y lo agrega a la
configuración de Claude Desktop (guarda una copia de seguridad y no toca nada más).

**Windows**: abrí PowerShell (tecla Windows, escribí *PowerShell*, Enter) y pegá:

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://raw.githubusercontent.com/nicolasmaibarra-code/atc-padel-mcp/main/instalar/instalar_windows.ps1 | iex"
```

**macOS**: abrí Terminal (Cmd+Espacio, escribí *Terminal*, Enter) y pegá:

```bash
curl -LsSf https://raw.githubusercontent.com/nicolasmaibarra-code/atc-padel-mcp/main/instalar/instalar_macos.sh | bash
```

Después **cerrá Claude Desktop por completo** (en Windows: clic derecho en el ícono de la bandeja → *Quit*;
en macOS: Cmd+Q) y volvé a abrirlo. En *Settings → Developer* vas a ver `atc-padel` como *running*.

### Opción 3: manual

1. Instalá [`uv`](https://docs.astral.sh/uv/getting-started/installation/).
2. En Claude Desktop: *Settings → Developer → Edit Config*. Se abre
   `claude_desktop_config.json` (Windows: `%APPDATA%\Claude\`, macOS: `~/Library/Application Support/Claude/`).
3. Agregá dentro de `"mcpServers"`:

```json
"atc-padel": {
  "command": "uvx",
  "args": ["--from", "git+https://github.com/nicolasmaibarra-code/atc-padel-mcp", "atc-padel-mcp"]
}
```

4. Reiniciá Claude Desktop. Si no aparece, reemplazá `"uvx"` por la ruta completa
   (Windows: `C:\\Users\\<usuario>\\.local\\bin\\uvx.exe`; macOS: `/Users/<usuario>/.local/bin/uvx`).

### Siempre disponible (en la nube, gratis)

Para usarlo desde Claude en la web y en el iPhone sin tener la PC prendida, se puede desplegar en
Render (plan gratuito) con una URL secreta. Pasos en [`docs/nube.md`](docs/nube.md).

### Claude Code

```bash
claude mcp add atc-padel -- uvx --from git+https://github.com/nicolasmaibarra-code/atc-padel-mcp atc-padel-mcp
```

### Si algo no anda

- **No aparece la herramienta:** cerrá Claude Desktop del todo (no alcanza con cerrar la ventana) y abrilo de nuevo.
- **«spawn uvx ENOENT» o «command not found»:** Claude Desktop no encuentra `uv`. Usá el instalador
  (opción 2), que guarda la ruta completa.
- **Logs:** archivos `mcp*.log` en `%APPDATA%\Claude\logs` (Windows) o `~/Library/Logs/Claude` (macOS).

## Herramientas

| Herramienta | Para qué |
|---|---|
| `buscar_turnos` | Turnos libres en una zona: fecha, hora exacta o rango, duración, cubierta/descubierta. Ordenados por hora y club. |
| `disponibilidad_club` | Todo el día de un club, por cancha. |
| `buscar_clubes` | Clubes de una zona (id, dirección, link), con filtro por nombre. |
| `listar_zonas` | Zonas predefinidas y sus localidades. |
| `listar_deportes` | Deportes de ATC y su duración de turno habitual. |

Deportes: todos los de ATC (31): pádel (por defecto), pádel single, tenis, squash, pickleball, beach tenis, padbol, ping pong, frontón, fútbol (4 a 11, o «fútbol» para todos los tipos), fútgolf, futvóley, básquet (3vs3, 5vs5), vóley, beach volley, hockey, handball, golf virtual, natación, surf y patinaje. Si no se indica duración se usa la habitual del deporte (pádel 90 min, tenis y fútbol 60).

«Pádel single» busca también en las canchas cargadas como «Pádel» que dicen single o 1vs1 en el nombre, que es
lo que hace la mayoría de los clubes.

Fechas: «hoy», «mañana», «sábado», AAAA-MM-DD o DD/MM.

`zona` acepta `GBA Oeste`, `GBA Norte`, `GBA Sur`, `CABA` (o «zona oeste», «capital»…) o cualquier
localidad o barrio («Castelar», «Palermo»), que toma los clubes a menos de 5 km más los que
declaran esa localidad (o solo por distancia, con `radio_km`).

Ejemplos de pedidos:

- «¿Qué canchas de pádel hay libres mañana a las 19 en zona oeste, 90 minutos?»
- «Buscame algo cubierto en Ramos Mejía el sábado entre las 18 y las 21.»
- «¿Hay canchas de fútbol 5 libres hoy a las 21 en Palermo?»
- «Tenis mañana a la mañana en zona norte.»
- «¿Qué turnos le quedan hoy a PadelHaus después de las 20?»

## Notebook de Colab

[`notebooks/atc_padel_colab.ipynb`](notebooks/atc_padel_colab.ipynb). Se cambia solo la celda de parámetros
(deporte, zona, fecha, hora o rango, tipo de cancha, duración) y se corre *Entorno de ejecución →
Ejecutar todo*. Devuelve la tabla con link para reservar, un resumen (clubes consultados, clubes con
disponibilidad, turnos) y, opcionalmente, el CSV. No instala nada: el código va embebido.

## Librería

```bash
pip install "git+https://github.com/nicolasmaibarra-code/atc-padel-mcp"
```

```python
from atc_padel import buscar_turnos, a_dataframe

r = buscar_turnos(zona="GBA Oeste", fecha="mañana", hora_desde="19:00", duracion_min=90,
                  tipo_cancha="indistinto")
print(r.mensaje())
df = a_dataframe(r)   # requiere pandas
```

## Cómo funciona

Ver [`docs/api.md`](docs/api.md). En resumen:

- `GET https://atcsports.io/api/v3/availability/sportclubs?date_time=…&sport_id=7&geohash_9=…` devuelve
  los clubes en ~20 km de un punto con sus turnos libres en una ventana de ±90 min. Es lo que usa la
  página de resultados del sitio. Con eso una búsqueda de GBA Oeste a una hora cuesta 4 llamadas.
- `GET https://atcsports.io/api/v3/availability/sportclubs/{id}?date=…` devuelve el día completo de un club.
- «Cubierta» es un atributo de cada cancha, no del club.
- La duración cambia precio **y** disponibilidad: a la misma hora un club puede ofrecer 60 y 120 min y no 90.
- ATC no tiene un catálogo de zonas: cada zona predefinida es un conjunto de puntos de consulta más una
  lista de localidades ([`zonas.py`](src/atc_padel/zonas.py)). Las localidades que no están en ninguna lista
  se informan como «no clasificadas» para poder agregarlas.

**Validación (17/12/2026):** para *GBA Oeste, 18/12, 18:00–21:00* el modo rápido (4 llamadas) y el modo
detallado (una llamada por club, 49 clubes) devolvieron exactamente los mismos 402 turnos. Se contrastaron
turnos, duraciones y precios contra la web renderizada en tres clubes y coincidieron.

**Uso respetuoso:** llamadas secuenciales con al menos 0,4–0,5 s entre una y otra, caché de 2 minutos en el
servidor MCP y `User-Agent` de navegador normal. `robots.txt` de ambos dominios permite el acceso.

## Desarrollo

```bash
uv venv && uv pip install -e ".[dev]"
pytest                    # tests offline con respuestas grabadas de la API
pytest -m online          # un test contra la API real
python tools/validar_mcp.py --completo   # levanta el servidor MCP por stdio y prueba todas las herramientas contra la API real
python tools/estres_mcp.py               # casos límite y entradas raras contra el servidor MCP (para revisar a mano)
python tools/horarios_mcp.py             # horarios raros × varios deportes; verifica que cada turno respete lo pedido
python tools/validar_mcp.py --modo http  # lo mismo contra el servidor HTTP (el que corre en la nube)
ATC_MCP_TOKEN=<clave> atc-padel-mcp-http   # servidor HTTP local
python tools/build_notebook.py   # regenerar el notebook después de tocar src/
npx -y @anthropic-ai/mcpb@2.1.2 pack . extension/atc-padel-mcp.mcpb   # regenerar la extensión
```

## Limitaciones

- Los clubes publican turnos con hasta 7 días de anticipación.
- La API no está documentada: si ATC la cambia, esto se rompe.
- Solo Argentina y, en las zonas predefinidas, AMBA. Otras ciudades funcionan buscando por localidad.
- Los turnos que cruzan la medianoche se consultan con la fecha del día siguiente.
- No reserva ni paga (fuera del alcance de esta versión).

## Licencia

MIT. Ver [LICENSE](LICENSE).
