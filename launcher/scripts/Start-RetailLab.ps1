# SPDX-License-Identifier: AGPL-3.0-only
# Starts the game, after everything it needs has been looked at once more. Windows PowerShell 5.1 and PowerShell 7.
#
# THIS LAUNCHER RUNS THE GAME WITHOUT EASYANTICHEAT. Nothing here protects anyone from cheats. EasyAntiCheat and Epic
# Online Services of other games are left alone: while one of them runs, this script stops and says so.
param(
    [Parameter(Mandatory)][ValidatePattern('^[0-9A-Fa-f]{64}$')][string]$ExpectedEosProxySha256,
    [string]$GameRoot,
    [ValidateSet('Public')][string]$EndpointProfile = 'Public',
    [string]$Region,
    [switch]$RegionalRouting,
    [string]$AuthenticatedProfilePath,
    [int]$ExpectedPrimaryTcpRelayProcessId,
    [int]$ExpectedChannelTcpRelayProcessId,
    [int]$ExpectedGameplayUdpRelayProcessId,
    [switch]$AllowElevatedWhenUacDisabled,
    [switch]$UnprotectedOffline
)

Set-StrictMode -Version 3.0
$ErrorActionPreference = 'Stop'

$expectedPatchedExeHash = 'DC917F800DB182329792B7FAD3D9FECCE6820FD210E2E681F0AE4F6E2935E3B3'
$packageRoot = Split-Path -Parent $PSScriptRoot

function Assert-NoD3d9 {
    param([Parameter(Mandatory)][string]$GameRoot)
    if (Test-Path -LiteralPath (Join-Path $GameRoot 'd3d9.dll')) { throw 'There is a d3d9.dll in the game''s folder, and the game would load it. Install Ironsight again: it is put aside then.' }
}

function Get-OwnExeHash {
    # The game's own program, as the installer knows it.
    $text = [IO.File]::ReadAllText((Join-Path $PSScriptRoot 'Install-IronsightPlayer.ps1'))
    $found = [regex]::Match($text, '\$expectedExeHash = \(\s*''([0-9A-F]{64})''')
    if (-not $found.Success) { throw 'A part of this launcher is damaged (Install-IronsightPlayer.ps1). Install it again.' }
    return $found.Groups[1].Value
}

function Assert-GameFiles {
    param([string]$Game)
    $exe = Join-Path $Game 'ironsight.exe'
    if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) { throw "ironsight.exe is not in the game's folder: $Game" }
    if ((Get-Sha256 $exe) -notin $expectedPatchedExeHash, (Get-OwnExeHash)) { throw 'This ironsight.exe is not the one this launcher prepared. Install Ironsight again.' }
    $library = Join-Path $Game 'EOSSDK-Win64-Shipping.dll'
    if (-not (Test-Path -LiteralPath $library -PathType Leaf) -or (Get-Sha256 $library) -ne $ExpectedEosProxySha256) { throw 'The EOS library in the game''s folder is not this launcher''s. Install Ironsight again.' }
    Assert-NoD3d9 -GameRoot $Game
}

function Assert-Account {
    # What the sign-in said about the player: exactly the fields it should have, with possible values.
    param([string]$Path)
    Assert-OrdinaryFile $Path 'The account''s data'
    $wrong = 'The account''s data of this sign-in is damaged. Sign in again.'
    $data = $null
    try { $data = [IO.File]::ReadAllText($Path) | ConvertFrom-Json } catch { throw $wrong }
    $fields = { param($Object, [string[]]$Names) ((@($Object.PSObject.Properties | ForEach-Object { $_.Name }) | Sort-Object) -join ' ') -ceq (($Names | Sort-Object) -join ' ') }
    $number = { param($Value, $Low, $High) ($Value -is [int] -or $Value -is [long] -or $Value -is [decimal] -or $Value -is [bigint] -or $Value -is [uint64]) -and $Value -ge $Low -and $Value -le $High }
    if ($data -isnot [Management.Automation.PSCustomObject] -or -not (& $fields $data @('schema_version', 'account_id', 'player_id', 'profile_id', 'handle', 'wallet'))) { throw $wrong }
    if (-not (& $number $data.schema_version 1 1)) { throw $wrong }
    foreach ($name in 'account_id', 'player_id', 'profile_id') { if (-not (& $number $data.$name 1 4294967295)) { throw $wrong } }
    if ($data.handle -isnot [string] -or $data.handle -notmatch '^[\p{L}\p{Nd}._*-]{1,16}$') { throw $wrong }
    if ($data.wallet -isnot [Management.Automation.PSCustomObject] -or -not (& $fields $data.wallet @('level', 'xp', 'display_level', 'gp', 'chips', 'cash'))) { throw $wrong }
    foreach ($entry in $data.wallet.PSObject.Properties) { if (-not (& $number $entry.Value 0 ([decimal]18446744073709551615))) { throw $wrong } }
}

