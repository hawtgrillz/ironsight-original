# SPDX-License-Identifier: AGPL-3.0-only
# From the button in the launcher's window to the running game: sign in, start the relays, start the game. Called in the
# window's own process; a problem is a thrown error with a sentence for the player. Windows PowerShell 5.1 and PowerShell 7.
param(
    [Parameter(Mandatory)][ValidateSet('Login', 'Register', 'Launch', 'Discord')][string]$Action,
    [Parameter(Mandatory)][string]$GameRoot,
    [string]$Region,
    [string]$Username,
    [Security.SecureString]$Password,
    [string]$Handle,
    [Security.SecureString]$DiscordToken,
    [switch]$SignInOnly,
    [string]$ExpectedEosProxySha256 = 'EF6F5E946FAA0CC633EAE963D15924908B9300F16D320A2A761CED32084B25E1',
    [switch]$AllowElevatedWhenUacDisabled,
    [switch]$UnprotectedOffline
)

Set-StrictMode -Version 3.0
$ErrorActionPreference = 'Stop'

$packageRoot = Split-Path -Parent $PSScriptRoot
Import-Module (Join-Path $PSScriptRoot 'IronsightCommon.psm1')
Import-Module (Join-Path $PSScriptRoot 'IronsightEndpointProfiles.psm1')

# ---------------------------------------------------------------- relays left from an earlier start

function Test-OurRelay {
    # Is this process a relay of a launcher like this one, started by this Windows user?
    param([int]$Id)
    $process = Get-Process -Id $Id -ErrorAction SilentlyContinue
    if (-not $process -or $process.ProcessName -notin 'python', 'pythonw') { return $false }
    $entry = $null
    try { $entry = Get-CimInstance -ClassName Win32_Process -Filter "ProcessId = $Id" -ErrorAction Stop } catch { $entry = $null }
    if ($entry -and $entry.CommandLine) {
        if ($entry.CommandLine -notmatch '-m\s+ironsight_retail\.(regional_relay_cli|tcp_forwarder|udp_forwarder)(\s|$)') { return $false }
        $owner = Invoke-CimMethod -InputObject $entry -MethodName GetOwnerSid -ErrorAction SilentlyContinue
        return [bool]($owner -and $owner.Sid -eq [Security.Principal.WindowsIdentity]::GetCurrent().User.Value)
    }
    # Windows doesn't show the command line: then only the very same Python, in a folder of an installed launcher.
    $path = $null
    try { $path = $process.Path } catch { $path = $null }
    if (-not $path -or $path -notmatch '\\PlayerClient\\releases\\[0-9a-f]{20}\\runtime\\pythonw?\.exe$') { return $false }
    $own = [IO.Path]::Combine($packageRoot, 'runtime', [IO.Path]::GetFileName($path))
    return ((Test-Path -LiteralPath $own) -and (Get-Sha256 $path) -eq (Get-Sha256 $own))
}

function Get-PortOwners {
    # [{Port, Id}] of everything on the ports the game connects to
    $ports = Get-IronsightRelayPorts
    foreach ($kind in 'Tcp', 'Udp') {
        foreach ($owner in @(Get-IronsightListenerOwner -Protocol $kind -Port $ports.$kind)) {
            if ($owner.LocalAddress -in '127.0.0.1', '0.0.0.0') { [pscustomobject]@{ Port = $owner.LocalPort; Id = $owner.OwningProcess } }
        }
    }
}

function Stop-OldRelays {
    $owners = @(Get-PortOwners)
    foreach ($owner in $owners) {                    # all are looked at before the first one is closed
        if (Test-OurRelay $owner.Id) { continue }
        $name = 'another program'
        $process = Get-Process -Id $owner.Id -ErrorAction SilentlyContinue
        if ($process) { $name = $process.ProcessName }
        throw "Local game connection port $($owner.Port) is already in use by $name (PID $($owner.Id)). Close that program and try again."
    }
    foreach ($id in @($owners | ForEach-Object { $_.Id } | Select-Object -Unique)) {
        if (Test-OurRelay $id) { Stop-Process -Id $id -Force -ErrorAction SilentlyContinue }
    }
    $until = [DateTime]::UtcNow.AddSeconds(5)
    while ($owners.Count) {
        $owners = @(Get-PortOwners)
        if ($owners.Count -and [DateTime]::UtcNow -gt $until) { throw "Local game connection port $($owners[0].Port) is already in use by a relay of an earlier start that doesn't end (PID $($owners[0].Id)). Restart the PC." }
        if ($owners.Count) { Wait-Moment 200 }
    }
}

# ---------------------------------------------------------------- signing in

