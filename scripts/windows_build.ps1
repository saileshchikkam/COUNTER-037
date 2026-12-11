param(
    [Parameter(Mandatory)][string] $Python,
    [Parameter(Mandatory)][string] $Compiler,
    [Parameter(Mandatory)][string] $OutputDirectory
)

$ErrorActionPreference = 'Stop'
$env:PYTHONNOUSERSITE = '1'
$Project = Split-Path -Parent $PSScriptRoot
$OutputDirectory = [IO.Path]::GetFullPath($OutputDirectory)
if ($OutputDirectory.TrimEnd('\') -eq $Project -or $OutputDirectory.StartsWith($Project + '\', 'OrdinalIgnoreCase')) {
    throw 'Build the private release outside the public source workspace.'
}
if (Test-Path -LiteralPath $OutputDirectory) { throw 'Choose a new private release build folder.' }
New-Item -ItemType Directory -Path $OutputDirectory | Out-Null

Push-Location $Project
try {
    & npm.cmd run build
    if ($LASTEXITCODE) { throw 'Frontend build failed.' }
    $icon = Join-Path $OutputDirectory 'ganesha.ico'
    @'
import sys
from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer
app = QGuiApplication([])
image = QImage(256, 256, QImage.Format.Format_ARGB32)
image.fill(Qt.GlobalColor.transparent)
renderer = QSvgRenderer('web/ganesha.svg')
if not renderer.isValid():
    raise SystemExit(1)
with QPainter(image) as painter:
    renderer.render(painter)
if not image.save(sys.argv[1], 'ICO'):
    raise SystemExit(1)
'@ | & $Python -B - $icon
    if ($LASTEXITCODE) { throw 'Icon compilation failed.' }

    & $Python -m PyInstaller --noconfirm --clean --onedir --windowed --noupx --name COUNTER-037 `
        --paths $Project --distpath (Join-Path $OutputDirectory 'app') --workpath (Join-Path $OutputDirectory 'work') `
        --specpath $OutputDirectory --icon $icon --version-file (Join-Path $Project 'scripts/windows_version.txt') `
        --add-data "$Project/dist:dist" --add-data "$Project/counter/assets:counter/assets" --add-data "$icon;." `
        --add-data "$Project/web/ganesha.svg:web" `
        --add-data "$Project/docs/windows-third-party-notices.md:licenses" --add-data "$Project/web/fonts/GoogleSansFlex-OFL.txt:licenses" `
        --add-data "$Project/web/fonts/GoogleSansFlex-TRADEMARKS.txt:licenses" --exclude-module tkinter scripts/windows_entry.py
    if ($LASTEXITCODE) { throw 'PyInstaller build failed.' }

    $app = Join-Path $OutputDirectory 'app\COUNTER-037'
    $notices = Join-Path $app '_internal\licenses'
    $modules = & $Python -c 'import pathlib,PySide6; print(pathlib.Path(PySide6.__file__).parents[1])'
    foreach ($package in (Get-ChildItem -LiteralPath $modules -Directory -Filter '*.dist-info' | Where-Object Name -Match '^(pyside6|shiboken6|xlsxwriter)')) {
        $licenseFiles = Get-ChildItem -LiteralPath $package.FullName -File -Recurse | Where-Object Name -Match 'LICENSE|COPYING|NOTICE'
        foreach ($license in $licenseFiles) {
            Copy-Item -LiteralPath $license.FullName -Destination (Join-Path $notices ($package.Name + '-' + $license.Name))
        }
    }
    $pythonLicense = & $Python -c 'import pathlib,sys; print(pathlib.Path(sys.base_prefix) / "LICENSE.txt")'
    Copy-Item -LiteralPath $pythonLicense -Destination (Join-Path $notices 'CPython-LICENSE.txt')
    foreach ($name in @('react', 'react-dom', 'scheduler', '@material/web', 'lit', 'lit-html', 'lit-element', '@lit/reactive-element', 'tslib')) {
        $dependency = Join-Path (Join-Path $Project 'node_modules') $name
        foreach ($license in (Get-ChildItem -LiteralPath $dependency -File -ErrorAction SilentlyContinue | Where-Object Name -Match 'LICENSE|NOTICE|COPYING')) {
            Copy-Item -LiteralPath $license.FullName -Destination (Join-Path $notices (($name -replace '/', '-') + '-' + $license.Name))
        }
    }
    & $Compiler /Q ("/DAppFiles=$app") ("/DSetupIcon=$icon") ("/O$OutputDirectory") scripts/windows_setup.iss
    if ($LASTEXITCODE) { throw 'Installer compilation failed.' }
    $installer = Join-Path $OutputDirectory 'COUNTER-037-Setup-v0.9.0-rc1-x64.exe'
    $hash = (Get-FileHash -LiteralPath $installer -Algorithm SHA256).Hash.ToLowerInvariant()
    "$hash  $(Split-Path -Leaf $installer)" | Set-Content -LiteralPath (Join-Path $OutputDirectory 'SHA256SUMS.txt') -Encoding ascii
    Get-Item -LiteralPath $installer | Select-Object FullName, Length
    Get-Content -LiteralPath (Join-Path $OutputDirectory 'SHA256SUMS.txt')
} finally {
    Pop-Location
}
