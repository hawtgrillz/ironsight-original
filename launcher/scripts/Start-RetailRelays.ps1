# SPDX-License-Identifier: AGPL-3.0-only
# Starts the launcher's relay program and waits until the game can connect to it. Returns one object with the number of
# its process. Windows PowerShell 5.1 and PowerShell 7.
param(
    [ValidateSet('Public')][string]$EndpointProfile = 'Public',
    [string]$Region,
    [Parameter(Mandatory)][string]$LaunchCredentialFile,
    [switch]$RegionalRouting
)

Set-StrictMode -Version 3.0
$ErrorActionPreference = 'Stop'

$packageRoot = Split-Path -Parent $PSScriptRoot
Import-Module (Join-Path $PSScriptRoot 'IronsightCommon.psm1')
Import-Module (Join-Path $PSScriptRoot 'IronsightEndpointProfiles.psm1')

function Get-PortTable {
    # Who has these ports: "Tcp 443" -> the list of processes. Only what stands in the way on this PC's own address.
    param([int[]]$Tcp, [int[]]$Udp, [int]$ProcessId = 0)
    $table = @{}
    foreach ($kind in 'Tcp', 'Udp') {
        $ports = $Tcp
        if ($kind -eq 'Udp') { $ports = $Udp }
        foreach ($port in $ports) { $table["$kind $port"] = @() }
        foreach ($owner in @(Get-IronsightListenerOwner -Protocol $kind -Port $ports -ProcessId $ProcessId)) {
            if ($owner.LocalAddress -notin '127.0.0.1', '0.0.0.0') { continue }
            $table["$kind $($owner.LocalPort)"] = @($table["$kind $($owner.LocalPort)"] + $owner.OwningProcess | Select-Object -Unique)
        }
    }
    return $table
}

function Get-ProgramName {
    param([int]$Id)
    $process = Get-Process -Id $Id -ErrorAction SilentlyContinue
    if ($process) { return "$($process.ProcessName) (PID $Id)" }
    return "a program (PID $Id)"
}

Assert-OrdinaryFile $LaunchCredentialFile 'The sign-in'
Assert-LauncherRuntime -PackageRoot $packageRoot

$catalog = Join-Path (Join-Path $packageRoot 'client') 'ironsight-endpoints.json'
$arguments = @('-B', '-s', '-m', 'ironsight_retail.regional_relay_cli', '--catalog', $catalog, '--launch-credential-file', $LaunchCredentialFile, '--profile', $EndpointProfile)
if ($Region) { $arguments += '--information-region', $Region }

$answer = Invoke-LauncherPython -PackageRoot $packageRoot -Arguments ($arguments + '--manifest-only') -TimeoutSeconds 30
if ($answer.ExitCode -ne 0) { throw "The connection to the server could not be prepared. $(Get-LastLine $answer.Error)" }
$plan = $answer.Output | ConvertFrom-Json
$regions = @($plan.regions.PSObject.Properties | ForEach-Object { $_.Value })
$tcp = [int[]]@(@($plan.primary, $plan.channel) + @($regions | ForEach-Object { $_.tcp }) | ForEach-Object { $_.listen_port })
$udp = [int[]]@($regions | ForEach-Object { $_.udp.listen_port })

$table = Get-PortTable -Tcp $tcp -Udp $udp
foreach ($place in $table.Keys) {
    if ($table[$place].Count) { throw "Local game connection port $($place.Split(' ')[1]) is already in use by $(Get-ProgramName $table[$place][0]). Close that program and try again." }
}

$start = New-HiddenStart -FilePath (Get-LauncherPython -PackageRoot $packageRoot) -Arguments $arguments -WorkingDirectory $packageRoot -Environment @{ PYTHONPATH = (Join-Path $packageRoot 'src') }
$relay = [Diagnostics.Process]::Start($start)
$ready = $false
try {
    $until = [DateTime]::UtcNow.AddSeconds(20)
    while (-not $ready) {
        if ($relay.HasExited) { throw "The local relays did not become ready: they ended at once (exit code $($relay.ExitCode)). An antivirus program may have stopped them." }
        $table = Get-PortTable -Tcp $tcp -Udp $udp -ProcessId $relay.Id
        $waiting = @($table.Keys | Where-Object { $table[$_].Count -ne 1 -or $table[$_][0] -ne $relay.Id } | Sort-Object)
        if (-not $waiting.Count) { $ready = $true; break }
        if ([DateTime]::UtcNow -gt $until) {
            $who = foreach ($place in $waiting) {
                $others = @($table[$place] | Where-Object { $_ -ne $relay.Id } | ForEach-Object { Get-ProgramName $_ })
                if ($others.Count) { "$place ($($others -join ', '))" } else { $place }
            }
            throw "The local relays did not become ready in 20 seconds. Still missing: $($who -join '; ')."
        }
        Wait-Moment 200
    }
    [pscustomobject]@{
        Status = 'Ready'; AuthenticatedLaunch = $true; RoutingMode = 'NativeRegional'; RegionKey = $Region
        PrimaryTcpProcessId = $relay.Id; ChannelTcpProcessId = $relay.Id; GameplayUdpProcessId = $relay.Id
    }
} finally {
    if (-not $ready -and -not $relay.HasExited) { try { $relay.Kill() } catch { Write-Verbose 'It ended by itself.' } }
    $relay.Dispose()
}
