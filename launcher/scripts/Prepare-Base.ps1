# SPDX-License-Identifier: AGPL-3.0-only
# The first part of preparing an installed game for this launcher. Prepare-IronsightGame.ps1 dot-sources it and goes on
# with its own part. Windows PowerShell 5.1 and PowerShell 7.
#
# What it changes in the game's folder, and what it keeps of the player's:
#   EOSSDK-Win64-Shipping.dll   the launcher's; the game's own stays as ....dll.orig
#   d3d9.dll                    taken away; one we don't know is only renamed (....unrecognized-<time>.disabled)
#   config.ini, ini\*.ini       a few settings; the files as they were stay as ....pre-ironsight-player
#                               client\product.json "settings_copy": also a copy of the player's keys and options (Save-SettingsCopy)
# And four rules in Windows' firewall: the game talks to the launcher on this PC, and to nobody else.
#
# The caller has set $expectedExeHash, $expectedPatchedExeHash, $priorPatchedExeHashes, $expectedProxyHash and
# $priorReviewedProxyHashes. Afterwards $packageRoot, $labRoot, $labExe and $labExeHash are there for it. Every problem is
# a thrown error; one that begins with "NEEDS-ADMIN: " means: nothing was changed, try again as an administrator.
# -FunctionsOnly defines the functions and does nothing (Start-RetailLab.ps1 uses some of them).
param(
    [string]$PackageRoot,
    [string]$GameRoot,
    [string]$ResultPath,
    [switch]$NoAdmin,
    [switch]$FunctionsOnly
)

Set-StrictMode -Version 3.0
$ErrorActionPreference = 'Stop'

