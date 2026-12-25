# SPDX-License-Identifier: AGPL-3.0-only
# The first script of every start of the launcher. Where there is a newer window (Launch-IronsightWeb.ps1) it calls that
# one; otherwise, or if that one can't open, it shows its own. Windows PowerShell 5.1 and PowerShell 7.
#
# It is started without a console that anyone could see: whatever goes wrong has to be said in a box.
param(
    [string]$GameRoot,
    [string]$Region,
    [switch]$Classic
)

Set-StrictMode -Version 3.0
$ErrorActionPreference = 'Stop'

$packageRoot = Split-Path -Parent $PSScriptRoot
$title = 'Ironsight'

function Show-Problem {
    param([string]$Text, [string]$Kind = 'Error')
    Add-Type -AssemblyName System.Windows.Forms
    [void][Windows.Forms.MessageBox]::Show($Text, $title, 'OK', $Kind)
}

# A 32-bit PowerShell sees other folders and another registry: go on in the 64-bit one, once.
if ([Environment]::Is64BitOperatingSystem -and -not [Environment]::Is64BitProcess -and $env:IRONSIGHT_RELAUNCHED_64 -ne '1') {
    $env:IRONSIGHT_RELAUNCHED_64 = '1'
    Import-Module (Join-Path $PSScriptRoot 'IronsightCommon.psm1')
    $arguments = @('-NoLogo', '-NoProfile', '-NonInteractive', '-STA', '-WindowStyle', 'Hidden', '-ExecutionPolicy', 'Bypass', '-File', $PSCommandPath)
    if ($GameRoot) { $arguments += '-GameRoot', $GameRoot }
    if ($Region) { $arguments += '-Region', $Region }
    if ($Classic) { $arguments += '-Classic' }
    Start-Process -FilePath (Join-Path $env:SystemRoot 'Sysnative\WindowsPowerShell\v1.0\powershell.exe') -ArgumentList (ConvertTo-ArgumentLine $arguments) -WindowStyle Hidden
    exit 0
}

try {
    . (Join-Path $PSScriptRoot 'TaskbarIdentity.ps1')
    Set-ProcessTaskbarId                     # before any window is made: Windows takes it only then
} catch { Write-Verbose 'The taskbar shows this window as PowerShell''s.' }

# ---------------------------------------------------------------- what is kept between two starts

function Read-OneLine {
    # The only line of a small file, or '' if there is none.
    param([string]$Path)
    try { return ([IO.File]::ReadAllText($Path)).Trim() } catch { return '' }
}

function Save-Text {
    param([string]$Path, [string]$Text)
    [IO.File]::WriteAllText("$Path.new", $Text, (New-Object Text.UTF8Encoding $false))
    Move-Item -LiteralPath "$Path.new" -Destination $Path -Force
}

function Get-PasswordExtra { return , [Text.Encoding]::UTF8.GetBytes('Ironsight launcher password v1') }

function Protect-Password {
    # With Windows' own encryption for this user: on another PC or for another user it can't be read.
    param([string]$Password)
    Add-Type -AssemblyName System.Security
    $bytes = [Text.Encoding]::UTF8.GetBytes($Password)
    try { return [Convert]::ToBase64String([Security.Cryptography.ProtectedData]::Protect($bytes, (Get-PasswordExtra), 'CurrentUser')) } finally { [Array]::Clear($bytes, 0, $bytes.Length) }
}

function Unprotect-Password {
    param([string]$Text)
    Add-Type -AssemblyName System.Security
    $bytes = [Security.Cryptography.ProtectedData]::Unprotect([Convert]::FromBase64String($Text), (Get-PasswordExtra), 'CurrentUser')
    try { return [Text.Encoding]::UTF8.GetString($bytes) } finally { [Array]::Clear($bytes, 0, $bytes.Length) }
}

function Read-Preferences {
    # Username, Password and RememberPassword; empty where nothing is saved or it can't be read.
    param([string]$Path)
    $saved = [pscustomobject]@{ Username = ''; Password = ''; RememberPassword = $false }
    try { $file = [IO.File]::ReadAllText($Path) | ConvertFrom-Json } catch { return $saved }
    if ($file -isnot [Management.Automation.PSCustomObject]) { return $saved }
    $has = { param($Name, $Type) $file.PSObject.Properties[$Name] -and $file.$Name -is $Type }
    if ((& $has 'Username' ([string])) -and $file.Username -cmatch '^[A-Za-z0-9_.-]{1,64}$') { $saved.Username = $file.Username }
    if (& $has 'RememberPassword' ([bool])) { $saved.RememberPassword = $file.RememberPassword }
    if ($saved.RememberPassword -and (& $has 'ProtectedPassword' ([string])) -and $file.ProtectedPassword) {
        try { $saved.Password = Unprotect-Password $file.ProtectedPassword } catch { $saved.Password = '' }
    }
    return $saved
}

function Save-Preferences {
    # The newer window keeps fields of its own in the same file: they stay as they are.
    param([string]$Path, [string]$Username, [string]$Password, [bool]$Remember)
    $file = $null
    try { $file = [IO.File]::ReadAllText($Path) | ConvertFrom-Json } catch { $file = $null }
    if ($file -isnot [Management.Automation.PSCustomObject]) { $file = New-Object PSObject }
    $protected = ''
    if ($Remember -and $Password) { try { $protected = Protect-Password $Password } catch { $protected = '' } }
    $fields = [ordered]@{ Username = $Username; RememberPassword = $Remember; ProtectedPassword = $protected }
    foreach ($name in $fields.Keys) { $file | Add-Member -NotePropertyName $name -NotePropertyValue $fields[$name] -Force }
    Save-Text $Path ($file | ConvertTo-Json -Depth 8)
}

