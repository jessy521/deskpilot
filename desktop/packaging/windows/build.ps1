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

# The desktop panel (desktop\panel): Electron's Windows build with the panel as its app, in dist\Lapwing\panel.
# The Electron zip is downloaded once (pinned version, checked against the release's SHA-256 list) and kept here.
$electronVersion = (Get-Content "$desktop\panel\package.json" -Raw | ConvertFrom-Json).devDependencies.electron
$zipName = "electron-v$electronVersion-win32-x64.zip"
$cache = Join-Path $PSScriptRoot "electron-$electronVersion"
$zip = Join-Path $cache $zipName
if (-not (Test-Path $zip)) {
  New-Item -ItemType Directory -Force $cache | Out-Null
  $base = "https://github.com/electron/electron/releases/download/v$electronVersion"
  Write-Host "Downloading $zipName"
  $ProgressPreference = "SilentlyContinue"  # the progress bar makes Invoke-WebRequest ~10x slower
  Invoke-WebRequest "$base/SHASUMS256.txt" -OutFile "$cache\SHASUMS256.txt" -UseBasicParsing
  Invoke-WebRequest "$base/$zipName" -OutFile "$zip.part" -UseBasicParsing
  $want = (Select-String -Path "$cache\SHASUMS256.txt" -Pattern ([regex]::Escape("*$zipName")) |
           Select-Object -First 1).Line.Split(" ")[0]
  $got = (Get-FileHash "$zip.part" -Algorithm SHA256).Hash
  if (-not $want -or $got -ne $want.ToUpper()) { Remove-Item "$zip.part"; throw "Electron download checksum mismatch" }
  Move-Item "$zip.part" $zip
}
$panel = "dist\Lapwing\panel"
Expand-Archive $zip -DestinationPath $panel -Force
Rename-Item "$panel\electron.exe" "LapwingPanel.exe"
Remove-Item "$panel\resources\default_app.asar" -ErrorAction SilentlyContinue
Get-ChildItem "$panel\locales" -Exclude "en-US.pak" | Remove-Item  # English UI only (~40 MB of translations)
$app = New-Item -ItemType Directory -Force "$panel\resources\app"
foreach ($f in "package.json", "main.js", "preload.js", "index.html", "styles.css", "renderer.js") {
  Copy-Item "$desktop\panel\$f" $app
}
Copy-Item "$desktop\deskpilot_agent\assets\lapwing.png" $app

$iscc = @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
          "$env:ProgramFiles\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw "Inno Setup 6 not found: install it from https://jrsoftware.org/isinfo.php" }
& $iscc /Qp "/DAppVersion=$version" lapwing.iss
if ($LASTEXITCODE -ne 0) { throw "Inno Setup failed" }
Get-ChildItem output\*.exe | ForEach-Object { "{0}  {1:N1} MB" -f $_.FullName, ($_.Length / 1MB) }