function Assert-Hash {
    param([string]$Path, [string]$Expected, [string]$Description)
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { throw "$Description is missing: $Path" }
    if ((Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash -ne $Expected) { throw "$Description does not match the one this launcher expects: $Path" }
}

function Move-Aside {
    # A file that is in the way and isn't ours: it keeps its content under a name that no program looks for.
    param([string]$Path)
    $random = [guid]::NewGuid().ToString('N').Substring(0, 8)
    $name = '{0}.unrecognized-{1}-{2}.disabled' -f (Split-Path -Leaf $Path), (Get-Date -Format 'yyyyMMdd-HHmmss'), $random
    Rename-Item -LiteralPath $Path -NewName $name -Force
    Write-Output "Renamed a file this launcher doesn't know: $name"
}

# ---------------------------------------------------------------- the two libraries

function Install-EosLibrary {
    param([Parameter(Mandatory)][string]$GameRoot, [Parameter(Mandatory)][string]$Source)
    $original = 'B0591A96E7DAA4A1031FFF1FC1FF4332285E1D38D9676C33AB32D9DA2FF8F765'
    $active = Join-Path $GameRoot 'EOSSDK-Win64-Shipping.dll'
    $kept = "$active.orig"
    Assert-Hash -Path $Source -Expected $expectedProxyHash -Description 'The launcher''s EOS library'
    if (-not (Test-Path -LiteralPath $kept)) {
        Assert-Hash -Path $active -Expected $original -Description 'The game''s own EOS library'
        Rename-Item -LiteralPath $active -NewName (Split-Path -Leaf $kept)
    }
    Assert-Hash -Path $kept -Expected $original -Description 'The kept copy of the game''s own EOS library'
    if (Test-Path -LiteralPath $active) {
        $found = (Get-FileHash -LiteralPath $active -Algorithm SHA256).Hash
        if ($found -eq $expectedProxyHash) { return }
        if ((@($priorReviewedProxyHashes) + $original) -notcontains $found) { Move-Aside $active }
    }
    $new = "$active.new"
    Copy-Item -LiteralPath $Source -Destination $new -Force
    Move-Item -LiteralPath $new -Destination $active -Force
    Assert-Hash -Path $active -Expected $expectedProxyHash -Description 'The installed EOS library'
    Assert-Hash -Path $kept -Expected $original -Description 'The kept copy of the game''s own EOS library'
}

function Clear-D3d9 {
    # Old launchers put a d3d9.dll beside the game. The game would load any file of that name.
    param([Parameter(Mandatory)][string]$GameRoot)
    $ours = '5B208E336E9DAD2B735385E71BA0288602489915A0611F2E3C3474466C1891CF'
    $path = Join-Path $GameRoot 'd3d9.dll'
    if (Test-Path -LiteralPath $path) {
        $isFile = Test-Path -LiteralPath $path -PathType Leaf
        if ($isFile -and (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash -eq $ours) { Remove-Item -LiteralPath $path -Force } else { Move-Aside $path }
    }
    $old = "$path.instrumentation-disabled"
    if ((Test-Path -LiteralPath $old -PathType Leaf) -and (Get-FileHash -LiteralPath $old -Algorithm SHA256).Hash -eq $ours) { Remove-Item -LiteralPath $old -Force }
    if (Test-Path -LiteralPath $path) { throw "d3d9.dll is still in the game's folder: $path" }
}

# ---------------------------------------------------------------- settings files
# A file is kept as a list of lines with their own line ends, and byte for byte what it was where nothing changes.

function Read-IniFile {
    param([string]$Path)
    $encoding = [Text.Encoding]::GetEncoding(28591)              # every byte one letter, whatever language it is in
    $text = ''
    if (Test-Path -LiteralPath $Path) {
        $bytes = [IO.File]::ReadAllBytes($Path)
        if ($bytes.Length -ge 2 -and $bytes[0] -eq 0xFF -and $bytes[1] -eq 0xFE) { $encoding = New-Object Text.UnicodeEncoding $false, $false }
        $text = $encoding.GetString($bytes)
    }
    $end = "`r`n"
    if ($text.Contains("`n") -and -not $text.Contains("`r`n")) { $end = "`n" }
    $lines = New-Object Collections.Generic.List[string]
    foreach ($line in [regex]::Matches($text, '[^\n]*\n|[^\n]+$')) { $lines.Add($line.Value) }
    return [pscustomobject]@{ Path = $Path; Before = $text; Lines = $lines; End = $end; Encoding = $encoding }
}

function Find-IniKeys {
    # The numbers of the lines that set a key in a section, wherever that section stands. $Key is a pattern.
    param($File, [string]$Section, [string]$Key)
    $inside = $false
    for ($n = 0; $n -lt $File.Lines.Count; $n++) {
        $line = $File.Lines[$n].TrimStart([char]0xFEFF)
        if ($n -eq 0) { $line = $line -replace '^\xEF\xBB\xBF', '' }
        if ($line -match '^\s*\[([^\]]*)\]') { $inside = $Matches[1].Trim() -ieq $Section; continue }
        if ($inside -and $line -match "^\s*(?:$Key)\s*=") { $n }
    }
}

function Get-IniValue {
    param([string]$Line)
    return $Line.Substring($Line.IndexOf('=') + 1).Trim()
}

function Get-LineEnd {
    param([string]$Line)
    return [regex]::Match($Line, '\r*\n?$').Value
}

function Set-IniValue {
    # The key stands exactly once in the section, with this value.
    param($File, [string]$Section, [string]$Key, [string]$Value)
    $found = @(Find-IniKeys $File $Section ([regex]::Escape($Key)))
    if ($found.Count) {
        for ($n = $found.Count - 1; $n -ge 1; $n--) { $File.Lines.RemoveAt($found[$n]) }
        $line = $File.Lines[$found[0]]
        if ((Get-IniValue $line) -cne $Value) { $File.Lines[$found[0]] = "$Key=$Value" + (Get-LineEnd $line) }
        return
    }
    $at = -1
    for ($n = 0; $n -lt $File.Lines.Count; $n++) {
        if ($File.Lines[$n] -match '^(?:\xEF\xBB\xBF|\uFEFF)?\s*\[([^\]]*)\]' -and $Matches[1].Trim() -ieq $Section) { $at = $n; break }
    }
    if ($at -lt 0) {
        Add-LastLineEnd $File
        $File.Lines.Add("[$Section]" + $File.End)
        $File.Lines.Add("$Key=$Value" + $File.End)
        return
    }
    $last = $at                                                   # after the section's last line that isn't empty
    for ($n = $at + 1; $n -lt $File.Lines.Count -and $File.Lines[$n] -notmatch '^\s*\['; $n++) { if ($File.Lines[$n].Trim()) { $last = $n } }
    if ($last -eq $File.Lines.Count - 1) { Add-LastLineEnd $File }
    $File.Lines.Insert($last + 1, "$Key=$Value" + $File.End)
}

function Add-LastLineEnd {
    param($File)
    $last = $File.Lines.Count - 1
    if ($last -ge 0 -and -not $File.Lines[$last].EndsWith("`n")) { $File.Lines[$last] += $File.End }
}

function Set-IniUrls {
    # Every address in the section becomes this one. Returns how many there are.
    param($File, [string]$Section, [string]$Value)
    $found = @(Find-IniKeys $File $Section 'url[^=\s]*')
    foreach ($n in $found) {
        $line = $File.Lines[$n]
        if ((Get-IniValue $line) -cne $Value) { $File.Lines[$n] = $line.Substring(0, $line.IndexOf('=') + 1) + $Value + (Get-LineEnd $line) }
    }
    return $found.Count
}

function Save-IniFile {
    # Only if something changed. The file as the player had it is kept once.
    param($File)
    $text = -join $File.Lines
    if ($text -ceq $File.Before) { return }
    if (Test-Path -LiteralPath $File.Path) {
        $kept = "$($File.Path).pre-ironsight-player"
        if (-not (Test-Path -LiteralPath $kept)) { Copy-Item -LiteralPath $File.Path -Destination $kept }
        $item = Get-Item -LiteralPath $File.Path -Force
        if ($item.IsReadOnly) { $item.IsReadOnly = $false }
    }
    [IO.File]::WriteAllBytes("$($File.Path).new", $File.Encoding.GetBytes($text))
    Move-Item -LiteralPath "$($File.Path).new" -Destination $File.Path -Force
}

function Save-SettingsCopy {
    # ini\ironsight_local.ini holds the player's keys, mouse, picture and sound. A copy of it as it was before this launcher
    # had the game, for the player: "ini\My settings <day> before <launcher>.ini". It has the few lines that every launcher
    # sets already, so it can simply be put back. No copy if the newest one is the same; none is ever written over or deleted.
    param($File, [string]$Launcher)
    if (-not $File.Before) { return }
    try {
        $folder = Split-Path -Parent $File.Path
        $text = -join $File.Lines
        $newest = Get-ChildItem -LiteralPath $folder -Filter "My settings * before $Launcher*.ini" -File | Sort-Object LastWriteTimeUtc | Select-Object -Last 1
        if ($newest -and $File.Encoding.GetString([IO.File]::ReadAllBytes($newest.FullName)) -ceq $text) { return }
        $name = "My settings $(Get-Date -Format 'yyyy-MM-dd') before $Launcher"
        $path = Join-Path $folder "$name.ini"
        for ($n = 2; Test-Path -LiteralPath $path; $n++) { $path = Join-Path $folder "$name ($n).ini" }
        [IO.File]::WriteAllBytes($path, $File.Encoding.GetBytes($text))
    } catch { Write-Warning "No copy of the settings: $($_.Exception.Message)" }
}

function Update-GameSettings {
    # -CopyFor: this launcher takes the game over from another one, or for the first time.
    param([Parameter(Mandatory)][string]$GameRoot, [string]$CopyFor)
    $folder = Join-Path $GameRoot 'ini'
    $main = Join-Path $folder 'ironsight.ini'
    if (-not (Test-Path -LiteralPath $main -PathType Leaf)) { throw "The game's settings file is missing: $main. Let Steam check the game's files, then install again." }
    $config = Read-IniFile (Join-Path $GameRoot 'config.ini')
    $files = @((Read-IniFile $main), (Read-IniFile (Join-Path $folder 'ironsight_local.ini')))
    $local = $files[1]
    Set-IniValue $config 'login' 'id' 'local'
    # The game's own reports, voice and advertising went to servers that are gone; port 9 of this PC answers nobody.
    $places = [ordered]@{ crash = 'disabled-crash-report'; vivox = 'disabled-voice-service'; bannerlink = 'disabled-banner' }
    foreach ($section in $places.Keys) {
        $count = 0
        foreach ($file in $files) { $count += Set-IniUrls $file $section "http://127.0.0.1:9/$($places[$section])" }
        if (-not $count -and $section -ne 'bannerlink') { throw "The game's settings have no address in [$section]. Let Steam check the game's files, then install again." }
    }
    Set-IniValue $local 'Renderer' 'decal_quality' 'extra'
    Set-IniValue $local 'network' 'ip' '127.0.0.1'                # where the game signs in: the launcher's relay
    Set-IniValue $local 'network' 'port' '443'
    if ($CopyFor) { Save-SettingsCopy $local $CopyFor }
    foreach ($file in @($config) + $files) { Save-IniFile $file }
}

# ---------------------------------------------------------------- the firewall

function Get-FirewallGroup { return 'Ironsight - First Launch Containment' }

function Get-FirewallPlan {
    # Everything but 127.0.0.1 for the game, everything for the two programs beside it. No addresses: any.
    param([string]$GameRoot)
    $game = Join-Path $GameRoot 'ironsight.exe'
    [pscustomobject]@{ Name = 'Ironsight-Game-Block-IPv4-NonLoopback'; Program = $game; Remote = @('0.0.0.1-127.0.0.0', '127.0.0.2-255.255.255.254') }
    [pscustomobject]@{ Name = 'Ironsight-Game-Block-IPv6-NonLoopback'; Program = $game; Remote = @('::2-feff:ffff:ffff:ffff:ffff:ffff:ffff:ffff') }
    [pscustomobject]@{ Name = 'Ironsight-CrashSender-Block-All'; Program = (Join-Path $GameRoot 'crashsender1400.exe'); Remote = @() }
    [pscustomobject]@{ Name = 'Ironsight-Launcher-Block-All'; Program = (Join-Path $GameRoot 'launcher.exe'); Remote = @() }
}

function Test-FirewallRunning {
    $service = Get-Service -Name 'MpsSvc' -ErrorAction SilentlyContinue
    return [bool]($service -and [string]$service.Status -eq 'Running')
}

function ConvertTo-PlainRange {
    # "0.0.0.1-127.0.0.0" in one spelling, whichever way Windows gives it back.
    param([string]$Range)
    $ends = foreach ($part in $Range -split '-', 2) {
        $address = $null
        if ([Net.IPAddress]::TryParse($part.Trim(), [ref]$address)) { $address.ToString() } else { $part.Trim().ToLowerInvariant() }
    }
    return ($ends -join '-')
}

function Test-SameRule {
    param($Wanted, [string]$Program, [string[]]$Remote)
    $any = @('any', '*', '')
    $found = @($Remote | Where-Object { $_ -and $any -notcontains $_ } | ForEach-Object { ConvertTo-PlainRange $_ } | Sort-Object)
    $right = @($Wanted.Remote | ForEach-Object { ConvertTo-PlainRange $_ } | Sort-Object)
    return ([Environment]::ExpandEnvironmentVariables($Program) -ieq $Wanted.Program -and ($found -join ' ') -ieq ($right -join ' '))
}

function Test-FirewallRules {
    # True if the group has exactly the rules of the plan. An error if Windows doesn't let this user look.
    param([Parameter(Mandatory)][string]$GameRoot)
    $plan = @(Get-FirewallPlan $GameRoot)
    $rules = @(Get-NetFirewallRule -PolicyStore PersistentStore -ErrorAction Stop | Where-Object { [string]$_.Group -eq (Get-FirewallGroup) })
    if ($rules.Count -ne $plan.Count) { return $false }
    foreach ($wanted in $plan) {
        $rule = @($rules | Where-Object { $_.Name -eq $wanted.Name })
        if ($rule.Count -ne 1) { return $false }
        $rule = $rule[0]
        if ([string]$rule.Direction -ne 'Outbound' -or [string]$rule.Action -ne 'Block' -or [string]$rule.Enabled -ne 'True' -or [string]$rule.Profile -ne 'Any') { return $false }
        $ports = $rule | Get-NetFirewallPortFilter
        if ([string]$ports.Protocol -ne 'Any' -or [string]$ports.LocalPort -ne 'Any' -or [string]$ports.RemotePort -ne 'Any') { return $false }
        $addresses = $rule | Get-NetFirewallAddressFilter
        if ([string]$addresses.LocalAddress -ne 'Any') { return $false }
        if (-not (Test-SameRule $wanted ([string]($rule | Get-NetFirewallApplicationFilter).Program) @($addresses.RemoteAddress))) { return $false }
    }
    return $true
}

function Set-FirewallRules {
    param([Parameter(Mandatory)][string]$GameRoot)
    if (-not (Test-FirewallRunning)) {
        Write-Output 'Windows'' firewall is switched off on this PC: no rules were made.'
        return
    }
    if (Test-FirewallRules -GameRoot $GameRoot) { return }
    $group = Get-FirewallGroup
    Get-NetFirewallRule -PolicyStore PersistentStore | Where-Object { [string]$_.Group -eq $group } | Remove-NetFirewallRule
    foreach ($rule in @(Get-FirewallPlan $GameRoot)) {
        $more = @{}
        if ($rule.Remote.Count) { $more.RemoteAddress = $rule.Remote }
        [void](New-NetFirewallRule -PolicyStore PersistentStore -Name $rule.Name -DisplayName $rule.Name -Group $group -Direction Outbound -Action Block `
                -Enabled True -Profile Any -Program $rule.Program @more)
    }
    if (-not (Test-FirewallRules -GameRoot $GameRoot)) { throw 'Windows did not take the firewall rules for the game.' }
}

# ---------------------------------------------------------------- rights

function Test-IsAdministrator {
    $me = New-Object Security.Principal.WindowsPrincipal ([Security.Principal.WindowsIdentity]::GetCurrent())
    return $me.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

function Test-CanWrite {
    param([string]$Folder)
    $path = Join-Path $Folder ('.ironsight-write-test-' + [guid]::NewGuid().ToString('N'))
    try {
        [IO.File]::WriteAllText($path, 'test')
        [IO.File]::Delete($path)
        return $true
    } catch {
        return $false
    }
}

function Test-NeedsAdministrator {
    param([string]$GameRoot)
    foreach ($folder in @($GameRoot, (Join-Path $GameRoot 'data'))) {
        if ((Test-Path -LiteralPath $folder -PathType Container) -and -not (Test-CanWrite $folder)) { return $true }
    }
    if (-not (Test-FirewallRunning)) { return $false }
    try { return -not (Test-FirewallRules -GameRoot $GameRoot) } catch { return $true }
}

if ($FunctionsOnly) { return }

# ---------------------------------------------------------------- the steps

Import-Module (Join-Path $PSScriptRoot 'IronsightCommon.psm1')
$packageRoot = [IO.Path]::GetFullPath($PackageRoot)
$labRoot = Assert-GameFolder $GameRoot
if ($NoAdmin) {
    if (Test-NeedsAdministrator -GameRoot $labRoot) { throw 'NEEDS-ADMIN: the game''s folder or Windows'' firewall can only be changed by an administrator.' }
} elseif (-not (Test-IsAdministrator)) {
    throw 'Preparing the game needs an administrator''s approval.'
}
if (@(Get-RunningGame).Count) { throw 'Close Ironsight and its launcher before installing.' }

$labExe = Join-Path $labRoot 'ironsight.exe'
if (-not (Test-Path -LiteralPath $labExe -PathType Leaf)) { throw "ironsight.exe is not in the game's folder: $labRoot" }
$labExeHash = Get-Sha256 $labExe
if ((@($expectedExeHash, $expectedPatchedExeHash) + @($priorPatchedExeHashes)) -notcontains $labExeHash) {
    $own = "$labExe.retail"
    if (-not (Test-Path -LiteralPath $own -PathType Leaf) -or (Get-Sha256 $own) -ne $expectedExeHash) {
        throw 'This ironsight.exe is of a version this launcher doesn''t know. Let Steam check the game''s files, then install again.'
    }
}

Install-EosLibrary -GameRoot $labRoot -Source (Join-Path (Join-Path $packageRoot 'patch') 'EOSSDK-Win64-Shipping.dll')
Clear-D3d9 -GameRoot $labRoot
$product = Get-LauncherProduct -PackageRoot $packageRoot
$copyFor = ''
if ($product.PSObject.Properties['settings_copy'] -and $product.settings_copy -and $labExeHash -ne $expectedPatchedExeHash) { $copyFor = $product.shortcut }
Update-GameSettings -GameRoot $labRoot -CopyFor $copyFor
Set-FirewallRules -GameRoot $labRoot