function Write-Log {
    # Beside the sign-ins, for whoever helps this player. Names of Windows users are left out.
    param([string]$Name, [string]$Text)
    try {
        $clean = [regex]::Replace($Text, '(?i)([\\/]Users[\\/])[^\\/\r\n]+', '$1<user>')
        [IO.File]::AppendAllText((Join-Path $state $Name), "$([DateTime]::UtcNow.ToString('yyyy-MM-ddTHH:mm:ssZ')) $clean`r`n")
    } catch { Write-Verbose 'No log.' }
}

# ---------------------------------------------------------------- before the window

$product = $null
$state = $null
try {
    Import-Module (Join-Path $PSScriptRoot 'IronsightCommon.psm1')
    Import-Module (Join-Path $PSScriptRoot 'IronsightEndpointProfiles.psm1')
    $product = Get-LauncherProduct -PackageRoot $packageRoot
    $title = $product.name
    $version = Read-OneLine (Join-Path $packageRoot 'IRONSIGHT-LAUNCHER-VERSION.txt')
    if ($version -cnotmatch '^(development|\d{4}\.\d{1,2}\.\d{1,2}\.\d{1,6})$') { throw 'A part of this launcher is missing (its version). Install it again.' }
    $regions = @(Get-IronsightEndpointRegions)
    $server = Resolve-IronsightEndpointProfile
    $state = Get-IronsightStateRoot -Pin $server.AuthCertificateSha256
    [void](New-Item -ItemType Directory -Path $state -Force)
    if (-not $GameRoot) { $GameRoot = Join-Path (Get-LauncherDataRoot $product) 'RetailLab' }
    $GameRoot = Assert-GameFolder $GameRoot
    if (-not (Test-Path -LiteralPath (Join-Path $GameRoot 'ironsight.exe') -PathType Leaf)) { throw "Ironsight is not in $GameRoot any more. If you moved the game, start Install Ironsight.cmd again." }
} catch {
    Show-Problem $_.Exception.Message
    exit 1
}

$launcherStart = $null
try { $launcherStart = Update-LauncherShortcut -PackageRoot $packageRoot -GameRoot $GameRoot } catch { $launcherStart = $null }

$newWindow = Join-Path $PSScriptRoot 'Launch-IronsightWeb.ps1'
if (-not $Classic -and $env:IRONSIGHT_CLASSIC_LAUNCHER -ne '1' -and (Test-Path -LiteralPath $newWindow -PathType Leaf) -and (Test-IronsightOurServer -Pin $server.AuthCertificateSha256)) {
    try {
        $global:LASTEXITCODE = 0
        & $newWindow -GameRoot $GameRoot -Region $Region
        if ($LASTEXITCODE -eq 0) { exit 0 }
        $why = "exit code $LASTEXITCODE"
        if ($LASTEXITCODE -eq 3) { $why = 'WebView2 is not on this PC' }
        Write-Log 'web-window-error.log' "The new window did not open: $why"
    } catch { Write-Log 'web-window-error.log' "The new window did not open: $($_.Exception.Message)" }
}

# ---------------------------------------------------------------- what the window says

function Test-Form {
    # The first thing that is wrong with what was typed: which field, and what to say. Nothing if all is well.
    param([bool]$Creating, [string]$Username, [string]$Password, [string]$Handle, [string]$Again)
    $wrong = { param($Field, $Text) [pscustomobject]@{ Field = $Field; Text = $Text } }
    if ($Username -cnotmatch '^[A-Za-z0-9_.-]{1,64}$') { return (& $wrong 'Username' 'Type your account name: 1 to 64 letters from A to Z, digits, and the characters _ . -') }
    if ($Creating -and $Handle -cnotmatch '^[A-Za-z0-9._-]{4,16}\z') { return (& $wrong 'Handle' 'Choose an in-game name with 4 to 16 letters from A to Z or digits. The characters . _ - are allowed too. The server takes no spaces, no letters with accents and no other alphabets.') }
    if (-not $Password) { return (& $wrong 'Password' 'Type your password.') }
    if ([Text.Encoding]::UTF8.GetByteCount($Password) -gt 1024) { return (& $wrong 'Password' 'This password is too long.') }
    if ($Creating -and $Password.Length -lt 8) { return (& $wrong 'Password' 'Choose a password with at least 8 letters.') }
    if ($Creating -and $Password -cne $Again) { return (& $wrong 'Again' 'The two passwords are not the same.') }
}