function Get-SecretLine {
    # A secret as one line of UTF-8. Its letters are nowhere else afterwards; whoever gets the bytes wipes them.
    param([Security.SecureString]$Secret, [string]$What)
    if (-not $Secret -or -not $Secret.Length) { throw "The $What is missing." }
    $letters = New-Object char[] $Secret.Length
    $memory = [Runtime.InteropServices.Marshal]::SecureStringToGlobalAllocUnicode($Secret)
    try {
        [Runtime.InteropServices.Marshal]::Copy($memory, $letters, 0, $letters.Length)
        foreach ($bad in "`r", "`n", "`0") { if ([Array]::IndexOf($letters, [char]$bad) -ge 0) { throw "The $What has a character that can't be used." } }
        $encoding = New-Object Text.UTF8Encoding $false
        $line = New-Object byte[] ($encoding.GetByteCount($letters) + 1)
        [void]$encoding.GetBytes($letters, 0, $letters.Length, $line, 0)
        $line[$line.Length - 1] = 10
        return , $line
    } finally {
        [Runtime.InteropServices.Marshal]::ZeroFreeGlobalAllocUnicode($memory)
        [Array]::Clear($letters, 0, $letters.Length)
    }
}

function Test-OwnKeys {
    # Has this player keys of their own in the game's settings? The server hears it with the sign-in: a new account is then
    # not asked to select a control type, which would set all keys to standard, for every launcher on this PC.
    param([string]$Game)
    $path = [IO.Path]::Combine($Game, 'ini', 'ironsight_local.ini')
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { return $false }
    try { return ([IO.File]::ReadAllText($path, [Text.Encoding]::GetEncoding(28591)).Replace("`0", '') -match '(?im)^[ \t]*key_\w+[ \t]*=') } catch { return $true }
}

function Invoke-SignIn {
    param($Server, [string]$CredentialPath, [string]$ProfilePath, [bool]$OwnKeys)
    $arguments = @('-B', '-s', '-X', 'utf8', '-m', 'ironsight_retail.auth_client', $Action.ToLowerInvariant(), '--host', $Server.AuthHost, '--port', [string]$Server.AuthPort,
        '--cert-sha256', $Server.AuthCertificateSha256, '--credential-output', $CredentialPath, '--profile-output', $ProfilePath)
    if ($Username) { $arguments += "--username=$Username" }           # one argument: a name may begin with "-"
    if ($Handle) { $arguments += "--handle=$Handle" }
    if ($OwnKeys) { $arguments += '--own-keys' }
    $secrets = @()
    $all = $null
    try {
        if ($Action -ne 'Discord') { $arguments += '--password-stdin'; $secrets += , (Get-SecretLine $Password 'password') }
        if ($DiscordToken) { $arguments += '--discord-token-stdin'; $secrets += , (Get-SecretLine $DiscordToken 'Discord sign-in') }
        $size = 0
        foreach ($line in $secrets) { $size += $line.Length }
        $all = New-Object byte[] $size
        $at = 0
        foreach ($line in $secrets) { [Array]::Copy($line, 0, $all, $at, $line.Length); $at += $line.Length }
        $answer = Invoke-LauncherPython -PackageRoot $packageRoot -Arguments $arguments -InputBytes $all -TimeoutSeconds 90
    } finally {
        foreach ($line in $secrets) { [Array]::Clear($line, 0, $line.Length) }
        if ($all) { [Array]::Clear($all, 0, $all.Length) }
    }
    if ($answer.ExitCode -ne 0) {
        $reason = Get-LastLine $answer.Error
        if (-not $reason) { $reason = Get-LastLine $answer.Output }
        throw "Ironsight account authentication failed ($reason)."
    }
}

function Assert-SignInInput {
    if ($Username -and $Username -cnotmatch '^[A-Za-z0-9_.-]{1,64}$') { throw 'Account names have 1 to 64 letters from A to Z, digits, and the characters _ . -' }
    if ($Action -in 'Login', 'Register' -and -not $Username) { throw 'The account name is missing.' }
    if ($Action -eq 'Register' -and -not $Handle) { throw 'The in-game name is missing: 4 to 16 letters from A to Z or digits.' }
    if ($Handle -and $Action -notin 'Register', 'Discord') { throw 'An in-game name is only given when an account is made.' }
    if ($Handle -and $Handle -cnotmatch '^[A-Za-z0-9._-]{4,16}\z') { throw 'The in-game name needs 4 to 16 letters from A to Z or digits; the characters . _ - are allowed too.' }
    if ($Action -eq 'Discord' -and -not $DiscordToken) { throw 'The Discord sign-in is missing.' }
    if ($DiscordToken -and -not (Test-IronsightOurServer -Pin $server.AuthCertificateSha256)) { throw 'A Discord sign-in is only for our own servers. It was not sent.' }
}

