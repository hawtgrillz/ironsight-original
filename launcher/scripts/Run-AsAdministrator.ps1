# SPDX-License-Identifier: AGPL-3.0-only
# The part of installing and removing that needs an administrator. Get-AdministratorCommand in IronsightCommon.psm1 starts it, as
# a copy in a new folder under ProgramData that only administrators can change, and deletes that folder afterwards.
# Windows PowerShell 5.1.
#
# The launcher's own folder can be changed by every program of its user. So nothing runs from there with an administrator's
# rights: every file it needs is read once, compared with the list of files, and written into the protected folder. The list
# itself has to have the SHA-256 that stood on the command line. Only when all of them are right does anything begin.
#
#   -What Prepare: Prepare-IronsightGame.ps1    -What Remove: the game's part of Remove-Ironsight.ps1
# ResultPath: a new file with what those two say. It must not exist yet. Exit 0 done, 1 not.
param(
    [Parameter(Mandatory)][string]$Source,
    [Parameter(Mandatory)][string]$Manifest,
    [Parameter(Mandatory)][ValidateSet('Prepare', 'Remove')][string]$What,
    [string]$GameRoot,
    [Parameter(Mandatory)][string]$ResultPath,
    [switch]$KeepRevival
)

Set-StrictMode -Version 3.0
$ErrorActionPreference = 'Stop'

$package = Join-Path $PSScriptRoot 'package'
$answer = Join-Path $PSScriptRoot 'answer.txt'
$before = (Get-Location).ProviderPath, [Environment]::CurrentDirectory

function Copy-CheckedFile {
    # Read once: what is compared is what is written.
    param([string]$Name, [string]$Hash)
    $from = Join-Path $Source $Name
    if (-not [IO.File]::Exists($from)) { throw "missing: $Name" }
    $bytes = [IO.File]::ReadAllBytes($from)
    $sha = [Security.Cryptography.SHA256]::Create()
    try { $found = [BitConverter]::ToString($sha.ComputeHash($bytes)).Replace('-', '') } finally { $sha.Dispose() }
    if ($found -ne $Hash) { throw "changed: $Name" }
    $to = Join-Path $package $Name
    [void][IO.Directory]::CreateDirectory((Split-Path -Parent $to))
    [IO.File]::WriteAllBytes($to, $bytes)
}

function Copy-Package {
    Copy-CheckedFile 'MANIFEST.sha256' $Manifest
    foreach ($line in [IO.File]::ReadAllLines((Join-Path $package 'MANIFEST.sha256'))) {
        if (-not $line.Trim() -or $line.StartsWith('#')) { continue }
        if ($line -notmatch '^([0-9A-Fa-f]{64}) \*(\S.*)$') { throw 'the list of files is damaged' }
        $hash, $name = $Matches[1], $Matches[2]
        if ($name -match '[\\:]' -or $name.StartsWith('/') -or @($name -split '/') -contains '..') { throw "a wrong path in the list of files: $name" }
        if ($name -match '^(client|patch|runtime|scripts|src)/') { Copy-CheckedFile $name $hash }
    }
}

function Assert-NoLinkInGame {
    # What is written into the game's folder has to land there.
    if (-not $GameRoot) { return }
    foreach ($folder in $GameRoot, (Join-Path $GameRoot 'data'), (Join-Path $GameRoot 'ini')) {
        if ((Test-Path -LiteralPath $folder) -and ((Get-Item -LiteralPath $folder -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw "This folder of the game is a link: $folder. Use the real folder." }
    }
}

function Save-Answer {
    param([string[]]$Lines)
    $bytes = (New-Object Text.UTF8Encoding $false).GetBytes(($Lines -join "`r`n") + "`r`n")
    $file = New-Object IO.FileStream $ResultPath, ([IO.FileMode]::CreateNew), ([IO.FileAccess]::Write)      # never over a file that is there
    try { $file.Write($bytes, 0, $bytes.Length) } finally { $file.Dispose() }
}

try {
    try { Copy-Package } catch { throw "This launcher's files are not complete ($($_.Exception.Message)). Nothing in the game was changed. Extract the ZIP again into a new folder, then start the same file there." }
    Assert-NoLinkInGame
    [Environment]::CurrentDirectory = $package
    Set-Location -LiteralPath $package
    if ($What -eq 'Prepare') {
        & ([IO.Path]::Combine($package, 'scripts', 'Prepare-IronsightGame.ps1')) -PackageRoot $package -GameRoot $GameRoot -ResultPath $answer
    } else {
        & ([IO.Path]::Combine($package, 'scripts', 'Remove-Ironsight.ps1')) -GameRoot $GameRoot -GamePart $answer -KeepRevival:$KeepRevival
    }
    $lines = @([IO.File]::ReadAllLines($answer))
    Save-Answer $lines
    if ($What -eq 'Prepare' -and $lines[0] -cne 'OK') { exit 1 }
    exit 0
} catch {
    if ($What -eq 'Remove') { Save-Answer @($_.Exception.Message) } else { Save-Answer @('ERROR', $_.Exception.Message) }
    exit 1
} finally {
    Set-Location -LiteralPath $before[0]                # (a folder somebody is in can't be deleted)
    [Environment]::CurrentDirectory = $before[1]
}
