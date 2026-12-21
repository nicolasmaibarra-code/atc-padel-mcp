# Tener el MCP siempre disponible (Render, gratis)

Con esto el servidor corre en la nube y lo usás desde Claude en la web, en Claude Desktop y en el
iPhone, sin tener la PC prendida. Es para uso personal: el acceso lo controla una clave secreta que
va en la URL.

## Cómo queda armado

- **Render, plan gratuito** ([render.com/docs/free](https://render.com/docs/free)): sin tarjeta, 750
  horas por mes. El servicio se duerme tras 15 minutos sin tráfico y tarda alrededor de 1 minuto en
  despertar.
- **Despertador**: un monitor externo gratuito ([UptimeRobot](https://uptimerobot.com/pricing/), cada 5
  minutos) pide `/salud` para que no se duerma. Un servicio prendido todo el mes usa ~744 horas,
  dentro de las 750. `/salud` no consulta a ATC. El workflow `.github/workflows/despertador.yml` queda
  solo como respaldo: está programado cada 10 minutos, pero GitHub no garantiza la frecuencia y en la
  práctica lo corrió 4 veces en un día (medido el 20 y 21/12/2026).
- **Clave secreta**: el MCP responde solo en `/mcp/<clave>`; cualquier otra ruta da 404. La clave la
  genera Render al crear el servicio (variable `ATC_MCP_TOKEN`).
- **Límite**: 60 pedidos por minuto (variable `ATC_MAX_POR_MINUTO`), para no saturar a ATC.
- **Configuración**: `render.yaml` (Blueprint de Render) y `src/atc_padel/http_server.py`.

## Pasos

### 1. Crear el servicio en Render

1. Entrá a [dashboard.render.com](https://dashboard.render.com) y tocá **New → Blueprint**.
2. Conectá GitHub si te lo pide y elegí el repo `atc-padel-mcp`. Si no aparece, dale acceso a ese
   repo a la app de Render en GitHub (*Configure account* en la misma pantalla).
3. Render lee `render.yaml` y muestra un servicio web `atc-padel-mcp` en el plan **Free**. Poné un
   nombre para el Blueprint (cualquiera) y tocá **Deploy Blueprint** (o **Apply**).
4. Esperá a que el deploy termine (2 a 4 minutos). El estado pasa a **Live**.

### 2. Copiar la URL del conector

En el servicio, abrí **Logs** y buscá la línea:

```
URL del conector para Claude: https://atc-padel-mcp.onrender.com/mcp/<clave>
```

Copiala entera. Es secreta: no la compartas ni la subas al repo.

### 3. Agregar el conector en Claude

En [claude.ai](https://claude.ai): **Settings → Connectors → Add custom connector**. Nombre: por
ejemplo «ATC turnos». URL: la del paso 2. Sin OAuth. Queda disponible en la web, en Claude Desktop y
en la app del iPhone con la misma cuenta. El plan gratuito permite un conector personalizado
([soporte de Claude](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp)).

Probá: *«¿Qué canchas de pádel hay libres mañana a las 19 en zona oeste?»*

### 4. Activar el despertador

1. Creá una cuenta gratis en [uptimerobot.com](https://uptimerobot.com/).
2. Agregá un monitor nuevo de tipo **HTTP(s)**, con la URL
   `https://atc-padel-mcp.onrender.com/salud` y un intervalo de **5 minutos**.

Usá siempre la dirección de `/salud`, nunca la URL con la clave. De paso, te avisa por mail si el
servicio se cae.

Respaldo opcional con GitHub Actions: en el repo, **Settings → Secrets and variables → Actions →
Variables**, creá `RENDER_URL` con la URL base (sin `/mcp/...` ni `/salud`).

### 5. (Opcional) Validar desde una terminal

```bash
python tools/validar_mcp.py --url "https://atc-padel-mcp.onrender.com/mcp/<clave>"
```

## Mantenimiento

- **Cada push a `main` se despliega solo** (`autoDeploy`).
- **Cambiar la clave** (si se filtró la URL): en Render, servicio → **Environment** → editá
  `ATC_MCP_TOKEN` (o generá una nueva) → guardá. Se redespliega, la URL nueva sale en los Logs, y en
  Claude hay que borrar el conector y agregarlo de nuevo con esa URL.
- **Apagarlo**: en Render, servicio → **Settings → Suspend** (o borrarlo). Borrá también el monitor de
  UptimeRobot y la variable `RENDER_URL` en GitHub.

## Limitaciones conocidas

- **Arranques en frío**: sin el monitor externo, el servicio se duerme a los 15 minutos y la primera
  consulta puede tardar ~1 minuto o fallar. Repetila.
- **ATC podría bloquear IPs de centros de datos.** Si pasa, las herramientas responden «No se pudo
  consultar ATC Sports…» y la opción es volver a la extensión local.
- **Seguridad**: con la URL, cualquiera puede usar tu servidor (solo para consultar turnos: no hay
  datos tuyos ni reservas). La forma más prolija sería una clave en un header, pero en los conectores
  de Claude eso está en beta y solo para algunas organizaciones
  ([documentación](https://claude.com/docs/connectors/custom/add-unlisted)).