function Assert-Settings {
    # After the player's own options were written: is what the game needs still there?
    param([string]$Game)
    $config = Read-IniFile (Join-Path $Game 'config.ini')
    $main = Read-IniFile ([IO.Path]::Combine($Game, 'ini', 'ironsight.ini'))
    $local = Read-IniFile ([IO.Path]::Combine($Game, 'ini', 'ironsight_local.ini'))
    Set-IniValue $local 'Renderer' 'decal_quality' 'extra'
    Set-IniValue $local 'network' 'ip' '127.0.0.1'
    Set-IniValue $local 'network' 'port' '443'
    Save-IniFile $local
    $local = Read-IniFile $local.Path
    foreach ($want in @(@($config, 'login', 'id', 'local'), @($local, 'Renderer', 'decal_quality', 'extra'), @($local, 'network', 'ip', '127.0.0.1'), @($local, 'network', 'port', '443'))) {
        $file, $section, $key, $value = $want
        $found = @(Find-IniKeys $file $section $key)
        if ($found.Count -ne 1 -or (Get-IniValue $file.Lines[$found[0]]) -cne $value) { throw "The game's settings are not as this launcher needs them ([$section] $key). Install Ironsight again." }
    }
    $here = '^https?://(127\.\d{1,3}\.\d{1,3}\.\d{1,3}|\[::1\])(:\d{1,5})?(/\S*)?$'
    foreach ($section in 'crash', 'vivox', 'bannerlink') {
        $count = 0
        foreach ($file in $main, $local) {
            foreach ($n in @(Find-IniKeys $file $section 'url[^=\s]*')) {
                $count++
                $address = Get-IniValue $file.Lines[$n]
                $banner = $section -eq 'bannerlink' -and $address -match '^https://[^\s?]+$' -and $address.Length -le 200     # the game keeps our banners' links there
                if ($address -notmatch $here -and -not $banner) { throw "The game's settings name a server on the internet ([$section]). Install Ironsight again." }
            }
        }
        if (-not $count -and $section -ne 'bannerlink') { throw "The game's settings have no address in [$section]. Install Ironsight again." }
    }
}

function Assert-Relays {
    # Our relay program, and nobody else, has every port the game connects to.
    if ($ExpectedPrimaryTcpRelayProcessId -le 0 -or $ExpectedChannelTcpRelayProcessId -le 0 -or $ExpectedGameplayUdpRelayProcessId -le 0) { throw 'The local relays are not running.' }
    $all = Get-IronsightRelayPorts
    $regions = @(Get-IronsightEndpointRegions | ForEach-Object { $_.RegionKey })
    $udp = @($all.Regions | Where-Object { $regions -ccontains $_.Key } | ForEach-Object { $_.Udp })
    $wanted = @{ 'Tcp 443' = $ExpectedPrimaryTcpRelayProcessId; 'Tcp 30444' = $ExpectedChannelTcpRelayProcessId }
    foreach ($region in $all.Regions) {
        if ($regions -cnotcontains $region.Key) { continue }
        $wanted["Tcp $($region.Tcp)"] = $ExpectedPrimaryTcpRelayProcessId
        $wanted["Udp $($region.Udp)"] = $ExpectedGameplayUdpRelayProcessId
    }
    $owners = @(Get-IronsightListenerOwner -Protocol Tcp -Port $all.Tcp -ProcessId $ExpectedPrimaryTcpRelayProcessId) + @(Get-IronsightListenerOwner -Protocol Udp -Port $udp)
    foreach ($place in $wanted.Keys) {
        $here = @($owners | Where-Object { "$($_.Protocol) $($_.LocalPort)" -eq $place -and $_.LocalAddress -in '127.0.0.1', '0.0.0.0' })
        if (-not $here.Count -or @($here | Where-Object { $_.OwningProcess -ne $wanted[$place] -or $_.LocalAddress -ne '127.0.0.1' }).Count) {
            throw "The local relays did not become ready: port $($place.Split(' ')[1]) is not theirs."
        }
    }
}

function Test-FirewallRegistry {
    # The rules as Windows keeps them, for users who may not ask its cmdlets.
    param([string]$Game)
    $path = 'HKLM:\SYSTEM\CurrentControlSet\Services\SharedAccess\Parameters\FirewallPolicy\FirewallRules'
    $kept = Get-ItemProperty -LiteralPath $path
    foreach ($wanted in @(Get-FirewallPlan $Game)) {
        $entry = $kept.PSObject.Properties[$wanted.Name]
        if (-not $entry) { return $false }
        $values = @{}
        $remote = @()
        foreach ($part in ([string]$entry.Value -split '\|')) {
            $name, $value = $part -split '=', 2
            if ($null -eq $value) { continue }
            if ($name -match '^RA[46]$') { $remote += $value } else { $values[$name] = $value }
        }
        if ($values['Action'] -ne 'Block' -or $values['Active'] -ne 'TRUE' -or $values['Dir'] -ne 'Out') { return $false }
        foreach ($limit in 'Protocol', 'Profile', 'LPort', 'RPort', 'LA4', 'LA6', 'Svc') { if ($values.ContainsKey($limit)) { return $false } }
        if (-not (Test-SameRule $wanted ([string]$values['App']) $remote)) { return $false }
    }
    return $true
}

