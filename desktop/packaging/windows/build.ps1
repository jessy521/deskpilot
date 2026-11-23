# Build the Windows app and installer. Run in PowerShell from this folder, after
#   cd desktop; py -3.12 -m venv .venv; .venv\Scripts\pip install -e . pyinstaller
# Needs Inno Setup 6 (https://jrsoftware.org/isinfo.php). Output: output\LapwingSetup-<version>.exe
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$desktop = (Resolve-Path "..\..").Path
$py = Join-Path $desktop ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { throw "No venv at $desktop\.venv: create it first (see the top of this file)" }

$version = & $py -c "import tomllib; print(tomllib.load(open(r'$desktop\pyproject.toml','rb'))['project']['version'])"
Write-Host "Lapwing $version"

# the app icon, all the sizes Windows uses
& $py -c "from PIL import Image; Image.open(r'$desktop\deskpilot_agent\assets\lapwing.png').convert('RGBA').save('lapwing.ico', sizes=[(s, s) for s in (16, 20, 24, 32, 40, 48, 64, 128, 256)])"

& $py -m PyInstaller --noconfirm --clean --log-level WARN --distpath dist --workpath build lapwing.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }

$iscc = @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
          "$env:ProgramFiles\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw "Inno Setup 6 not found: install it from https://jrsoftware.org/isinfo.php" }
& $iscc /Qp "/DAppVersion=$version" lapwing.iss
if ($LASTEXITCODE -ne 0) { throw "Inno Setup failed" }
Get-ChildItem output\*.exe | ForEach-Object { "{0}  {1:N1} MB" -f $_.FullName, ($_.Length / 1MB) }
