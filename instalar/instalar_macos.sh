#!/usr/bin/env bash
# Instalador de atc-padel-mcp para Claude Desktop en macOS.
#
# Uso (Terminal):
#   curl -LsSf https://raw.githubusercontent.com/nicolasmaibarra-code/atc-padel-mcp/main/instalar/instalar_macos.sh | bash
#
# Qué hace:
#   1. Instala uv (https://docs.astral.sh/uv/) si no está.
#   2. Descarga y prueba el servidor.
#   3. Agrega "atc-padel" a claude_desktop_config.json (con copia de seguridad).
# No toca ninguna otra configuración de Claude Desktop.
set -euo pipefail

REPO="git+https://github.com/nicolasmaibarra-code/atc-padel-mcp"
NOMBRE="atc-padel"
CONFIG="${CLAUDE_CONFIG:-$HOME/Library/Application Support/Claude/claude_desktop_config.json}"

echo ""
echo "== Pádel en ATC: instalador para Claude Desktop =="
echo ""

# 1. uv
if command -v uvx >/dev/null 2>&1; then
  UVX="$(command -v uvx)"
elif [ -x "$HOME/.local/bin/uvx" ]; then
  UVX="$HOME/.local/bin/uvx"
else
  echo "[1/3] Instalando uv..."
  curl -LsSf https://astral.sh/uv/install.sh | sh
  UVX="$HOME/.local/bin/uvx"
fi
echo "[1/3] uv listo: $UVX"

# 2. Descargar y probar el servidor
echo "[2/3] Descargando el servidor (la primera vez tarda un minuto)..."
VERSION="$("$UVX" --from "$REPO" python -c 'import atc_padel; print(atc_padel.__version__)')"
echo "[2/3] atc-padel-mcp $VERSION instalado."

# 3. Configurar Claude Desktop (el JSON se edita con el Python que trae el servidor)
echo "[3/3] Configurando Claude Desktop..."
mkdir -p "$(dirname "$CONFIG")"
"$UVX" --from "$REPO" python - "$CONFIG" "$NOMBRE" "$UVX" "$REPO" <<'PY'
import json, shutil, sys, time
from pathlib import Path

config, nombre, uvx, repo = Path(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[4]
datos = {}
if config.exists() and config.read_text(encoding="utf-8").strip():
    try:
        datos = json.loads(config.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        sys.exit(f"ERROR: {config} no es un JSON válido ({e}). Corregilo o borralo y volvé a correr el instalador.")
    copia = config.with_name(config.name + f".bak-{time.strftime('%Y%m%d-%H%M%S')}")
    shutil.copy2(config, copia)
    print(f"      Copia de seguridad: {copia}")
datos.setdefault("mcpServers", {})[nombre] = {"command": uvx, "args": ["--from", repo, "atc-padel-mcp"]}
config.write_text(json.dumps(datos, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
print(f"      Listo: {config}")
PY

echo ""
echo "Instalación terminada."
echo "Cerrá Claude Desktop por completo (Cmd+Q) y volvé a abrirlo."
echo "Después probá: «¿Qué canchas de pádel hay libres mañana a las 19 en zona oeste?»"
echo ""
