param(
    [Parameter(Mandatory)][string] $Python,
    [Parameter(Mandatory)][string] $PilotDependencies,
    [Parameter(Mandatory)][string] $Artwork,
    [Parameter(Mandatory)][string] $QtNotices,
    [Parameter(Mandatory)][string] $Output,
    [string] $EditionManifest,
    [switch] $InstallerOnly,
    [switch] $ReuseFrontend,
    [string] $UpdateConfiguration
)
$ErrorActionPreference = 'Stop'
$project = Split-Path -Parent $PSScriptRoot
$Output = [IO.Path]::GetFullPath($Output)
if ($Output.StartsWith($project + '\', 'OrdinalIgnoreCase') -or (Test-Path -LiteralPath $Output)) {
    throw 'Choose a new private output folder outside the source checkout.'
}
if (!(Test-Path -LiteralPath $Artwork -PathType Leaf)) { throw 'The approved private artwork must be supplied.' }
$manifestSource = if ($EditionManifest) { $EditionManifest } else { Join-Path $project 'editions\private.template.json' }
if (!$EditionManifest -or !(Test-Path -LiteralPath $manifestSource -PathType Leaf)) { throw 'Supply the local approved private edition manifest.' }
$manifest = Get-Content -Raw -LiteralPath $manifestSource | ConvertFrom-Json
if ($manifest.editionId -ne "private" -or $manifest.productName -notmatch '^[A-Z0-9]+(?: [A-Z0-9]+)+$') { throw "Invalid private edition identity." }
New-Item -ItemType Directory -Path $Output | Out-Null
$edition = Join-Path $Output 'edition-name.txt'
[IO.File]::WriteAllText($edition, $manifest.productName)
$editionJson = Join-Path $Output 'edition.json'
Copy-Item -LiteralPath $manifestSource -Destination $editionJson
$icon = Join-Path $Output 'counter-mark.ico'
$env:PYTHONPATH = $PilotDependencies
$env:PYTHONNOUSERSITE = '1'
$env:QT_QPA_PLATFORM = 'offscreen'
Push-Location $project
try {
    if (!$ReuseFrontend) {
        & npm.cmd run build
        if ($LASTEXITCODE) { throw 'The private frontend build failed.' }
    }
    if (!(Test-Path -LiteralPath "$project/dist/index.html")) { throw 'Build the shared frontend first.' }
    $versionFile = Join-Path $Output 'edition-version.txt'
    $versionText = [IO.File]::ReadAllText("$project\scripts\windows_pilot_version.txt")
    [IO.File]::WriteAllText($versionFile, $versionText.Replace('COUNTER Mobile Private', $manifest.productName))
    @"
import sys
from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication,QImage,QPainter
from PySide6.QtSvg import QSvgRenderer
app=QGuiApplication([])
mark=QSvgRenderer(sys.argv[1])
assert mark.isValid()
image=QImage(256,256,QImage.Format.Format_ARGB32)
image.fill(Qt.GlobalColor.transparent)
with QPainter(image) as target:
    mark.render(target)
assert image.save(sys.argv[2], 'ICO')
"@ | & $Python - $Artwork $icon
    if ($LASTEXITCODE) { throw 'The approved launcher mark could not be prepared.' }
    $args = @('--noconfirm','--clean','--onedir','--windowed','--noupx','--name','COUNTER-Mobile-Private',
        '--paths',$project,'--paths',$PilotDependencies,'--distpath',"$Output\app",'--workpath',"$Output\work",
        '--specpath',$Output,'--icon',$icon,'--version-file',$versionFile,
        '--add-data',"$project/dist:dist",'--add-data',"$project/counter/assets:counter/assets",
        '--add-data',"$icon;.",'--add-data',"$edition;.",'--add-data',"$editionJson;.",'--add-data',"$Artwork;web",
        '--add-data',"$project/docs/windows-third-party-notices.md:licenses",
        '--add-data',"$project/web/fonts/GoogleSansFlex-OFL.txt:licenses",
        '--add-data',"$project/web/fonts/GoogleSansFlex-TRADEMARKS.txt:licenses",
        '--exclude-module','tkinter','--exclude-module','PySide6.QtQml','--exclude-module','PySide6.QtQuick',
        '--exclude-module','PySide6.QtQuickWidgets','--exclude-module','PySide6.QtWebEngineQuick','scripts/windows_pilot_pack.py')
    if ($UpdateConfiguration) {
        $configuration = Get-Item -LiteralPath $UpdateConfiguration
        if ($configuration.Name -ne 'private-update.json' -or $configuration.Length -gt 4096) {
            throw 'Supply the private update public verification configuration.'
        }
        $settings = Get-Content -LiteralPath $configuration.FullName -Raw | ConvertFrom-Json -AsHashtable
        if ($settings.Count -ne 2 -or !$settings.ContainsKey('origin') -or !$settings.ContainsKey('publicKey')) {
            throw 'Only the HTTPS origin and release verification public key may be packaged.'
        }
        $args += @('--add-data', "$($configuration.FullName);.")
    }
    & $Python -m PyInstaller @args
    if ($LASTEXITCODE) { throw 'The private portable build failed.' }
    $bundle = Join-Path $Output 'app\COUNTER-Mobile-Private'
    $licenses = Join-Path $bundle '_internal\licenses'
    $runtime = & $Python -c 'import pathlib,sys; print(pathlib.Path(sys.base_prefix).joinpath(sys.argv[1]))' 'LICENSE.txt'
    Copy-Item -LiteralPath $runtime -Destination (Join-Path $licenses 'CPython-LICENSE.txt')
    Get-ChildItem -LiteralPath $QtNotices -File -Filter '*.spdx.json' | Copy-Item -Destination $licenses
    Get-ChildItem -LiteralPath "$project/docs/licenses" -File | Copy-Item -Destination $licenses
    $modules = & $Python -c 'import pathlib,PySide6; print(pathlib.Path(PySide6.__file__).parents[1])'
    foreach ($location in @($modules, $PilotDependencies)) {
        foreach ($info in (Get-ChildItem -LiteralPath $location -Directory -Filter '*.dist-info')) {
            if ($info.Name -notmatch '^(pyside6|shiboken6|xlsxwriter|cryptography|cffi|pycparser|qrcode|zeroconf|ifaddr|colorama)') { continue }
            foreach ($file in (Get-ChildItem -LiteralPath $info.FullName -Recurse -File | Where-Object Name -Match 'LICENSE|COPYING|NOTICE')) {
                Copy-Item -LiteralPath $file.FullName -Destination (Join-Path $licenses ($info.Name + '-' + $file.Name))
            }
        }
    }
    foreach ($name in @('react','react-dom','scheduler','@material/web','lit','lit-html','lit-element','@lit/reactive-element','tslib')) {
        Get-ChildItem -LiteralPath "$project/node_modules/$name" -Filter 'LICENSE*' -File -ErrorAction SilentlyContinue |
            ForEach-Object { Copy-Item -LiteralPath $_.FullName -Destination (Join-Path $licenses (($name -replace '/', '-') + '-' + $_.Name)) }
    }
    $systemRuntime = '^(msvcp140(_1|_2)?|vcruntime140(_1|_2)?|ucrtbase|opengl32sw)\.dll$'
    Get-ChildItem -LiteralPath (Join-Path $bundle '_internal') -Recurse -File |
        Where-Object { $_.Name -match $systemRuntime } |
        ForEach-Object { Remove-Item -LiteralPath $_.FullName }
    [IO.File]::WriteAllText("$bundle\Open the private pilot.txt", @"
COUNTER Mobile Phase 04 - private synthetic pilot
Extract this entire folder, then open COUNTER-Mobile-Private.exe.
Go to Settings > Desktop Link to pair the private Android development app.
A separate local synthetic store is created. Keep it separate from installed billing data.
"@, [Text.UTF8Encoding]::new($false))
    if ($InstallerOnly) { Write-Output "Verified private bundle: $bundle"; return }
    $zip = Join-Path $Output 'COUNTER-Mobile-Phase02-Windows-Private.zip'
    @"
from pathlib import Path
import sys
import zipfile
root=Path(sys.argv[1])
with zipfile.ZipFile(sys.argv[2], "x", compression=zipfile.ZIP_DEFLATED, compresslevel=3) as output:
    for file in sorted(root.rglob("*")):
        if file.is_file():
            output.write(file, file.relative_to(root.parent))
with zipfile.ZipFile(sys.argv[2]) as output:
    assert output.testzip() is None
"@ | & $Python - $bundle $zip
    if ($LASTEXITCODE) { throw 'The portable archive did not pass verification.' }
    $hash = (Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash.ToLowerInvariant()
    "$hash  $(Split-Path -Leaf $zip)" | Set-Content -LiteralPath "$zip.sha256" -Encoding ascii
    "APK-independent Windows artifact size: $((Get-Item -LiteralPath $zip).Length)"
    Get-Content -LiteralPath "$zip.sha256"
} finally { Pop-Location }
