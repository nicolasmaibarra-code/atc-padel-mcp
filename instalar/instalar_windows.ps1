# Instalador de atc-padel-mcp para Claude Desktop en Windows.
#
# Uso (PowerShell):
#   powershell -ExecutionPolicy ByPass -c "irm https://raw.githubusercontent.com/nicolasmaibarra-code/atc-padel-mcp/main/instalar/instalar_windows.ps1 | iex"
#
# Que hace:
#   1. Instala uv (https://docs.astral.sh/uv/) si no esta.
#   2. Descarga y prueba el servidor.
#   3. Agrega "atc-padel" a claude_desktop_config.json (con copia de seguridad).
# No toca ninguna otra configuracion de Claude Desktop. Compatible con Windows PowerShell 5.1.

$ErrorActionPreference = "Stop"

$Repo = "git+https://github.com/nicolasmaibarra-code/atc-padel-mcp"
$Nombre = "atc-padel"
if ($env:CLAUDE_CONFIG) { $Config = $env:CLAUDE_CONFIG }
else { $Config = Join-Path $env:APPDATA "Claude\claude_desktop_config.json" }

Write-Host ""
Write-Host "== Padel en ATC: instalador para Claude Desktop =="
Write-Host ""

# 1. uv
$uvx = $null
$cmd = Get-Command uvx -ErrorAction SilentlyContinue
if ($cmd) { $uvx = $cmd.Source }
elseif ($env:USERPROFILE -and (Test-Path (Join-Path $env:USERPROFILE ".local\bin\uvx.exe"))) {
    $uvx = Join-Path $env:USERPROFILE ".local\bin\uvx.exe"
}
else {
    Write-Host "[1/3] Instalando uv..."
    Invoke-RestMethod https://astral.sh/uv/install.ps1 | Invoke-Expression
    $uvx = Join-Path $env:USERPROFILE ".local\bin\uvx.exe"
    if (-not (Test-Path $uvx)) { throw "No se encontro uvx despues de instalar uv. Abri una nueva ventana de PowerShell y volve a correr el instalador." }
}
Write-Host "[1/3] uv listo: $uvx"

# 2. Descargar y probar el servidor
Write-Host "[2/3] Descargando el servidor (la primera vez tarda un minuto)..."
$version = & $uvx --from $Repo python -c "import atc_padel; print(atc_padel.__version__)"
if ($LASTEXITCODE -ne 0) { throw "No se pudo instalar el servidor (codigo $LASTEXITCODE)." }
Write-Host "[2/3] atc-padel-mcp $version instalado."

# 3. Configurar Claude Desktop
Write-Host "[3/3] Configurando Claude Desktop..."
$dir = Split-Path -Parent $Config
if (-not (Test-Path $dir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }

$datos = New-Object PSObject
if ((Test-Path $Config) -and ((Get-Content -Raw -Encoding UTF8 $Config) -match "\S")) {
    try { $datos = Get-Content -Raw -Encoding UTF8 $Config | ConvertFrom-Json }
    catch { throw "$Config no es un JSON valido. Corregilo o borralo y volve a correr el instalador." }
    $copia = "$Config.bak-" + (Get-Date -Format "yyyyMMdd-HHmmss")
    Copy-Item $Config $copia
    Write-Host "      Copia de seguridad: $copia"
}
if (-not ($datos.PSObject.Properties.Name -contains "mcpServers")) {
    $datos | Add-Member -NotePropertyName mcpServers -NotePropertyValue (New-Object PSObject)
}
$servidor = [ordered]@{ command = $uvx; args = @("--from", $Repo, "atc-padel-mcp") }
$datos.mcpServers | Add-Member -NotePropertyName $Nombre -NotePropertyValue ([PSCustomObject]$servidor) -Force

$json = $datos | ConvertTo-Json -Depth 32
[System.IO.File]::WriteAllText($Config, $json + "`n", (New-Object System.Text.UTF8Encoding $false))
Write-Host "      Listo: $Config"

Write-Host ""
Write-Host "Instalacion terminada."
Write-Host "Cerra Claude Desktop por completo (clic derecho en el icono de la bandeja > Quit) y volve a abrirlo."
Write-Host "Despues proba: 'Que canchas de padel hay libres manana a las 19 en zona oeste?'"
Write-Host ""
