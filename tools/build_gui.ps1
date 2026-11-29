# Build HapSync.exe and HapList.exe — standalone, double-click Windows GUI for the HAP-Z1ES / HAP-S1.
#
# Produces dist\HapSync.exe with no Python or dependency install needed on the target machine.
# Run from the repo root or from tools\ :  powershell -ExecutionPolicy Bypass -File tools\build_gui.ps1
#
# --onefile   : single self-contained .exe
# --windowed  : GUI app, no console window pops up behind it
# --collect-submodules smb : bundle all of pysmb (it imports submodules dynamically, so
#                            PyInstaller's static analysis misses them without this)
# --add-data locales       : the translation catalogues (tools/locales/*.json) that i18n.py
#                            reads at start-up; without them every string falls back to its key

$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path

Write-Host "Installing build dependencies (pyinstaller, pysmb)..." -ForegroundColor Cyan
python -m pip install --quiet --upgrade pyinstaller pysmb
if ($LASTEXITCODE -ne 0) { throw "pip install failed" }

Write-Host "Building HapSync.exe..." -ForegroundColor Cyan
$icon = Join-Path $here "HapSync.ico"
$locales = Join-Path $here "locales"
python -m PyInstaller --noconfirm --onefile --windowed --name HapSync `
    --collect-submodules smb `
    --icon $icon `
    --add-data "$icon;." `
    --add-data "$locales;locales" `
    (Join-Path $here "hap_gui.py")
if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed" }

# HAP List: its own program (it does not need HAP Sync), built the same way.
# No pysmb: it only talks to the player's HTTP API.
Write-Host "Building HapList.exe..." -ForegroundColor Cyan
python -m PyInstaller --noconfirm --onefile --windowed --name HapList `
    --icon $icon `
    --add-data "$icon;." `
    --add-data "$locales;locales" `
    (Join-Path $here "hap_list_gui.py")
if ($LASTEXITCODE -ne 0) { throw "PyInstaller build of HapList failed" }

foreach ($name in "HapSync.exe", "HapList.exe") {
    $exe = Join-Path (Get-Location) "dist\$name"
    if (-not (Test-Path $exe)) { throw "Build reported success but dist\$name is missing" }
    Write-Host "Done -> $exe" -ForegroundColor Green
}
Write-Host "Keep them side by side: HAP Sync's Help menu opens HAP List."
