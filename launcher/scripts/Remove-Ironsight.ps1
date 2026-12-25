# SPDX-License-Identifier: AGPL-3.0-only
# Takes this launcher off the PC again: Remove Ironsight.cmd starts it. The game stays, and gets its own files back.
# README PLAYER.txt lists what the launcher changed. Windows PowerShell 5.1 and PowerShell 7.
#
#   Remove-Ironsight.ps1 [-GameRoot <folder>] [-Accounts Ask|Keep|Delete] [-Yes]        exit code 0: all of it, 1: not all
#
# It asks before it begins, and once more before it deletes the player's sign-in and, on the PC that was the server, all
# accounts. What needs an administrator (the firewall's rules, often the game's folder) is done by a second PowerShell
# that Windows asks about; everything in the player's own folder is done by this one.
param(
    [string]$GameRoot,
    [ValidateSet('Ask', 'Keep', 'Delete')][string]$Accounts = 'Ask',
    [switch]$Yes,
    [switch]$KeepRevival,                    # another launcher is here too: its downloads stay
    [string]$GamePart                        # (Run-AsAdministrator.ps1 calls it with this: do the game's part, write what was done there)
)

Set-StrictMode -Version 3.0
$ErrorActionPreference = 'Stop'

$packageRoot = Split-Path -Parent $PSScriptRoot
Import-Module (Join-Path $PSScriptRoot 'IronsightCommon.psm1')
. (Join-Path $PSScriptRoot 'Prepare-Base.ps1') -PackageRoot $packageRoot -GameRoot $GameRoot -FunctionsOnly

# ---------------------------------------------------------------- the game's part

function Get-OurRules {
    # $null: Windows doesn't let this user look.
    if (-not (Get-Command Get-NetFirewallRule -ErrorAction SilentlyContinue)) { return , @() }
    try { return , @(Get-NetFirewallRule -PolicyStore PersistentStore -ErrorAction Stop | Where-Object { [string]$_.Group -eq (Get-FirewallGroup) }) } catch { return $null }
}

