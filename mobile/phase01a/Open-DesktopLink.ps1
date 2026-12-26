param([string] $ToolRoot = 'D:\COUNTER-037\Toolchains\Android', [string] $Bind)

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms
try {
    $pilotRoot = 'D:\COUNTER-037\Data\Mobile-Pilot\counter-phase02-private-pilot'
    if (Test-Path -LiteralPath $pilotRoot) {
        throw 'Use Settings > Desktop Link in the installed private desktop application. The legacy witness is retained for recovery.'
    }
    $privateRoot = 'D:\COUNTER-037\Backups\Retained\Mobile-Development\counter-pilot-handset'
    $workspace = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..'))
    $python = Join-Path $ToolRoot 'desktop-env\Scripts\python.exe'
    if (!(Test-Path -LiteralPath $python)) { throw 'The private pilot companion has not been provisioned.' }

    $privateIpv4 = '^(10\.|172\.(1[6-9]|2[0-9]|3[01])\.|192\.168\.)'
    if (!$Bind) {
        $up = @(Get-NetAdapter -Physical | Where-Object Status -eq 'Up' | Select-Object -ExpandProperty ifIndex)
        $interfaces = @(Get-NetIPAddress -AddressFamily IPv4 | Where-Object {
            $_.InterfaceIndex -in $up -and $_.AddressState -eq 'Preferred' -and $_.IPAddress -match $privateIpv4
        } | Select-Object InterfaceAlias,IPAddress)
        if (!$interfaces) { throw 'Connect this laptop to the same private Wi-Fi or phone hotspot.' }
        if ($interfaces.Count -eq 1) {
            $Bind = $interfaces[0].IPAddress
        } else {
            $selected = $interfaces | Out-GridView -Title 'Select the connection shared with your phone' -OutputMode Single
            if (!$selected) { return }
            $Bind = $selected.IPAddress
        }
    }
    $ip = [Net.IPAddress]::Parse($Bind)
    if ($ip.IPAddressToString -ne $Bind -or $Bind -notmatch $privateIpv4) {
        throw 'Select a private IPv4 Wi-Fi or hotspot address.'
    }

    $newRoot = !(Test-Path -LiteralPath $privateRoot)
    New-Item -ItemType Directory -Force -Path $privateRoot | Out-Null
    if ($newRoot) {
        $permissions = Get-Acl -LiteralPath $privateRoot
        $permissions.SetAccessRuleProtection($true, $false)
        $user = [Security.Principal.WindowsIdentity]::GetCurrent().User
        $rule = [Security.AccessControl.FileSystemAccessRule]::new(
            $user, 'FullControl', 'ContainerInherit,ObjectInherit', 'None', 'Allow'
        )
        $permissions.SetAccessRule($rule)
        Set-Acl -LiteralPath $privateRoot -AclObject $permissions
    }

    $log = Join-Path $privateRoot 'link.log'
    $run = Join-Path $privateRoot 'running.json'
    if (Test-Path -LiteralPath $run) {
        $prior = Get-Content -Raw -LiteralPath $run | ConvertFrom-Json
        $service = Get-CimInstance Win32_Process -Filter ('ProcessId=' + [int]$prior.processId)
        if ($service -and $service.ExecutablePath -eq $python -and
            $service.CommandLine.Contains('mobile.phase01a.desktop') -and $service.CommandLine.Contains($privateRoot)) {
            if ($prior.bind -eq $Bind -and $prior.page -match '^http://127\.0\.0\.1:[0-9]+/$') {
                Start-Process $prior.page
                return
            }
            Stop-Process -Id $service.ProcessId
            Wait-Process -Id $service.ProcessId -Timeout 4 -ErrorAction SilentlyContinue
        }
    }

    $processArgs = @('-m','mobile.phase01a.desktop','--private-root',('"' + $privateRoot + '"'),'--bind',$Bind)
    $parameters = @{
        FilePath=$python; WorkingDirectory=$workspace; WindowStyle='Hidden'; PassThru=$true
        ArgumentList=$processArgs; RedirectStandardOutput=$log
        RedirectStandardError=(Join-Path $privateRoot 'link-error.log')
    }
    $worker = Start-Process @parameters
    $startBy = [DateTime]::UtcNow.AddSeconds(12)
    do {
        if ($worker.HasExited) { throw 'Desktop Link could not start on the selected connection.' }
        $line = Get-Content -LiteralPath $log -ErrorAction SilentlyContinue | Select-Object -Last 1
        if ($line -match '^Desktop pairing page (http://127\.0\.0\.1:[0-9]+/)$') {
            $page = $Matches[1]
            @{processId=$worker.Id;page=$page;bind=$Bind} | ConvertTo-Json | Set-Content -LiteralPath $run -Encoding ascii
            Start-Process $page
            return
        }
        Start-Sleep -Milliseconds 250
    } while ([DateTime]::UtcNow -lt $startBy)
    throw 'Desktop Link did not become ready.'
} catch {
    [void][Windows.Forms.MessageBox]::Show($_.Exception.Message, 'COUNTER Mobile Desktop Link')
    exit 1
}