# ---------------------------------------------------------------- is the game still ready for this launcher?

function Test-GameReady {
    param([string]$Game)
    $library = Join-Path $Game 'EOSSDK-Win64-Shipping.dll'
    if (-not (Test-Path -LiteralPath $library -PathType Leaf) -or (Get-Sha256 $library) -ne $ExpectedEosProxySha256) { return $false }
    $answer = Invoke-HiddenProgram -FilePath (Get-LauncherPython -PackageRoot $packageRoot) -WorkingDirectory $packageRoot -TimeoutSeconds 60 `
        -Arguments @('-I', '-B', [IO.Path]::Combine($packageRoot, 'src', 'exe_patch.py'), (Join-Path $Game 'ironsight.exe'), '--check')
    return ($answer.Output.Trim() -ceq 'patched')
}

function Repair-Game {
    # Another launcher, Steam's check of the files, or an installation that was cut short: prepare it once more.
    param([string]$Game)
    $answer = Invoke-HiddenProgram -FilePath (Get-WindowsPowerShell) -WorkingDirectory $packageRoot -TimeoutSeconds 1800 -Arguments @(
        '-NoProfile', '-STA', '-ExecutionPolicy', 'Bypass', '-File', (Join-Path $PSScriptRoot 'Install-IronsightPlayer.ps1'), '-SourceGameRoot', $Game, '-Quiet')
    if ($answer.ExitCode -eq 0) { return }
    $reason = ''
    try {
        $path = [IO.Path]::Combine((Get-LauncherDataRoot (Get-LauncherProduct -PackageRoot $packageRoot)), 'PlayerClient', 'last-update-error.txt')
        $reason = (@([IO.File]::ReadAllLines($path) | Select-Object -Skip 1) -join ' ').Trim()
    } catch { $reason = '' }
    throw "The game could not be prepared for this launcher again. $reason".Trim()
}

# ---------------------------------------------------------------- the steps

if ($Handle) { $Handle = $Handle.Normalize([Text.NormalizationForm]::FormC) }
$game = Assert-GameFolder $GameRoot
if (-not (Test-Path -LiteralPath (Join-Path $game 'ironsight.exe') -PathType Leaf)) { throw "ironsight.exe is not in the game's folder: $game" }
$server = Resolve-IronsightEndpointProfile -Name Public -Region $Region
Assert-SignInInput
if (@(Get-RunningGame -GameOnly:$SignInOnly).Count) { throw 'Close the existing game first: Ironsight or a part of it is still running.' }
if (-not $SignInOnly) { Stop-OldRelays }

$state = Get-IronsightStateRoot -Pin $server.AuthCertificateSha256
[void](New-Item -ItemType Directory -Path $state -Force)
$credentialPath = Join-Path $state 'current-launch-credential.json'
$profilePath = Join-Path $state 'current-player-profile.json'
if ($Action -ne 'Launch') { Invoke-SignIn -Server $server -CredentialPath $credentialPath -ProfilePath $profilePath -OwnKeys (Test-OwnKeys $game) }
Assert-OrdinaryFile $credentialPath 'The sign-in'
Assert-OrdinaryFile $profilePath 'The account''s data'
if ($SignInOnly) { return }

if (-not (Test-GameReady $game)) { Repair-Game $game }

$relays = & (Join-Path $PSScriptRoot 'Start-RetailRelays.ps1') -EndpointProfile Public -Region $Region -LaunchCredentialFile $credentialPath -RegionalRouting
$started = $false
try {
    & (Join-Path $PSScriptRoot 'Start-RetailLab.ps1') -ExpectedEosProxySha256 $ExpectedEosProxySha256 -GameRoot $game -EndpointProfile Public -Region $Region -RegionalRouting `
        -AuthenticatedProfilePath $profilePath -ExpectedPrimaryTcpRelayProcessId $relays.PrimaryTcpProcessId -ExpectedChannelTcpRelayProcessId $relays.ChannelTcpProcessId `
        -ExpectedGameplayUdpRelayProcessId $relays.GameplayUdpProcessId -AllowElevatedWhenUacDisabled:$AllowElevatedWhenUacDisabled -UnprotectedOffline:$UnprotectedOffline
    $started = $true
} finally {
    if (-not $started) { Stop-Process -Id $relays.PrimaryTcpProcessId -Force -ErrorAction SilentlyContinue }
}
