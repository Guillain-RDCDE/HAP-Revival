# Build HAPManager.exe — HAP Manager, the one double-click Windows program for the
# HAP-Z1ES / HAP-S1 (formerly HapSync.exe and HapList.exe).
#
# Produces dist\HAPManager.exe with no Python or dependency install needed on the target
# machine. Run from the repo root or from tools\ :
#     powershell -ExecutionPolicy Bypass -File tools\build_gui.ps1
#
# Everything about the bundle (one file, windowed, pysmb's submodules, the translations,
# the web remote's files, the icon) is in tools\HAPManager.spec, shared with the macOS
# build (tools/build_mac.sh).
#
# The finished exe is then started once with --selftest: it checks its own bundle and
# looks for a player (nothing is written to it). Exit code 2 means the bundle is
# incomplete and fails the build; 0 (a player answered) and 1 (none on this network,
# as on a CI runner) are both fine. The report is dist\hap-manager-selftest.txt.

param([switch]$SkipSelftest)

$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path

Write-Host "Installing build dependencies (pyinstaller, pysmb)..." -ForegroundColor Cyan
python -m pip install --quiet --upgrade pyinstaller pysmb
if ($LASTEXITCODE -ne 0) { throw "pip install failed" }

Write-Host "Building HAPManager.exe..." -ForegroundColor Cyan
python -m PyInstaller --noconfirm (Join-Path $here "HAPManager.spec")
if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed" }

$exe = Join-Path (Get-Location) "dist\HAPManager.exe"
if (-not (Test-Path $exe)) { throw "Build reported success but dist\HAPManager.exe is missing" }
Write-Host "Done -> $exe" -ForegroundColor Green

if (-not $SkipSelftest) {
    Write-Host "Self-test of the built exe..." -ForegroundColor Cyan
    $p = Start-Process -FilePath $exe -ArgumentList "--selftest" -Wait -PassThru
    $report = Join-Path (Split-Path $exe) "hap-manager-selftest.txt"
    if (Test-Path $report) { Get-Content $report }
    if ($p.ExitCode -eq 2) { throw "the built exe is incomplete (see the self-test above)" }
    Write-Host "Self-test exit code $($p.ExitCode) (0 = player found, 1 = none on this network)"
}