function Get-PlainError {
    # An error of the scripts in words for a player. LinkCode: what to post in Discord.
    param([string]$Message, [bool]$Creating)
    $say = { param($Text, $LinkCode = '', $Channel = '') [pscustomobject]@{ Text = $Text; LinkCode = $LinkCode; Channel = $Channel } }
    if ($Message -match 'too many sign-in attempts, try again in (\d+) minutes') { return (& $say "There were too many attempts to sign in. Wait $($Matches[1]) minutes, then try again.") }
    if ($Message -match 'discord link required: (\S+) ([a-z0-9-]+)') { return (& $say "This account has to be linked with Discord once. Post this in #$($Matches[2]) on the server's Discord, then press PLAY again:`r`n`r`n!link $($Matches[1])`r`n`r`nIt is copied already: press Ctrl+V there." $Matches[1] $Matches[2]) }
    if ($Message -match 'discord step: handle_taken') { return (& $say 'Somebody has this in-game name already. Choose another one.') }
    if ($Message -match 'discord step: handle_invalid') { return (& $say "The server does not accept this in-game name. Choose another one, with 4 to 16 letters from A to Z, digits or the characters . _ -`r`n`r`nNames such as Server or Admin are not given to anybody.") }
    if ($Message -match 'discord step: registration_closed') { return (& $say 'This server takes no new accounts at the moment.') }
    if ($Message -match 'discord step: account_banned') { return (& $say 'This account is banned from the server.') }
    if ($Message -match 'discord step: ') { return (& $say 'This step of signing in needs the launcher''s new window. It needs Microsoft Edge WebView2: get the "Evergreen Bootstrapper" from Microsoft''s WebView2 page, install it, and start the launcher again.') }
    if ($Message -match 'certificate is not the expected one') { return (& $say 'Another computer answered instead of the server, so your password was not sent. Some antivirus programs do this when they look into encrypted connections. If the launcher is old, install the newest one.') }
    if ($Message -match 'service is unavailable' -and $product.loopback_server) { return (& $say 'The server did not answer. Is it on this PC? Then its black window must be open: start Play alone.cmd or Host a server.cmd. Is it a friend''s? Ask if the server is running and if the address in your ZIP is still right.') }
    if ($Message -match 'service is unavailable') { return (& $say 'The server did not answer. Check your internet connection and try again in a few minutes.') }
    if ($Message -match 'returned an invalid response') { return (& $say 'The server''s answer was not complete. Try again. If it stays like this, the launcher may be too old.') }
    if ($Message -match 'could not write|permission') { return (& $say 'The launcher could not save your sign-in. An antivirus program may be blocking it: allow the launcher there, then try again.') }
    if ($Message -match '\(authentication failed\)') {
        if ($Creating) { return (& $say 'The account could not be created. Somebody may have this account name or in-game name already: try another one. Or this server takes no new accounts: ask who runs it.') }
        return (& $say 'The account name or the password is wrong. New here? Choose CREATE ACCOUNT first.')
    }
    return (& $say $Message)
}

function Get-CrashNote {
    # Once after a crash of the game. '' if there was none.
    param([string]$Path)
    try {
        $last = [IO.File]::ReadAllText($Path) | ConvertFrom-Json
        if ([string]$last.kind -cne 'crash') { return '' }
        Remove-Item -LiteralPath $Path -Force
        if ($last.PSObject.Properties['sent'] -and $last.sent -is [bool] -and $last.sent) { return 'The game crashed last time. A report was sent, so it can be looked into.' }
        return 'The game crashed last time.'
    } catch { return '' }
}

function Get-UpdateNote {
    # What the update program says, for the status line, and whether PLAY has to wait for it.
    param($Status)
    $text = { param($Name) if ($Status.PSObject.Properties[$Name]) { [string]$Status.$Name } else { '' } }
    switch -CaseSensitive (& $text 'state') {
        'checking' { return [pscustomobject]@{ Text = 'Looking for a newer launcher...'; Wait = $true } }
        'downloading' {
            $part = ''
            $size, $got = [double]('0' + (& $text 'size')), [double]('0' + (& $text 'got'))
            if ($size -gt 0) { $part = " ($([int][Math]::Min(100, 100 * $got / $size)) %)" }
            return [pscustomobject]@{ Text = "Loading launcher $(& $text 'version')$part..."; Wait = $true }
        }
        'installing' { return [pscustomobject]@{ Text = 'Installing the new launcher...'; Wait = $true } }
        'ready' { return [pscustomobject]@{ Text = 'Starting the new launcher...'; Wait = $true } }
        'error' { return [pscustomobject]@{ Text = "Update failed: $(& $text 'error') You can still play this version."; Wait = $false } }
        default { return [pscustomobject]@{ Text = ''; Wait = $false } }
    }
}

function Start-NewVersion {
    # The update program has put the new version beside this one. Returns when it runs; an error if it can't.
    param($Status)
    $folder = [IO.Path]::GetFullPath([string]$Status.release)
    if ((Split-Path -Parent $folder) -ine (Split-Path -Parent $packageRoot) -or $folder -ieq $packageRoot -or -not (Test-Path -LiteralPath (Join-Path $folder 'MANIFEST.sha256'))) { throw 'the new version is not where it should be.' }
    if ($Status.PSObject.Properties['needs_admin'] -and $Status.needs_admin) {
        if (@(Get-RunningGame).Count) { throw 'close Ironsight, then start the launcher again.' }
        $done = Invoke-HiddenProgram -FilePath (Get-WindowsPowerShell) -TimeoutSeconds 1800 -Arguments @('-NoProfile', '-STA', '-ExecutionPolicy', 'Bypass', '-File',
            [IO.Path]::Combine($folder, 'scripts', 'Install-IronsightPlayer.ps1'), '-Quiet', '-SourceGameRoot', $GameRoot)
        if ($done.ExitCode -ne 0) { throw (Get-LastLine $done.Output) }
    } else { [void](Update-LauncherShortcut -PackageRoot $folder -GameRoot $GameRoot) }
    $start = New-HiddenStart -FilePath (Get-LauncherPython -PackageRoot $folder -NoWindow) -WorkingDirectory $folder -Arguments @([IO.Path]::Combine($folder, 'scripts', 'start_ironsight.pyw'), '-GameRoot', $GameRoot)
    [Diagnostics.Process]::Start($start).Dispose()
}

