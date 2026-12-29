param(
    [Parameter(Mandatory)][string] $Python,
    [Parameter(Mandatory)][string] $Compiler,
    [Parameter(Mandatory)][string] $OutputDirectory,
    [Parameter(Mandatory)][string] $QtNoticesDirectory,
    [string] $PilotDependencies,
    [string] $InstallDir,
    [string] $PersonalizedName,
    [string] $PersonalizedMark,
    [switch] $ReuseFrontend
)

$ErrorActionPreference = 'Stop'
$env:PYTHONNOUSERSITE = '1'
$Project = Split-Path -Parent $PSScriptRoot
$OutputDirectory = [IO.Path]::GetFullPath($OutputDirectory)
if ($OutputDirectory.TrimEnd('\') -eq $Project -or $OutputDirectory.StartsWith($Project + '\', 'OrdinalIgnoreCase')) {
    throw 'Build the release output outside the source workspace.'
}
if (Test-Path -LiteralPath $OutputDirectory) { throw 'Choose a new release build folder.' }
New-Item -ItemType Directory -Path $OutputDirectory | Out-Null

Push-Location $Project
try {
    if (!$ReuseFrontend) {
        & npm.cmd run build
        if ($LASTEXITCODE) { throw 'Frontend build failed.' }
    }
    $manifest = Get-Content -Raw -LiteralPath (Join-Path $Project 'editions\public.json') | ConvertFrom-Json
    $brand = $manifest.productName
    $versionTag = $manifest.version
    $mark = Join-Path $Project 'web\counter-mark.svg'
    $version = Join-Path $Project 'scripts\windows_version.txt'
    $editionJson = Join-Path $OutputDirectory 'edition.json'
    Copy-Item -LiteralPath (Join-Path $Project 'editions\public.json') -Destination $editionJson
    $releaseTrust = Join-Path $Project 'mobile\phase01a\app\android\app\src\public\assets\public-update.json'
    if (!(Test-Path -LiteralPath $releaseTrust -PathType Leaf)) { throw 'The public release verification configuration is missing.' }
    $verificationOnly = Get-Content -LiteralPath $releaseTrust -Raw | ConvertFrom-Json
    if (@($verificationOnly.PSObject.Properties).Count -ne 2 -or $verificationOnly.origin -ne 'https://github.com' -or !$verificationOnly.publicKey) {
        throw 'Only the official GitHub origin and public verification key may be packaged.'
    }
    $publicUpdate = Join-Path $OutputDirectory 'counter-mobile-public.json'
    Copy-Item -LiteralPath $releaseTrust -Destination $publicUpdate
    $brandAssets = @('--add-data', "$($mark):web", '--add-data', "$($editionJson):.",
        '--add-data', "$($publicUpdate):.", '--add-data', "$Project/LICENSE:licenses")
    $defines = @('/DEditionVersion=' + $versionTag)
    if ($InstallDir) {
        $defines += ("/DDefaultInstallDir=$InstallDir")
    }
    if ($PersonalizedName -or $PersonalizedMark) {
        if ($PersonalizedName -notmatch '^[A-Z0-9]+(?: [A-Z0-9]+)+$' -or !$PersonalizedMark) {
            throw 'Supply a personalized edition name and its approved artwork.'
        }
        $brand = $PersonalizedName
        $edition = Join-Path $OutputDirectory 'edition-name.txt'
        [IO.File]::WriteAllText($edition, $brand)
        $mark = Join-Path $OutputDirectory 'ganesha.svg'
        Copy-Item -LiteralPath $PersonalizedMark -Destination $mark
        $brandAssets += @('--add-data', "$($mark):web", '--add-data', "$($edition):.")
        $customVersion = Join-Path $OutputDirectory 'edition-version.txt'
        $versionText = [IO.File]::ReadAllText($version).Replace('COUNTER-037', $brand)
        [IO.File]::WriteAllText($customVersion, $versionText.Replace("$brand.exe", 'COUNTER-037.exe'))
        $version = $customVersion
        $defines += @('/DPersonalized=1', "/DEditionName=$brand",
            '/DEditionAppId=7DFE489E-03BF-4759-9218-6A208BAC0370', '/DEditionMutex=COUNTER-037-Private',
            '/DEditionAumid=COUNTER-037.Personalized', ('/DEditionSlug=' + ($brand -replace ' ', '-')))
    }
    $icon = Join-Path $OutputDirectory 'counter-mark.ico'
    @'
from pathlib import Path
import struct, sys
from PySide6.QtCore import QBuffer, QIODevice, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer
app = QGuiApplication([])
renderer = QSvgRenderer(sys.argv[2])
if not renderer.isValid():
    raise SystemExit(1)
sizes = (16, 20, 24, 32, 40, 48, 64, 128, 256)
offset = 6 + 16 * len(sizes)
entries, images = [], []
for size in sizes:
    image = QImage(size, size, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    with QPainter(image) as painter:
        if Path(sys.argv[2]).name == 'ganesha.svg':
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor('#ffffff'))
            painter.drawRoundedRect(QRectF(size * .04, size * .04, size * .92, size * .92), size * .2, size * .2)
            renderer.render(painter, QRectF(size * .16, size * .16, size * .68, size * .68))
        else:
            renderer.render(painter)
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if size == 256 and not image.save(str(Path(sys.argv[1]).with_suffix('.png')), 'PNG'):
        raise SystemExit(1)
    if not image.save(buffer, 'PNG'):
        raise SystemExit(1)
    data = bytes(buffer.data())
    entries.append(struct.pack('<BBBBHHII', size % 256, size % 256, 0, 0, 1, 32, len(data), offset))
    images.append(data)
    offset += len(data)
with open(sys.argv[1], 'wb') as output:
    output.write(struct.pack('<HHH', 0, 1, len(sizes)) + b''.join(entries + images))
'@ | & $Python -B - $icon $mark
    if ($LASTEXITCODE) { throw 'Icon compilation failed.' }

    $pyPaths = @('--paths', $Project)
    if ($PilotDependencies) { $pyPaths += @('--paths', $PilotDependencies) }
    $excludeModules = @('--exclude-module', 'tkinter', '--exclude-module', 'PySide6.QtQml', '--exclude-module', 'PySide6.QtQuick', '--exclude-module', 'PySide6.QtQuickWidgets', '--exclude-module', 'PySide6.QtWebEngineQuick')
    if (!$PersonalizedName) {
        $excludeModules += @('--exclude-module', 'counter.document', '--exclude-module', 'counter.invoice_layout')
    }
    & $Python -m PyInstaller --noconfirm --clean --onedir --windowed --noupx --name COUNTER-037 `
        @pyPaths --distpath (Join-Path $OutputDirectory 'app') --workpath (Join-Path $OutputDirectory 'work') `
        --specpath $OutputDirectory --icon $icon --version-file $version `
        --add-data "$Project/dist:dist" --add-data "$Project/counter/assets:counter/assets" --add-data "$icon;." `
        @brandAssets `
        --add-data "$Project/docs/windows-third-party-notices.md:licenses" --add-data "$Project/web/fonts/GoogleSansFlex-OFL.txt:licenses" `
        --add-data "$Project/web/fonts/GoogleSansFlex-TRADEMARKS.txt:licenses" @excludeModules scripts/windows_entry.py
    if ($LASTEXITCODE) { throw 'PyInstaller build failed.' }

    $app = Join-Path $OutputDirectory 'app\COUNTER-037'
    $notices = Join-Path $app '_internal\licenses'
    $unusedKeyboard = @(
        (Join-Path $app '_internal\PySide6\Qt6VirtualKeyboard.dll'),
        (Join-Path $app '_internal\PySide6\plugins\platforminputcontexts\qtvirtualkeyboardplugin.dll')
    )
    foreach ($file in $unusedKeyboard) {
        if (Test-Path -LiteralPath $file) { Remove-Item -LiteralPath $file }
    }
    # Use the Microsoft-supplied system runtime instead of redistributing app-local DLLs.
    $systemRuntime = '^(msvcp140(_1|_2)?|vcruntime140(_1)?|ucrtbase|opengl32sw)\.dll$'
    Get-ChildItem -LiteralPath (Join-Path $app '_internal') -File -Recurse |
        Where-Object Name -Match $systemRuntime | Remove-Item
    Get-ChildItem -LiteralPath (Join-Path $Project "docs\licenses") -File | Copy-Item -Destination $notices
    foreach ($name in 'qtwebengine-6.140.0.spdx.json', 'qtwebengine-chromium-webengine-6.140.0.spdx.json',
                      'qtpdf-6.140.0.spdx.json', 'qtwebengine-chromium-pdf-6.140.0.spdx.json') {
        Copy-Item -LiteralPath (Join-Path $QtNoticesDirectory $name) -Destination $notices
    }
    $modules = & $Python -c 'import pathlib,PySide6; print(pathlib.Path(PySide6.__file__).parents[1])'
    $depDirs = @($modules)
    if ($PilotDependencies) { $depDirs += $PilotDependencies }
    foreach ($location in $depDirs) {
        foreach ($package in (Get-ChildItem -LiteralPath $location -Directory -Filter '*.dist-info' | Where-Object Name -Match '^(pyside6|shiboken6|xlsxwriter|cryptography|cffi|pycparser|qrcode|zeroconf|ifaddr|colorama)')) {
            $licenseFiles = Get-ChildItem -LiteralPath $package.FullName -File -Recurse | Where-Object Name -Match 'LICENSE|COPYING|NOTICE'
            foreach ($license in $licenseFiles) {
                Copy-Item -LiteralPath $license.FullName -Destination (Join-Path $notices ($package.Name + '-' + $license.Name))
            }
        }
    }
    $pythonLicense = & $Python -c 'import pathlib,sys; print(pathlib.Path(sys.base_prefix).joinpath(sys.argv[1]))' 'LICENSE.txt'
    Copy-Item -LiteralPath $pythonLicense -Destination (Join-Path $notices 'CPython-LICENSE.txt')
    foreach ($name in @('react', 'react-dom', 'scheduler', '@material/web', 'lit', 'lit-html', 'lit-element', '@lit/reactive-element', 'tslib')) {
        $dependency = Join-Path (Join-Path $Project 'node_modules') $name
        foreach ($license in (Get-ChildItem -LiteralPath $dependency -File -ErrorAction SilentlyContinue | Where-Object Name -Match 'LICENSE|NOTICE|COPYING')) {
            Copy-Item -LiteralPath $license.FullName -Destination (Join-Path $notices (($name -replace '/', '-') + '-' + $license.Name))
        }
    }
    & $Compiler /Q ("/DAppFiles=$app") ("/DSetupIcon=$icon") ("/O$OutputDirectory") @defines scripts/windows_setup.iss
    if ($LASTEXITCODE) { throw 'Installer compilation failed.' }
    $installer = Join-Path $OutputDirectory (($brand -replace ' ', '-') + "-Setup-$versionTag-x64.exe")
    $hash = (Get-FileHash -LiteralPath $installer -Algorithm SHA256).Hash.ToLowerInvariant()
    "$hash  $(Split-Path -Leaf $installer)" | Set-Content -LiteralPath (Join-Path $OutputDirectory 'SHA256SUMS.txt') -Encoding ascii
    Get-Item -LiteralPath $installer | Select-Object FullName, Length
    Get-Content -LiteralPath (Join-Path $OutputDirectory 'SHA256SUMS.txt')
} finally {
    Pop-Location
}
