param(
    [string] $ToolRoot = 'D:\COUNTER-037\Toolchains\Android',
    [string] $EditionManifest = 'D:\COUNTER-037\Toolchains\Private\edition-private.json',
    [Parameter(Mandatory)] [string] $Jdk,
    [Parameter(Mandatory)] [string] $Destination
)

$ErrorActionPreference = 'Stop'
$ToolRoot = [IO.Path]::GetFullPath($ToolRoot)
$project = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..')).TrimEnd('\')
$artifact = [IO.Path]::GetFullPath($Destination)
if ($artifact.StartsWith($project + '\', 'OrdinalIgnoreCase') -or [IO.Path]::GetExtension($artifact) -ne '.apk') {
    throw 'Choose a private APK output path outside the repository.'
}
if (Test-Path -LiteralPath $artifact) {
    throw 'Choose a new artifact path. This build does not overwrite an existing APK.'
}

$manifestPath = if (Test-Path -LiteralPath $EditionManifest -PathType Leaf) { $EditionManifest } else { Join-Path $project 'editions\private.template.json' }
$manifest = Get-Content -Raw -LiteralPath $manifestPath | ConvertFrom-Json
$sdk = Join-Path $ToolRoot 'sdk'
$artwork = Join-Path $ToolRoot 'artwork'
$documentAssets = Join-Path $ToolRoot 'document-assets'
if (!(Test-Path -LiteralPath $documentAssets -PathType Container)) { throw 'The approved private invoice document assets must be provisioned.' }
$signingKey = Join-Path $ToolRoot 'signing\pilot.p12'
if (!(Test-Path -LiteralPath (Join-Path $artwork 'drawable-xxxhdpi\pilot_mark.png')) -or
    !(Test-Path -LiteralPath $signingKey) -or !(Test-Path -LiteralPath (Join-Path $Jdk 'bin\java.exe'))) {
    throw 'The approved private artwork, pilot signing key and verified JDK must be provisioned.'
}

$env:JAVA_HOME = $Jdk
$env:ANDROID_HOME = $sdk
$env:ANDROID_USER_HOME = Join-Path $ToolRoot 'android-user'
$env:GRADLE_USER_HOME = Join-Path $ToolRoot 'gradle-cache'
$env:npm_config_cache = Join-Path $ToolRoot 'npm-cache'
$env:TEMP = Join-Path $ToolRoot 'tmp'
$env:TMP = $env:TEMP
$env:COUNTER_PILOT_STORE_PASSWORD = (Get-Content -Raw -LiteralPath (Join-Path $ToolRoot 'signing\password.txt')).Trim()

Push-Location (Join-Path $PSScriptRoot 'app')
try {
    & npm.cmd run typecheck
    if ($LASTEXITCODE) { throw 'TypeScript validation failed.' }
    Push-Location 'android'
    try {
        & .\gradlew.bat :app:assemblePrivateEditionRelease --console=plain "-PprivateBrand=$($manifest.productName)" "-PpilotArtwork=$artwork" "-PpilotDocumentAssets=$documentAssets" "-PpilotSigningStore=$signingKey"
        if ($LASTEXITCODE) { throw 'Private Android build failed.' }
        $built = 'app\build\outputs\apk\privateEdition\release\app-privateEdition-release.apk'
        & (Join-Path $sdk 'build-tools\37.0.0\apksigner.bat') verify --verbose --print-certs $built
        if ($LASTEXITCODE) { throw 'APK signing verification failed.' }
        New-Item -ItemType Directory -Force -Path (Split-Path -Parent $artifact) | Out-Null
        $pending = $artifact + '.' + [Guid]::NewGuid().ToString('N') + '.partial'
        Copy-Item -LiteralPath $built -Destination $pending
        if ((Get-FileHash -LiteralPath $pending).Hash -ne (Get-FileHash -LiteralPath $built).Hash) {
            throw 'The private APK copy did not match the signed build.'
        }
        Move-Item -LiteralPath $pending -Destination $artifact
        Get-Item -LiteralPath $artifact | Select-Object FullName, Length
        Get-FileHash -LiteralPath $artifact -Algorithm SHA256
    } finally {
        Pop-Location
    }
} finally {
    Remove-Item Env:\COUNTER_PILOT_STORE_PASSWORD -ErrorAction SilentlyContinue
    Pop-Location
}