function Stop-LeftRelays {
    # Relays of an earlier start that the game doesn't need any more, whichever ports they have.
    if (@(Get-RunningGame -GameOnly).Count) { return }
    try {
        foreach ($entry in @(Get-CimInstance -ClassName Win32_Process -Filter "Name = 'python.exe' OR Name = 'pythonw.exe'" -ErrorAction Stop)) {
            if ([string]$entry.CommandLine -match '-m\s+ironsight_retail\.(regional_relay_cli|tcp_forwarder|udp_forwarder)(\s|$)') { Stop-Process -Id $entry.ProcessId -Force -ErrorAction SilentlyContinue }
        }
    } catch { Write-Verbose 'The start itself looks at the ports once more.' }
}

function ConvertTo-Secret {
    param([string]$Text)
    $secret = New-Object Security.SecureString
    foreach ($letter in $Text.ToCharArray()) { $secret.AppendChar($letter) }
    $secret.MakeReadOnly()
    return $secret
}

# ---------------------------------------------------------------- can the servers be reached?
# Connections that are opened in the background and looked at by the window's clock, so that the window never waits.

function New-Probe {
    param([string]$HostName, [int]$Port)
    return [pscustomobject]@{ HostName = $HostName; Port = $Port; Client = $null; Task = $null; Watch = $null; Next = [DateTime]::MinValue; Milliseconds = -1; Failed = '' }
}

function Step-Probe {
    # True when there is news: Milliseconds (-1: not reached) and Failed ('', 'refused', 'silent').
    param($Probe, [int]$EverySeconds, [int]$GiveUpSeconds = 4)
    if (-not $Probe.Task) {
        if ([DateTime]::UtcNow -lt $Probe.Next) { return $false }
        $Probe.Next = [DateTime]::UtcNow.AddSeconds($EverySeconds)
        $Probe.Client = New-Object Net.Sockets.TcpClient
        $Probe.Watch = [Diagnostics.Stopwatch]::StartNew()
        $Probe.Task = $Probe.Client.ConnectAsync($Probe.HostName, $Probe.Port)
        return $false
    }
    if (-not $Probe.Task.IsCompleted -and $Probe.Watch.Elapsed.TotalSeconds -lt $GiveUpSeconds) { return $false }
    if ($Probe.Task.IsCompleted -and -not $Probe.Task.IsFaulted) { $Probe.Milliseconds = [int]$Probe.Watch.ElapsedMilliseconds; $Probe.Failed = '' }
    else {
        $Probe.Milliseconds = -1
        $Probe.Failed = 'silent'
        if ($Probe.Task.IsFaulted) { $Probe.Failed = 'refused'; [void]$Probe.Task.Exception }
    }
    $Probe.Client.Close()
    $Probe.Task = $null
    return $true
}

# ---------------------------------------------------------------- the window

function New-Color { param([int]$Red, [int]$Green, [int]$Blue) return [Drawing.Color]::FromArgb($Red, $Green, $Blue) }

function Add-Control {
    # One control at a place in the window: kind, text, x, y, width, height, and what is special about it.
    param($Parent, [string]$Kind, [string]$Text, [int[]]$Place, [hashtable]$More = @{})
    $control = New-Object "Windows.Forms.$Kind"
    $control.Text = $Text
    $control.SetBounds($Place[0], $Place[1], $Place[2], $Place[3])
    foreach ($name in $More.Keys) { $control.$name = $More[$name] }
    $Parent.Controls.Add($control)
    return $control
}

function Set-Creating {
    # SIGN IN or CREATE ACCOUNT
    param([bool]$On)
    $ui.Creating = $On
    foreach ($name in 'HandleLabel', 'Handle', 'AgainLabel', 'Again') { $ui[$name].Visible = $On }
    $ui.SignInTab.ForeColor, $ui.CreateTab.ForeColor = $ui.Colors.Bright, $ui.Colors.Dim
    if ($On) { $ui.SignInTab.ForeColor, $ui.CreateTab.ForeColor = $ui.Colors.Dim, $ui.Colors.Bright }
    $ui.Play.Text = 'PLAY'
    if ($On) { $ui.Play.Text = 'CREATE AND PLAY' }
}

function Set-Busy {
    # While the start runs, only Windows' own drawing of the window goes on.
    param([bool]$On)
    $ui.Busy = $On
    if ($On) { $ui.Clock.Stop() } else { $ui.Clock.Start() }
    foreach ($name in 'SignInTab', 'CreateTab', 'Username', 'Password', 'Handle', 'Again', 'Remember', 'Forget', 'Reopen', 'Play', 'Close', 'Regions') { $ui[$name].Enabled = -not $On }
    if ($On) { $ui.Form.Cursor = [Windows.Forms.Cursors]::WaitCursor } else { $ui.Form.Cursor = [Windows.Forms.Cursors]::Default }
}

