$ErrorActionPreference = 'Stop'
$workspace = Split-Path -Parent $PSScriptRoot
$previewUrl = 'http://localhost:3037/'
$dataDir = Join-Path $env:LOCALAPPDATA 'COUNTER-037/browser-dev'
if (!(Test-Path -LiteralPath (Join-Path $dataDir 'counter.sqlite3')) -and
    (Test-Path -LiteralPath (Join-Path $workspace 'private/phase-01b/browser-dev/counter.sqlite3'))) {
    $dataDir = Join-Path $workspace 'private/phase-01b/browser-dev'
}
$arguments = "-u -m counter.web --port 3037 --data-dir `"$dataDir`" --workspace `"$workspace`""
$stdout = Join-Path $workspace 'private/billing-studio-dev.log'
$stderr = Join-Path $workspace 'private/billing-studio-dev-error.log'

function Test-Preview {
    $page = curl.exe --fail --silent --max-time 2 $previewUrl
    return ($LASTEXITCODE -eq 0 -and ($page -join "`n") -match '<title>COUNTER-037 \| (GST )?Billing Studio</title>')
}

Push-Location -LiteralPath $workspace
try {
    $lock = Join-Path $dataDir 'studio.lock'
    if (Test-Path -LiteralPath $lock) {
        $lockOwner = Get-Content -LiteralPath $lock -TotalCount 1
        if ($lockOwner -match '^\d+$') {
            $running = Get-CimInstance Win32_Process -Filter "ProcessId=$lockOwner"
            if ($running.CommandLine -like "*$arguments*" -and (Test-Preview)) {
                Write-Output "Billing Studio is already running at $previewUrl"
                return
            }
        }
    }
    $listeners = Get-NetTCPConnection -LocalPort 3037 -State Listen -ErrorAction SilentlyContinue
    if (($listeners | Where-Object { $_.OwningProcess -gt 0 }) -or (Test-Preview)) {
        throw 'Port 3037 is already in use. Close the existing listener before starting Billing Studio.'
    }

    npm.cmd run build
    if ($LASTEXITCODE -ne 0) { throw 'Billing Studio build failed.' }

    New-Item -ItemType Directory -Path (Join-Path $workspace 'private') -Force | Out-Null
    $python = Join-Path $env:LOCALAPPDATA 'COUNTER-037/runtime-v07a/Scripts/python.exe'
    if (!(Test-Path -LiteralPath $python -PathType Leaf)) {
        $python = (Get-Command python.exe -CommandType Application).Source
    }
    $launchOptions = @{
        FilePath = $python
        ArgumentList = $arguments
        WorkingDirectory = $workspace
        WindowStyle = 'Hidden'
        RedirectStandardOutput = $stdout
        RedirectStandardError = $stderr
        PassThru = $true
    }
    $server = Start-Process @launchOptions

    $deadline = (Get-Date).AddSeconds(20)
    do {
        if ($server.HasExited) { throw "Billing Studio exited. See $stderr" }
        if (Test-Preview) {
            Write-Output "Billing Studio is running at $previewUrl (PID $($server.Id))"
            return
        }
        Start-Sleep -Milliseconds 250
    } while ((Get-Date) -lt $deadline)

    throw "Billing Studio did not become ready. See $stdout and $stderr"
} finally {
    Pop-Location
}
