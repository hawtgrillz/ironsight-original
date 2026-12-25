# SPDX-License-Identifier: AGPL-3.0-only
# The game's own settings files before each start (Start-RetailLab.ps1 calls this): what the game needs to start at all is
# put back where it is gone. Of the options that another launcher for this game may have set, those that it left a mark of
# go back to the player's own. The player's options are not touched. Never fatal: the game keeps what it had.
[CmdletBinding()]
param(
  [Parameter(Mandatory = $true)][string]$GameRoot,
  [Parameter(Mandatory = $true)][string]$PackageRoot,
  [string]$Region
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$gameRoot = $GameRoot
$repoRoot = $PackageRoot

# Latin-1 keeps every byte of a file as it is
$iniEncoding = [Text.Encoding]::GetEncoding(28591)
$iniHead = [regex]'^\s*\[\s*([^\]]+?)\s*\]\s*$'
$iniEntry = [regex]'^\s*([^=]+?)\s*=\s*(.*?)\s*$'

function Get-IniLineValue {
  # the last value of Key in [Section], or nothing
  param(
    [Parameter(Mandatory = $true)][AllowEmptyCollection()][AllowEmptyString()][Collections.Generic.List[string]]$Lines,
    [Parameter(Mandatory = $true)][string]$Section,
    [Parameter(Mandatory = $true)][string]$Key
  )
  $here = $false
  $found = $null
  foreach ($line in $Lines) {
    $head = $iniHead.Match($line)
    if ($head.Success) { $here = $head.Groups[1].Value -ieq $Section; continue }
    if (!$here) { continue }
    $entry = $iniEntry.Match($line)
    if ($entry.Success -and $entry.Groups[1].Value -ieq $Key) { $found = $entry.Groups[2].Value }
  }
  return $found
}

function Set-IniLine {
  # exactly one line Key=Value in [Section]; a null Value takes them all out
  param(
    [Parameter(Mandatory = $true)][AllowEmptyCollection()][AllowEmptyString()][Collections.Generic.List[string]]$Lines,
    [Parameter(Mandatory = $true)][string]$Section,
    [Parameter(Mandatory = $true)][string]$Key,
    [AllowNull()][object]$Value
  )
  $here = $false
  $headAt = -1
  $at = [Collections.Generic.List[int]]::new()
  for ($n = 0; $n -lt $Lines.Count; $n++) {
    $head = $iniHead.Match($Lines[$n])
    if ($head.Success) {
      $here = $head.Groups[1].Value -ieq $Section
      if ($here -and $headAt -lt 0) { $headAt = $n }
      continue
    }
    if (!$here) { continue }
    $entry = $iniEntry.Match($Lines[$n])
    if ($entry.Success -and $entry.Groups[1].Value -ieq $Key) { $at.Add($n) }
  }
  for ($k = $at.Count - 1; $k -ge $(if ($null -eq $Value) { 0 } else { 1 }); $k--) { $Lines.RemoveAt($at[$k]) }
  if ($null -eq $Value) { return }
  $text = $Key + '=' + [string]$Value
  if ($at.Count -gt 0) { $Lines[$at[0]] = $text }
  elseif ($headAt -ge 0) { $Lines.Insert($headAt + 1, $text) }
  else {
    $Lines.Add('[' + $Section + ']')
    $Lines.Add($text)
  }
}

function Edit-Ini {
  # Change gets the lines of the file; written only if something is different then
  param([Parameter(Mandatory = $true)][string]$Path, [Parameter(Mandatory = $true)][scriptblock]$Change)
  try {
    if (!(Test-Path -LiteralPath $Path -PathType Leaf)) { return }
    $lines = [Collections.Generic.List[string]]::new([string[]][IO.File]::ReadAllLines($Path, $iniEncoding))
    $before = $lines.ToArray() -join "`n"
    $null = & $Change $lines
    if (($lines.ToArray() -join "`n") -cne $before) { [IO.File]::WriteAllLines($Path, $lines.ToArray(), $iniEncoding) }
  }
  catch {
    # Start-RetailLab.ps1 checks what the start needs
  }
}

$configIni = Join-Path $gameRoot 'config.ini'
$localIni = Join-Path $gameRoot 'ini\ironsight_local.ini'

# The game clears [login] id when it ends after losing the server; the next start would stop then.
# [client] sync_time goes out if another launcher set it (revival_sync=1 is its mark); one the player set stays.
Edit-Ini $configIni {
  param($lines)
  Set-IniLine -Lines $lines -Section 'login' -Key 'id' -Value 'local'
  if ((Get-IniLineValue -Lines $lines -Section 'client' -Key 'revival_sync') -eq '1') {
    Set-IniLine -Lines $lines -Section 'client' -Key 'sync_time' -Value $null
    Set-IniLine -Lines $lines -Section 'client' -Key 'revival_sync' -Value $null
  }
}

# Another launcher's lowest graphics: the player's own values wait in ironsight_local.potato.json, and go back in.
$keptOptions = [IO.Path]::ChangeExtension($localIni, '.potato.json')
if (Test-Path -LiteralPath $keptOptions -PathType Leaf) {
  try {
    $keptValues = [IO.File]::ReadAllText($keptOptions, $iniEncoding) | ConvertFrom-Json
    $optionLines = [Collections.Generic.List[string]]::new([string[]][IO.File]::ReadAllLines($localIni, $iniEncoding))
    foreach ($kept in $keptValues) {
      if ([string]$kept.Section -and [string]$kept.Key) {
        Set-IniLine -Lines $optionLines -Section ([string]$kept.Section) -Key ([string]$kept.Key) -Value $kept.Value
      }
    }
    [IO.File]::WriteAllLines($localIni, $optionLines.ToArray(), $iniEncoding)
    Remove-Item -LiteralPath $keptOptions -Force
  }
  catch {
    # the game still starts with the settings it had
  }
}

Edit-Ini $localIni {
  param($lines)
  # The game's default language is Korean, and this version has no Korean texts: English, unless the player picked another.
  $language = Get-IniLineValue -Lines $lines -Section 'Core' -Key 'localization'
  if (!$language -or $language -ieq 'kor') { Set-IniLine -Lines $lines -Section 'Core' -Key 'localization' -Value 'eng' }
  # the game writes its own graphics options here; without this one the start stops
  Set-IniLine -Lines $lines -Section 'Renderer' -Key 'decal_quality' -Value 'extra'
  # the sign-in server: the launcher's relay on this PC
  Set-IniLine -Lines $lines -Section 'network' -Key 'port' -Value '443'
  Set-IniLine -Lines $lines -Section 'network' -Key 'ip' -Value '127.0.0.1'
}

# Menus that an older launcher changed all at once: the game's own back.
$uiArchive = Join-Path $gameRoot 'data\ui.wpg'
if ((Test-Path -LiteralPath $uiArchive -PathType Leaf) -and
    (Test-Path -LiteralPath ($uiArchive + '.reskin') -PathType Leaf)) {
  try {
    $null = & (Join-Path $repoRoot 'runtime\python.exe') -I -B (Join-Path $repoRoot 'src\ui_restore.py') $uiArchive 2>&1
  }
  catch {
    # the game then keeps the look it had
  }
}