function Get-ChosenRegion {
    if ($regions.Count -lt 2) { return '' }
    $at = $ui.Regions.SelectedIndex
    if ($at -ge 0) { return $regions[$at].RegionKey }
    return ($regions | Where-Object { $_.IsDefaultRegion }).RegionKey
}

function Update-Regions {
    # Name, connection time and players of each region. Nobody has chosen yet: the quickest one.
    param([switch]$All)
    if ($regions.Count -lt 2) { return }
    $news = [bool]$All
    for ($n = 0; $n -lt $regions.Count; $n++) { if (Step-Probe $ui.RegionProbes[$n] 10) { $news = $true } }
    if (-not $news) { return }
    $ui.Filling = $true
    for ($n = 0; $n -lt $regions.Count; $n++) {
        $probe, $text = $ui.RegionProbes[$n], $regions[$n].RegionName
        if ($probe.Milliseconds -ge 0) { $text += "   $($probe.Milliseconds) ms" } elseif ($probe.Failed) { $text += '   not reachable' }
        $key = $regions[$n].RegionKey
        if ($ui.Players.ContainsKey($key)) { $text += "   $($ui.Players[$key]) online" }
        if ([string]$ui.Regions.Items[$n] -cne $text) { $ui.Regions.Items[$n] = $text }
    }
    if (-not $ui.RegionChosen) {
        $known = @(0..($regions.Count - 1) | Where-Object { $ui.RegionProbes[$_].Milliseconds -ge 0 } | Sort-Object { $ui.RegionProbes[$_].Milliseconds })
        if ($known.Count) { $ui.Regions.SelectedIndex = $known[0] }
    }
    $ui.Filling = $false
}

function Update-ServerCard {
    if (-not (Step-Probe $ui.ServerProbe 5)) { return }
    if ($ui.ServerProbe.Milliseconds -ge 0) { $ui.Server.Text = 'Online'; $ui.Server.ForeColor = $ui.Colors.Good; return }
    $ui.Server.ForeColor = $ui.Colors.Bad
    if ($ui.ServerProbe.Failed -eq 'refused') { $ui.Server.Text = 'Offline' } else { $ui.Server.Text = 'Not reachable' }
}