function Undo-Game {
    # The lines to show. One that begins with "NOT" is something that is left.
    param([string]$Game)
    try {
        $rules = Get-OurRules
        if ($null -eq $rules) { 'NOT done: the firewall''s rules: Windows didn''t show them' }
        elseif ($rules.Count) {
            $rules | Remove-NetFirewallRule
            "$($rules.Count) rules are out of Windows' firewall"
        } else { 'Nothing to do: the firewall''s rules' }
    } catch { "NOT done: the firewall's rules: $($_.Exception.Message)" }
    if (-not $Game) { return }
    $answer = Invoke-HiddenProgram -FilePath (Get-LauncherPython -PackageRoot $packageRoot) -WorkingDirectory $packageRoot -TimeoutSeconds 900 `
        -Arguments (@('-I', '-B', '-X', 'utf8', [IO.Path]::Combine($packageRoot, 'src', 'remove_changes.py'), $Game) + @('--keep-others' | Where-Object { $KeepRevival }))
    $lines = @($answer.Output -split '\r?\n' | Where-Object { $_.Trim() })
    $lines
    if ($answer.ExitCode -ne 0 -and -not @($lines | Where-Object { $_.StartsWith('NOT') }).Count) { "NOT done: the game's files: $(Get-LastLine $answer.Error)" }
}

if ($GamePart) {
    $lines = @()
    try { $lines = @(Undo-Game $GameRoot) } catch { $lines += "NOT done: $($_.Exception.Message)" }
    [IO.File]::WriteAllLines($GamePart, [string[]]$lines)
    exit 0
}

# ---------------------------------------------------------------- this user's part

function Find-PreparedGame {
    # Where the launcher last played from; $null: nothing is known.
    param([string]$Data)
    $places = @()
    if ($GameRoot) { $places += $GameRoot }
    else {
        try { $places += [string]([IO.File]::ReadAllText([IO.Path]::Combine($Data, 'PlayerClient', 'start', 'current.json')) | ConvertFrom-Json).game } catch { $places += @() }
        foreach ($path in Get-ShortcutPaths) {
            if (-not (Test-Path -LiteralPath $path)) { continue }
            $found = [regex]::Match([string](New-Object -ComObject WScript.Shell).CreateShortcut($path).Arguments, '-GameRoot "([^"]+)"')
            if ($found.Success) { $places += $found.Groups[1].Value }
        }
        $steam = foreach ($place in @(@('HKCU:\Software\Valve\Steam', 'SteamPath'), @('HKLM:\SOFTWARE\WOW6432Node\Valve\Steam', 'InstallPath'))) {
            try { (Get-ItemProperty -LiteralPath $place[0] -ErrorAction Stop).($place[1]) } catch { continue }
        }
        foreach ($root in @($steam | Where-Object { $_ })) {
            $libraries = @($root.Replace('/', '\'))
            try { $libraries += [regex]::Matches([IO.File]::ReadAllText([IO.Path]::Combine($root, 'steamapps', 'libraryfolders.vdf')), '"path"\s+"([^"]+)"') | ForEach-Object { $_.Groups[1].Value.Replace('\\', '\') } } catch { $libraries += @() }
            foreach ($library in $libraries) {
                try { $places += @(Get-ChildItem -LiteralPath ([IO.Path]::Combine($library, 'steamapps', 'common')) -Directory -ErrorAction Stop | ForEach-Object { $_.FullName }) } catch { continue }
            }
        }
    }
    foreach ($place in $places) {
        if (-not $place) { continue }
        try { if (Test-Path -LiteralPath (Join-Path $place 'ironsight.exe') -PathType Leaf) { return (Assert-GameFolder $place) } } catch { if ($GameRoot) { throw } }
    }
    if ($GameRoot) { throw "ironsight.exe is not in $GameRoot." }
    return $null
}

function Test-RevivalInstalled {
    # The Ironsight Revival's launcher keeps large downloads in the game's data folder. It needs them again.
    return [bool]@(Get-ChildItem -LiteralPath ([IO.Path]::Combine($env:LOCALAPPDATA, 'Ironsight', 'PlayerClient', 'releases')) -Directory -ErrorAction SilentlyContinue).Count
}

function Get-ShortcutPaths {
    foreach ($folder in 'DesktopDirectory', 'Programs') { Join-Path ([Environment]::GetFolderPath($folder)) ($product.shortcut + '.lnk') }
}

function Remove-Shortcuts {
    param([string]$Data)
    $shell = New-Object -ComObject WScript.Shell
    $gone = 0
    foreach ($path in Get-ShortcutPaths) {
        if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { continue }
        $link = $shell.CreateShortcut($path)
        if (-not ([string]$link.TargetPath).StartsWith($Data + '\', [StringComparison]::OrdinalIgnoreCase)) { "Left alone: $path starts something else"; continue }
        try { Remove-Item -LiteralPath $path -Force; $gone++ } catch { "NOT done: $path" }
    }
    if ($gone) { "$gone shortcuts are gone. If you pinned the launcher to the taskbar, unpin it there." }
}

function Get-OurPrograms {
    # Programs that still run from the launcher's folder or from this one: the relays, the server.
    param([string]$Data)
    $roots = @(($Data + '\'), ($packageRoot + '\'))
    foreach ($process in Get-Process) {
        $path = $null
        try { $path = $process.Path } catch { $path = $null }
        if ($path -and $process.Id -ne $PID -and @($roots | Where-Object { $path.StartsWith($_, [StringComparison]::OrdinalIgnoreCase) }).Count) { $process }
    }
}

function Remove-Folder {
    param([string]$Path)
    if (-not (Test-Path -LiteralPath $Path)) { return }
    if (Test-IsLink (Get-Item -LiteralPath $Path -Force)) { return "NOT done: $Path is a link. Delete it by hand." }
    try { Remove-Item -LiteralPath $Path -Recurse -Force } catch { return "NOT done: $Path is still in use. Restart the PC and delete it by hand." }
}

function Read-YesNo {
    param([string]$Question)
    while ($true) {
        $said = (Read-Host "$Question (Y or N)").Trim()
        if ($said -match '^(y|yes)$') { return $true }
        if ($said -match '^(n|no)$') { return $false }
    }
}

$left = 1
try {
    $product = Get-LauncherProduct -PackageRoot $packageRoot
    $data = (Get-LauncherDataRoot $product).TrimEnd('\')
    if ($packageRoot.StartsWith($data + '\', [StringComparison]::OrdinalIgnoreCase)) { throw 'Start "Remove Ironsight.cmd" in the folder you unpacked the ZIP to, not in the installed launcher. If that folder is gone, unpack the ZIP again.' }
    if (@(Get-RunningGame).Count) { throw 'Ironsight is still running. Close it, then start this again.' }
    if (@(Get-OurPrograms $data).Count) { throw 'The launcher or its server is still running. Close their windows, wait half a minute, then start this again.' }
    $game = Find-PreparedGame $data
    $KeepRevival = Test-RevivalInstalled

    Write-Host "This takes $($product.name) off this PC."
    if ($game) { Write-Host "The game stays, and gets its own files back: $game" }
    else { Write-Host 'The game was not found: only the firewall''s rules, the shortcuts and the launcher''s folder are done. If the game is still installed, close this and start  "Remove Ironsight.cmd" "<the game''s folder>"  in a command prompt.' }
    if (-not $Yes -and -not (Read-YesNo 'Go on?')) { Write-Host 'Nothing was changed.'; exit 0 }

    $lines = @()
    $rules = Get-OurRules
    $needs = $null -eq $rules -or $rules.Count -gt 0
    if ($game -and -not $needs) { foreach ($folder in $game, (Join-Path $game 'data'), (Join-Path $game 'ini')) { if ((Test-Path -LiteralPath $folder) -and -not (Test-CanWrite $folder)) { $needs = $true } } }
    if (-not $needs -and -not (Test-IsElevated)) { $lines += @(Undo-Game $game) }
    else {
        Write-Host 'Windows now asks for an administrator''s approval.'
        $result = Join-Path ([IO.Path]::GetTempPath()) ('ironsight-remove-' + [guid]::NewGuid().ToString('N') + '.txt')
        try {
            $code = Invoke-AsAdministrator -PackageRoot $packageRoot -What Remove -GameRoot $game -ResultPath $result -KeepRevival:$KeepRevival
            if ($null -eq $code) { throw 'Without an administrator''s approval nothing can be undone. Nothing was changed.' }
            if ($code -eq 5) { throw 'This launcher''s files are not complete. Nothing was changed. Extract the ZIP again into a new folder and start "Remove Ironsight.cmd" there.' }
            if (Test-Path -LiteralPath $result) { $lines += @([IO.File]::ReadAllLines($result) | Where-Object { $_ }) }
            if (-not $lines.Count) { $lines += 'The part for the game ended without an answer. Restart the PC, then start this again.' }
            if ($code -ne 0) { throw ($lines -join ' ') }                    # it didn't begin: the launcher stays too
        } finally { Remove-Item -LiteralPath $result -Force -ErrorAction SilentlyContinue }
    }
    $lines | ForEach-Object { Write-Host "  $_" }
    if ($game -and @(Get-ChildItem -LiteralPath (Join-Path $game 'ini') -Filter "My settings * before $($product.shortcut)*.ini" -File -ErrorAction SilentlyContinue).Count) {
        Write-Host "  Your keys and settings stay as they are now. The copy from before is in $(Join-Path $game 'ini'): ""My settings ... before $($product.shortcut)"""
    }

    # Only now, with the game's part done or named: the launcher itself.
    $own = @(Remove-Shortcuts $data)
    $delete = $Accounts -eq 'Delete'
    $kept = @(Get-ChildItem -LiteralPath $data -Directory -Force -ErrorAction SilentlyContinue | Where-Object { $_.Name -eq 'OwnServer' -or $_.Name -like 'AccountLaunch*' })
    if ($Accounts -eq 'Ask' -and $kept.Count) {
        Write-Host ''
        Write-Host "$data also holds your sign-in$(if (@($kept | Where-Object { $_.Name -eq 'OwnServer' }).Count) { ', and the server that ran on this PC with ALL its accounts and progress' })."
        $delete = Read-YesNo 'Delete that too? It can''t be undone'
    }
    if ($delete -or -not $kept.Count) { $own += @(Remove-Folder $data) }
    else {
        foreach ($name in 'PlayerClient', 'RunEvidence') { $own += @(Remove-Folder (Join-Path $data $name)) }
        $own += "Kept: $data"
    }
    $own = @($own | Where-Object { $_ })
    $own | ForEach-Object { Write-Host "  $_" }

    $open = @(@($lines) + @($own) | Where-Object { $_.StartsWith('NOT') })
    Write-Host ''
    if ($open.Count) { Write-Host "$($open.Count) things are left, see NOT above. Steam puts the game's own files back: Properties, Installed Files, Verify." }
    else {
        $left = 0
        Write-Host 'Done. You can delete this folder too. To be sure of the game''s files, let Steam check them: Properties, Installed Files, Verify.'
    }
} catch {
    Write-Host $_.Exception.Message
    $left = 1
}
exit $left
