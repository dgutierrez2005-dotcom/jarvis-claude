# JARVIS + Claude — instalador para Windows 10/11
# Uso (PowerShell, dentro de la carpeta del repositorio):
#   powershell -ExecutionPolicy Bypass -File .\install.ps1
#
# Hace: Python 3.13 -> entorno .venv -> librerías -> modelos de voz y gestos ->
# Claude Code (CLI) -> acceso directo "JARVIS" en el Escritorio.
# No pide ni guarda contraseñas: la clave de Gemini se pega en JARVIS al abrirlo
# y la sesión de Claude se inicia con "claude auth login".

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root
function Step($t) { Write-Host "`n==> $t" -ForegroundColor Cyan }

# 1. Python 3.13
Step "Python 3.13"
$py = $null
try { & py -3.13 --version *> $null; if ($LASTEXITCODE -eq 0) { $py = "py -3.13" } } catch {}
if (-not $py) {
    Write-Host "Instalando Python 3.13 con winget..."
    winget install -e --id Python.Python.3.13 --accept-package-agreements --accept-source-agreements
    $py = "py -3.13"
}

# 2. Entorno virtual + librerías
Step "Entorno virtual y librerías (tarda unos minutos)"
if (-not (Test-Path ".venv\Scripts\python.exe")) { Invoke-Expression "$py -m venv .venv" }
& .venv\Scripts\python.exe -m pip install --upgrade pip -q
& .venv\Scripts\python.exe -m pip install -r requirements.txt -q

# 3. Modelos locales
Step "Modelos de voz ('detente') y de gestos"
$cfg = Join-Path $root "config"
New-Item -ItemType Directory -Force $cfg | Out-Null
$vosk = Join-Path $cfg "vosk-model-small-es-0.42"
if (-not (Test-Path $vosk)) {
    $zip = Join-Path $cfg "vosk-es.zip"
    Invoke-WebRequest "https://alphacephei.com/vosk/models/vosk-model-small-es-0.42.zip" -OutFile $zip -UseBasicParsing
    Expand-Archive $zip -DestinationPath $cfg -Force
    Remove-Item $zip
}
$hand = Join-Path $cfg "hand_landmarker.task"
if (-not (Test-Path $hand)) {
    Invoke-WebRequest "https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task" -OutFile $hand -UseBasicParsing
}

# 4. Claude Code (el "cerebro" de JARVIS)
Step "Claude Code"
if (-not (Get-Command claude -ErrorAction SilentlyContinue)) {
    if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
        Write-Host "Instalando Node.js LTS con winget..."
        winget install -e --id OpenJS.NodeJS.LTS --accept-package-agreements --accept-source-agreements
        $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")
    }
    npm install -g @anthropic-ai/claude-code
}

# 5. Acceso directo
Step "Acceso directo en el Escritorio"
$ws = New-Object -ComObject WScript.Shell
$lnk = $ws.CreateShortcut((Join-Path ([Environment]::GetFolderPath("Desktop")) "JARVIS.lnk"))
$lnk.TargetPath = Join-Path $root ".venv\Scripts\pythonw.exe"
$lnk.Arguments = "main.py"
$lnk.WorkingDirectory = $root
if (Test-Path (Join-Path $cfg "jarvis.ico")) { $lnk.IconLocation = Join-Path $cfg "jarvis.ico" }
$lnk.Save()

Write-Host "`nListo. Faltan dos pasos que solo puedes hacer tu:" -ForegroundColor Green
Write-Host "  1) En PowerShell:  claude auth login   (entra con tu cuenta de Claude)"
Write-Host "  2) Abre JARVIS desde el Escritorio y pega tu clave gratis de Gemini"
Write-Host "     (https://aistudio.google.com/apikey)."
Write-Host "Opcional: instala la app de escritorio de Claude para 'escribele a Claude'."