function Update-Players {
    # From a program of its own, like everything that takes time.
    if (-not $product.updates) { return }
    if ($ui.PlayersTask) {
        if (-not $ui.PlayersTask.HasExited) { return }
        try {
            $counts = $ui.PlayersText.Result | ConvertFrom-Json
            $ui.Players = @{}
            foreach ($entry in $counts.PSObject.Properties) { $ui.Players[$entry.Name] = [int]$entry.Value }
        } catch { $ui.Players = @{} }
        $ui.PlayersTask.Dispose()
        $ui.PlayersTask = $null
        Update-Regions -All
        return
    }
    if ([DateTime]::UtcNow -lt $ui.PlayersNext) { return }
    $ui.PlayersNext = [DateTime]::UtcNow.AddSeconds(15)
    try {
        $start = New-HiddenStart -FilePath (Get-LauncherPython -PackageRoot $packageRoot) -WorkingDirectory $packageRoot -Environment @{ PYTHONPATH = (Join-Path $packageRoot 'src') } `
            -Arguments @('-B', '-m', 'ironsight_retail.players_online', '--host', $server.AuthHost, '--cert-sha256', $server.AuthCertificateSha256)
        $start.RedirectStandardOutput = $true
        $ui.PlayersTask = [Diagnostics.Process]::Start($start)
        $ui.PlayersText = $ui.PlayersTask.StandardOutput.ReadToEndAsync()
    } catch { $ui.PlayersTask = $null }
}

function Start-UpdateCheck {
    if (-not $product.updates -or $version -eq 'development') { return }
    $ui.UpdatePath = Join-Path $state 'update-status.json'
    try {
        if (Test-Path -LiteralPath $ui.UpdatePath) { Remove-Item -LiteralPath $ui.UpdatePath -Force }
        $arguments = @('-B', '-m', 'ironsight_retail.launcher_update', '--host', $server.AuthHost, '--current', $version, '--package-root', $packageRoot, '--status', $ui.UpdatePath)
        if ((Read-OneLine (Join-Path $state 'launcher-test-builds.txt')) -eq '1') { $arguments += '--channel', 'test' }
        $start = New-HiddenStart -FilePath (Get-LauncherPython -PackageRoot $packageRoot) -WorkingDirectory $packageRoot -Arguments $arguments -Environment @{ PYTHONPATH = (Join-Path $packageRoot 'src') }
        [Diagnostics.Process]::Start($start).Dispose()
        $ui.UpdateBegan = [DateTime]::UtcNow
        $ui.Updating = $true
        $ui.Play.Enabled = $false
        $ui.Status.Text = 'Looking for a newer launcher...'
    } catch { $ui.Updating = $false }
}

function Step-Update {
    if (-not $ui.Updating) { return }
    $status = $null
    try { $status = [IO.File]::ReadAllText($ui.UpdatePath) | ConvertFrom-Json } catch { $status = $null }
    $waited = ([DateTime]::UtcNow - $ui.UpdateBegan).TotalSeconds
    $note = [pscustomobject]@{ Text = ''; Wait = $false }
    if ($status) { $note = Get-UpdateNote $status } elseif ($waited -lt 12) { return }
    if ($note.Wait -and $waited -lt 600) {
        $ui.Status.Text = $note.Text
        if ([string]$status.state -cne 'ready') { return }
        try {
            $ui.Updating = $false
            Set-Busy $true
            Start-NewVersion $status
            $ui.Form.Close()
            return
        } catch {
            Set-Busy $false
            $note = [pscustomobject]@{ Text = "Update failed: $($_.Exception.Message) You can still play this version."; Wait = $false }
        }
    }
    $ui.Updating = $false
    $ui.Play.Enabled = $true
    $ui.Status.Text = $note.Text
}

function Invoke-Play {
    # The big button
    $wrong = Test-Form -Creating $ui.Creating -Username $ui.Username.Text.Trim() -Password $ui.Password.Text -Handle $ui.Handle.Text.Trim() -Again $ui.Again.Text
    if ($wrong) {
        Show-Problem $wrong.Text 'Warning'
        [void]$ui[$wrong.Field].Focus()
        return
    }
    $name = $ui.Username.Text.Trim()
    try { Save-Preferences (Join-Path $state 'launcher-preferences.json') $name $ui.Password.Text $ui.Remember.Checked } catch { Write-Log 'launcher-error.log' "The sign-in was not saved: $($_.Exception.Message)" }
    Set-Busy $true
    $ui.Status.Text = 'Signing in and starting Ironsight. After another Ironsight launcher: up to a minute.'
    $ui.Form.Refresh()
    try {
        Stop-LeftRelays
        $env:IRONSIGHT_REPORT_HOST = $server.AuthHost
        $env:IRONSIGHT_REPORT_USER = $name
        $env:IRONSIGHT_LAUNCHER_VERSION = $version
        $env:IRONSIGHT_REOPEN_LAUNCHER = [string][int]$ui.Reopen.Checked
        $call = @{ Action = 'Login'; GameRoot = $GameRoot; Username = $name; Password = (ConvertTo-Secret $ui.Password.Text); AllowElevatedWhenUacDisabled = $true; UnprotectedOffline = $true }
        if ($ui.Creating) { $call.Action = 'Register'; $call.Handle = $ui.Handle.Text.Trim() }
        $chosen = Get-ChosenRegion
        if ($chosen) { $call.Region = $chosen }
        [void](& (Join-Path $PSScriptRoot 'Launch-IronsightAccount.ps1') @call 3>$null)
        $ui.Form.Close()
    } catch {
        $message = $_.Exception.Message
        $created = $ui.Creating -and $message -notmatch 'authentication failed \('
        Write-Log 'launcher-error.log' ($message + "`r`n" + $_.ScriptStackTrace)
        Set-Busy $false
        $ui.Status.Text = ''
        if ($created -and (Test-Path -LiteralPath (Join-Path $state 'current-player-profile.json'))) { Set-Creating $false }      # the account is there: next time sign in
        $said = Get-PlainError $message $ui.Creating
        if ($said.LinkCode) { try { [Windows.Forms.Clipboard]::SetText("!link $($said.LinkCode)") } catch { Write-Verbose 'The clipboard is busy.' } }
        Show-Problem $said.Text
        if ($said.LinkCode -and $product.links.discord) { Start-Process $product.links.discord }
    }
}

function New-LauncherWindow {
    $dark, $card = (New-Color 17 20 25), (New-Color 27 32 39)
    $ui.Colors = @{ Bright = (New-Color 240 242 245); Dim = (New-Color 142 152 164); Good = (New-Color 108 196 132); Bad = (New-Color 232 120 104); Mark = (New-Color 233 164 62) }
    $font = { param($Size, $Bold) if ($Bold) { New-Object Drawing.Font 'Segoe UI', $Size, ([Drawing.FontStyle]::Bold) } else { New-Object Drawing.Font 'Segoe UI', $Size } }
    $form = New-Object Windows.Forms.Form
    $ui.Form = $form
    $form.Text = $product.name
    $form.FormBorderStyle = 'None'
    $form.StartPosition = 'CenterScreen'
    $form.ClientSize = New-Object Drawing.Size 1040, 620
    $form.BackColor, $form.ForeColor, $form.Font = $dark, $ui.Colors.Bright, (& $font 10)
    $icon = Join-Path $GameRoot 'ironsight.exe'
    if ($product.icon) { $icon = Join-Path $packageRoot $product.icon }
    try { if ($icon.EndsWith('.ico')) { $form.Icon = New-Object Drawing.Icon $icon } else { $form.Icon = [Drawing.Icon]::ExtractAssociatedIcon($icon) } } catch { Write-Verbose 'No icon.' }
    $flat = @{ FlatStyle = 'Flat'; ForeColor = $ui.Colors.Dim; Cursor = [Windows.Forms.Cursors]::Hand; UseVisualStyleBackColor = $false }

    # the bar at the top: move, minimise, close
    $bar = Add-Control $form 'Panel' '' @(0, 0, 1040, 40)
    [void](Add-Control $bar 'Label' $product.name @(18, 10, 500, 22) @{ ForeColor = $ui.Colors.Dim })
    $ui.Minimise = Add-Control $bar 'Button' '_' @(948, 4, 40, 32) $flat
    $ui.Close = Add-Control $bar 'Button' 'X' @(992, 4, 40, 32) $flat
    $ui.Minimise.AccessibleName, $ui.Close.AccessibleName = 'Minimise', 'Close'
    $hold = @{ From = $null }
    $down = { param($Source, $What) if ($What.Button -eq 'Left') { $hold.From = [Windows.Forms.Cursor]::Position; $hold.At = $form.Location } }.GetNewClosure()
    $move = { param($Source, $What) if ($hold.From) { $now = [Windows.Forms.Cursor]::Position; $form.Location = New-Object Drawing.Point ($hold.At.X + $now.X - $hold.From.X), ($hold.At.Y + $now.Y - $hold.From.Y) } }.GetNewClosure()
    $up = { param($Source, $What) $hold.From = $null }.GetNewClosure()
    foreach ($part in @($bar) + @($bar.Controls | Where-Object { $_ -is [Windows.Forms.Label] })) { $part.Add_MouseDown($down); $part.Add_MouseMove($move); $part.Add_MouseUp($up) }
    $ui.Minimise.Add_Click({ $form.WindowState = 'Minimized' }.GetNewClosure())
    $ui.Close.Add_Click({ $form.Close() }.GetNewClosure())

    # left: what this is, the server, links, regions
    $top = 70
    if ($product.picture) {
        try {
            [void](Add-Control $form 'PictureBox' '' @(48, $top, 96, 96) @{ Image = [Drawing.Image]::FromFile((Join-Path $packageRoot $product.picture)); SizeMode = 'Zoom' })
            $top += 106
        } catch { Write-Verbose 'No picture.' }
    }
    [void](Add-Control $form 'Label' $product.small_title @(46, $top, 500, 24) @{ ForeColor = $ui.Colors.Mark; Font = (& $font 10 $true) })
    [void](Add-Control $form 'Label' $product.second_title @(42, ($top + 22), 520, 62) @{ Font = (& $font 30 $true) })
    [void](Add-Control $form 'Label' $product.tagline @(46, ($top + 90), 480, 48) @{ ForeColor = $ui.Colors.Dim })
    $box = Add-Control $form 'Panel' '' @(48, ($top + 150), 480, 46) @{ BackColor = $card }
    [void](Add-Control $box 'Label' 'Server' @(14, 13, 90, 22) @{ ForeColor = $ui.Colors.Dim })
    $ui.Server = Add-Control $box 'Label' 'Looking...' @(110, 13, 350, 22) @{ Font = (& $font 10 $true) }
    $ui.Regions = Add-Control $form 'ListBox' '' @(48, ($top + 208), 480, 104) @{ BackColor = $card; ForeColor = $ui.Colors.Bright; BorderStyle = 'None'; IntegralHeight = $false; Visible = ($regions.Count -gt 1); AccessibleName = 'Region' }
    foreach ($entry in $regions) { [void]$ui.Regions.Items.Add($entry.RegionName) }
    $names = [ordered]@{ discord = 'Discord'; how_to_join = 'How to join'; report = 'Report a problem'; status = 'Server status'; updates = 'What is new'; support = 'Support us' }
    $x, $y = 46, 560
    foreach ($key in $names.Keys) {
        $address = $product.links.$key
        if ($address -notmatch '^https://') { continue }
        $link = Add-Control $form 'LinkLabel' $names[$key] @($x, $y, 90, 22) @{ LinkColor = $ui.Colors.Dim; ActiveLinkColor = $ui.Colors.Bright; AutoSize = $true }
        $link.Add_LinkClicked({ Start-Process $address }.GetNewClosure())
        $x += $link.Width + 14
    }

    # right: the account
    $right = Add-Control $form 'Panel' '' @(600, 60, 392, 530) @{ BackColor = $card }
    $tab = $flat.Clone()
    $tab.Font = & $font 11 $true
    $ui.SignInTab = Add-Control $right 'Button' 'SIGN IN' @(20, 16, 150, 38) $tab
    $ui.CreateTab = Add-Control $right 'Button' 'CREATE ACCOUNT' @(176, 16, 196, 38) $tab
    $field = @{ BackColor = $dark; ForeColor = $ui.Colors.Bright; BorderStyle = 'FixedSingle'; Font = (& $font 11) }
    $y = 66
    foreach ($entry in @(@('Username', 'Account name', 64), @('Password', 'Password', 1024), @('Handle', 'In-game name', 16), @('Again', 'Password again', 1024))) {
        $ui[$entry[0] + 'Label'] = Add-Control $right 'Label' $entry[1] @(22, $y, 340, 20) @{ ForeColor = $ui.Colors.Dim }
        $ui[$entry[0]] = Add-Control $right 'TextBox' '' @(24, ($y + 21), 344, 28) $field
        $ui[$entry[0]].MaxLength = $entry[2]
        $ui[$entry[0]].AccessibleName = $entry[1]
        $y += 57
    }
    foreach ($name in 'Password', 'Again') { $ui[$name].UseSystemPasswordChar = $true }
    $ui.Remember = Add-Control $right 'CheckBox' 'Remember me on this PC' @(24, 300, 210, 24)
    $ui.Forget = Add-Control $right 'LinkLabel' 'Forget saved login' @(244, 303, 130, 20) @{ LinkColor = $ui.Colors.Dim }
    if ($product.password_help) {
        $help = Add-Control $right 'LinkLabel' $product.password_help @(24, 328, 344, 20) @{ LinkColor = $ui.Colors.Dim }
        $address = $product.password_help_link
        if ($address -match '^https://') { $help.Add_LinkClicked({ Start-Process $address }.GetNewClosure()) } else { $help.LinkArea = New-Object Windows.Forms.LinkArea 0, 0; $help.ForeColor = $ui.Colors.Dim }
    }
    $ui.Play = Add-Control $right 'Button' 'PLAY' @(24, 356, 344, 54) @{ FlatStyle = 'Flat'; BackColor = $ui.Colors.Mark; ForeColor = $dark; Font = (& $font 15 $true); Cursor = [Windows.Forms.Cursors]::Hand; UseVisualStyleBackColor = $false }
    $ui.Status = Add-Control $right 'Label' '' @(24, 418, 344, 66) @{ ForeColor = $ui.Colors.Dim }
    $ui.Reopen = Add-Control $right 'CheckBox' 'Open the launcher again when the game closes' @(24, 490, 344, 24) @{ ForeColor = $ui.Colors.Dim }
    $form.AcceptButton = $ui.Play

    $ui.SignInTab.Add_Click({ Set-Creating $false; [void]$ui.Username.Focus() })
    $ui.CreateTab.Add_Click({ Set-Creating $true; [void]$ui.Username.Focus() })
    $ui.Play.Add_Click({ Invoke-Play })
    $ui.Forget.Add_LinkClicked({
            try { Save-Preferences (Join-Path $state 'launcher-preferences.json') '' '' $false } catch { Show-Problem "The saved login could not be removed: $($_.Exception.Message)" }
            $ui.Username.Text, $ui.Password.Text, $ui.Remember.Checked = '', '', $false
            $ui.Status.Text = 'The saved login is gone from this PC.'
        })
    $ui.Reopen.Add_CheckedChanged({ try { Save-Text (Join-Path $state 'launcher-reopen.txt') ([string][int]$ui.Reopen.Checked) } catch { Write-Verbose 'Not saved.' } })
    $ui.Regions.Add_SelectedIndexChanged({
            if ($ui.Filling -or $ui.Regions.SelectedIndex -lt 0) { return }
            $ui.RegionChosen = $true
            try { Save-Text (Join-Path $state 'launcher-region.txt') (Get-ChosenRegion) } catch { Write-Verbose 'Not saved.' }
        })
    $ui.Clock = New-Object Windows.Forms.Timer
    $ui.Clock.Interval = 30
    $ui.Clock.Add_Tick({ Update-ServerCard; Update-Regions; Update-Players; Step-Update })
    $form.Add_Shown({
            try { Set-WindowTaskbarIdentity -Form $ui.Form -Start $launcherStart } catch { Write-Verbose 'The taskbar keeps what it had.' }
            Start-UpdateCheck
            $ui.Clock.Start()
            if ($ui.Username.Text) { [void]$ui.Password.Focus() } else { [void]$ui.Username.Focus() }
        })
    return $form
}

try {
    Add-Type -AssemblyName System.Windows.Forms, System.Drawing
    [Windows.Forms.Application]::EnableVisualStyles()
    $ui = @{ Busy = $false; Creating = $false; Filling = $false; RegionChosen = $false; Updating = $false; Players = @{}; PlayersTask = $null; PlayersNext = [DateTime]::MinValue }
    $ui.ServerProbe = New-Probe $server.AuthHost $server.AuthPort
    $ui.RegionProbes = @($regions | ForEach-Object { New-Probe $_.Host $_.PrimaryTcpPort })
    $form = New-LauncherWindow

    $saved = Read-Preferences (Join-Path $state 'launcher-preferences.json')
    $given = [string]$env:IRONSIGHT_ACCOUNT_NAME                     # who hosts a server on this PC plays with that account
    $ui.Username.Text, $ui.Password.Text, $ui.Remember.Checked = $saved.Username, $saved.Password, $saved.RememberPassword
    if (-not $saved.Username -and $given -cmatch '^[A-Za-z0-9_.-]{1,64}$') { $ui.Username.Text = $given }
    Set-Creating (-not $ui.Username.Text)
    $ui.Reopen.Checked = (Read-OneLine (Join-Path $state 'launcher-reopen.txt')) -ne '0'
    $wanted = $Region
    if (-not $wanted) { $wanted = Read-OneLine (Join-Path $state 'launcher-region.txt') }
    for ($n = 0; $n -lt $regions.Count; $n++) { if ($regions[$n].RegionKey -ceq $wanted) { $ui.Filling = $true; $ui.Regions.SelectedIndex = $n; $ui.Filling = $false; $ui.RegionChosen = $true } }
    $ui.Status.Text = Get-CrashNote (Join-Path $state 'last-session.json')
    Set-WhileWaiting { [Windows.Forms.Application]::DoEvents() }

    [void]$form.ShowDialog()
    $ui.Clock.Stop()
    $form.Dispose()
    exit 0
} catch {
    Write-Log 'launcher-error.log' ("The window did not open: $($_.Exception.Message)`r`n$($_.ScriptStackTrace)")
    Show-Problem "The launcher could not open its window: $($_.Exception.Message)"
    exit 1
}
