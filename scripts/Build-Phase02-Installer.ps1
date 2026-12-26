param(
    [Parameter(Mandatory)][string] $Compiler,
    [Parameter(Mandatory)][string] $BundleRoot,
    [Parameter(Mandatory)][string] $OutputDirectory,
    [string] $EditionManifest
)

$ErrorActionPreference = 'Stop'
$project = Split-Path -Parent $PSScriptRoot
$folder = [IO.Path]::GetFullPath($OutputDirectory).TrimEnd('\')
$payload = Join-Path $BundleRoot 'app\COUNTER-Mobile-Private'
$manifestFile = if ($EditionManifest) { $EditionManifest } else { Join-Path $payload '_internal\edition.json' }
if (!(Test-Path -LiteralPath $manifestFile -PathType Leaf)) { throw 'Supply the verified edition manifest.' }
$manifest = Get-Content -Raw -LiteralPath $manifestFile | ConvertFrom-Json
$ver = $manifest.version
$baseName = "COUNTER-Mobile-Private-$ver-Setup-x64"
$artifact = Join-Path $folder "$baseName.exe"
if ($folder -eq $project -or $folder.StartsWith($project + '\', 'OrdinalIgnoreCase') -or (Test-Path -LiteralPath $artifact)) {
    throw 'Choose a private output directory and retain the previous installer.'
}
$icon = Join-Path $BundleRoot 'counter-mark.ico'
$edition = Join-Path $payload '_internal\edition-name.txt'
$app = Join-Path $payload 'COUNTER-Mobile-Private.exe'
if (!(Test-Path -LiteralPath $app) -or !(Test-Path -LiteralPath $edition) -or !(Test-Path -LiteralPath $icon) -or
    ((Get-Content -Raw -LiteralPath $edition).Trim() -ne $manifest.productName)) {
    throw 'Supply the verified private portable build matching the manifest.'
}
$bad = Get-ChildItem -LiteralPath $payload -Recurse -File |
    Where-Object { $_.Extension -in '.db','.sqlite','.sqlite3','.pem','.dpapi','.p12','.apk','.xlsx' }
if ($bad) { throw 'Unexpected private data or signing files were found in the payload.' }
New-Item -ItemType Directory -Path $folder -Force | Out-Null
& $Compiler /Q "/DPilotFiles=$payload" "/DPilotIcon=$icon" "/DEditionName=$($manifest.productName)" "/DEditionVersion=$ver" "/DEditionMutex=$($manifest.windows.mutex)" "/DDefaultInstallDir=$($manifest.windows.installDirName)" "/DOutputBase=$baseName" "/O$folder" (Join-Path $PSScriptRoot 'windows_phase02_setup.iss')
if ($LASTEXITCODE -or !(Test-Path -LiteralPath $artifact)) { throw 'The private pilot installer did not compile.' }
$digest = (Get-FileHash -LiteralPath $artifact -Algorithm SHA256).Hash.ToLowerInvariant()
"$digest  $(Split-Path -Leaf $artifact)" | Set-Content -LiteralPath "$artifact.sha256" -Encoding ascii
Get-Item -LiteralPath $artifact | Select-Object FullName,Length
Get-Content -LiteralPath "$artifact.sha256"