function Assert-Firewall {
    param([string]$Game)
    if (-not (Test-FirewallRunning)) {
        Write-Warning 'Windows'' firewall is switched off: it doesn''t keep the game from talking to the internet.'
        return
    }
    $right = $false
    try { $right = Test-FirewallRules -GameRoot $Game } catch { $right = Test-FirewallRegistry $Game }
    if (-not $right) { throw 'The rules for the game in Windows'' firewall are missing or changed. Install Ironsight again.' }
}

function Assert-NoOtherAntiCheat {
    foreach ($name in 'EasyAntiCheat', 'EasyAntiCheat_EOS', 'EpicOnlineServices') {
        $service = Get-Service -Name $name -ErrorAction SilentlyContinue
        if ($service -and [string]$service.Status -ne 'Stopped') { throw "Another game with EasyAntiCheat or Epic Online Services is running ($name). Close that game first, then start Ironsight." }
    }
}

function Start-SessionWatcher {
    # Tells the player what happened if the game crashes. The game starts without it too.
    param([int]$GameId, [string]$Game, [string]$RunFolder, $Product)
    if (-not $env:IRONSIGHT_REPORT_HOST) { return }
    try {
        $arguments = @('-B', '-m', 'ironsight_retail.session_watch', '--pid', [string]$GameId, '--host', $env:IRONSIGHT_REPORT_HOST, '--run-dir', $RunFolder,
            '--package-root', $packageRoot, '--game-root', $Game)
        if ($env:IRONSIGHT_LAUNCHER_VERSION) { $arguments += '--version', $env:IRONSIGHT_LAUNCHER_VERSION }
        if ($env:IRONSIGHT_REPORT_USER) { $arguments += '--user', $env:IRONSIGHT_REPORT_USER }
        if ($env:IRONSIGHT_REOPEN_LAUNCHER -eq '0') { $arguments += '--no-reopen' }
        if (-not $Product.session_report) { $arguments += '--no-report' }
        $start = New-HiddenStart -FilePath (Get-LauncherPython -PackageRoot $packageRoot -NoWindow) -Arguments $arguments -WorkingDirectory $packageRoot -Environment @{ PYTHONPATH = (Join-Path $packageRoot 'src') }
        [Diagnostics.Process]::Start($start).Dispose()
    } catch { Write-Warning "The game runs, but nobody will notice if it crashes: $($_.Exception.Message)" }
}

# ---------------------------------------------------------------- the steps

Import-Module (Join-Path $PSScriptRoot 'IronsightCommon.psm1')
Import-Module (Join-Path $PSScriptRoot 'IronsightEndpointProfiles.psm1')
. (Join-Path $PSScriptRoot 'Prepare-Base.ps1') -PackageRoot $packageRoot -GameRoot $GameRoot -FunctionsOnly

Write-Output 'Ironsight runs WITHOUT EasyAntiCheat here: nothing protects you from cheats.'
$product = Get-LauncherProduct -PackageRoot $packageRoot
$data = Get-LauncherDataRoot $product
if (-not $GameRoot) { $GameRoot = Join-Path $data 'RetailLab' }
$game = Assert-GameFolder $GameRoot
Assert-NoOtherAntiCheat
Assert-GameFiles $game
Assert-Account $AuthenticatedProfilePath

$options = Join-Path $PSScriptRoot 'Set-GameOptions.ps1'
if (-not (Test-Path -LiteralPath $options -PathType Leaf)) { throw 'A part of this launcher is missing (Set-GameOptions.ps1). Install it again.' }
& $options -GameRoot $game -PackageRoot $packageRoot -Region $Region
Assert-Settings $game

if (@(Get-RunningGame).Count) { throw 'Close the existing game first: Ironsight or a part of it is still running.' }
Assert-Relays
Assert-Firewall $game
if (Test-IsAdministrator) {
    if (-not $AllowElevatedWhenUacDisabled) { throw 'Start the launcher without an administrator''s rights.' }
    Write-Warning 'The launcher and the game run with an administrator''s rights.'
}

$run = [IO.Path]::Combine($data, 'RunEvidence', [DateTime]::UtcNow.ToString('yyyyMMddTHHmmssfffZ'))
[void](New-Item -ItemType Directory -Path $run -Force)
$start = New-Object Diagnostics.ProcessStartInfo
$start.FileName = Join-Path $game 'ironsight.exe'
$start.WorkingDirectory = $game
$start.UseShellExecute = $false
$start.EnvironmentVariables['IRONSIGHT_EOS_LOG'] = Join-Path $run 'eos-proxy.log'            # for this start of the game only
$process = [Diagnostics.Process]::Start($start)
Start-SessionWatcher -GameId $process.Id -Game $game -RunFolder $run -Product $product
$process.Dispose()
