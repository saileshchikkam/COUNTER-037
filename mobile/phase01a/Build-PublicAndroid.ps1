param(
    [Parameter(Mandatory)] [string] $Destination,
    [string] $SdkRoot,
    [string] $Jdk,
    [string] $SigningStore,
    [string] $SigningPasswordFile
)

$ErrorActionPreference = 'Stop'
$project = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..')).TrimEnd('\')
$artifact = [IO.Path]::GetFullPath($Destination)
if ($artifact.StartsWith($project + '\', 'OrdinalIgnoreCase') -or [IO.Path]::GetExtension($artifact) -ne '.apk') {
    throw 'Choose an APK output path outside the repository.'
}
if (Test-Path -LiteralPath $artifact) {
    throw 'Choose a new artifact path. This build does not overwrite an existing APK.'
}

$sdk = if ($SdkRoot) { $SdkRoot } elseif ($env:ANDROID_HOME) { $env:ANDROID_HOME } else { 'D:\COUNTER-037\Toolchains\Android\sdk' }
if ($Jdk) { $env:JAVA_HOME = $Jdk }
$env:ANDROID_HOME = $sdk

$gradleArgs = @(':app:assemblePublicEditionRelease', '--console=plain')
if ($SigningStore) {
    if (!(Test-Path -LiteralPath $SigningStore -PathType Leaf)) { throw 'Supply an existing public signing keystore.' }
    if ($SigningPasswordFile -and (Test-Path -LiteralPath $SigningPasswordFile -PathType Leaf)) {
        $env:COUNTER_PUBLIC_STORE_PASSWORD = (Get-Content -Raw -LiteralPath $SigningPasswordFile).Trim()
    }
    $gradleArgs += "-PpublicSigningStore=$SigningStore"
}

Push-Location (Join-Path $PSScriptRoot 'app')
try {
    & npm.cmd run typecheck
    if ($LASTEXITCODE) { throw 'TypeScript validation failed.' }
    Push-Location 'android'
    try {
        & .\gradlew.bat @gradleArgs
        if ($LASTEXITCODE) { throw 'Public Android build failed.' }
        $built = 'app\build\outputs\apk\publicEdition\release\app-publicEdition-release.apk'
        & (Join-Path $sdk 'build-tools\37.0.0\apksigner.bat') verify --verbose --print-certs $built
        if ($LASTEXITCODE) { throw 'APK signing verification failed.' }
        New-Item -ItemType Directory -Force -Path (Split-Path -Parent $artifact) | Out-Null
        $pending = $artifact + '.' + [Guid]::NewGuid().ToString('N') + '.partial'
        Copy-Item -LiteralPath $built -Destination $pending
        if ((Get-FileHash -LiteralPath $pending).Hash -ne (Get-FileHash -LiteralPath $built).Hash) {
            throw 'The public APK copy did not match the signed build.'
        }
        Move-Item -LiteralPath $pending -Destination $artifact
        Get-Item -LiteralPath $artifact | Select-Object FullName, Length
        Get-FileHash -LiteralPath $artifact -Algorithm SHA256
    } finally {
        Pop-Location
    }
} finally {
    Remove-Item Env:\COUNTER_PUBLIC_STORE_PASSWORD -ErrorAction SilentlyContinue
    Pop-Location
}
