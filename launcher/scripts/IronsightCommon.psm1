# SPDX-License-Identifier: AGPL-3.0-only
# What several of the launcher's scripts need: what this launcher is called, checks of folders and files, other programs.
# Windows PowerShell 5.1 and PowerShell 7.

Set-StrictMode -Version 3.0
$ErrorActionPreference = 'Stop'

$script:WhileWaiting = $null

# ---------------------------------------------------------------- this launcher

function Get-LauncherProduct {
    # client\product.json: everything in which one launcher differs from another.
    param([string]$PackageRoot = (Split-Path -Parent $PSScriptRoot))
    try {
        $path = Join-Path (Join-Path $PackageRoot 'client') 'product.json'
        $product = [IO.File]::ReadAllText($path) | ConvertFrom-Json
        foreach ($name in 'data_folder', 'name', 'shortcut', 'shortcut_text', 'icon', 'picture', 'small_title', 'second_title',
            'tagline', 'password_help', 'password_help_link') {
            if ($product.$name -isnot [string]) { throw $name }
        }
        foreach ($name in 'loopback_server', 'session_report', 'extra_options', 'updates') {
            if ($product.$name -isnot [bool]) { throw $name }
        }
        if ($product.schema_version -ne 1 -or $product.data_folder -cnotmatch '^[A-Za-z0-9]{1,40}$') { throw 'version or folder' }
        if (-not $product.name -or $product.shortcut -notmatch '^[^\\/:*?"<>|]{1,60}$') { throw 'name' }
        foreach ($pin in @($product.own_sign_in_certificates)) {
            if ($pin -notmatch '^[0-9A-Fa-f]{64}$') { throw 'certificates' }
        }
        foreach ($name in 'discord', 'how_to_join', 'report', 'status', 'updates', 'support') {
            if ($product.links.$name -isnot [string]) { throw "link $name" }
        }
        return $product
    } catch {
        throw "A part of this launcher is missing or damaged (client\product.json). Reinstall it: unpack the ZIP again and start Install Ironsight.cmd."
    }
}

function Get-LauncherDataRoot {
    param([Parameter(Mandatory)]$Product)
    if (-not $env:LOCALAPPDATA) { throw 'Windows did not say where this user''s programs keep their data (LOCALAPPDATA).' }
    return (Join-Path $env:LOCALAPPDATA $Product.data_folder)
}

# ---------------------------------------------------------------- folders and files

function Get-Sha256 {
    param([Parameter(Mandatory)][string]$Path)
    return (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToUpperInvariant()
}

function Test-IsLink {
    # A symbolic link or a junction. (Other marks of Windows, such as OneDrive's, are no links.)
    param([Parameter(Mandatory)]$Item)
    return [bool]($Item.PSObject.Properties['LinkType'] -and $Item.LinkType -in 'SymbolicLink', 'Junction')
}

function Assert-OrdinaryFile {
    param([Parameter(Mandatory)][string]$Path, [Parameter(Mandatory)][string]$Description)
    if ($Path.StartsWith('\\')) { throw "$Description must be on this PC." }
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { throw "$Description is missing." }
    if (Test-IsLink (Get-Item -LiteralPath $Path -Force)) { throw "$Description is a link, not a file." }
}

function Test-LocalFolderForm {
    # "C:\folder" or deeper. Not "C:\", "C:folder", "\\server\share", "\\?\C:\..." or a path with ".." in it.
    param([string]$Path)
    return ($Path -match '^[A-Za-z]:[\\/]+[^\\/:]' -and $Path.Substring(2) -notmatch '[:*?"<>|]' -and
        $Path -notmatch '(^|[\\/])\.{1,2}([\\/]|$)')
}

function Assert-GameFolder {
    # The full path of a folder the game can be in: a real folder on a drive that is built in.
    param([string]$Path)
    if (-not $Path -or -not (Test-LocalFolderForm $Path)) { throw 'The game''s folder must be a full path on this PC, such as D:\Games\Ironsight.' }
    $full = [IO.Path]::GetFullPath($Path).TrimEnd('\')
    $drive = New-Object IO.DriveInfo ($full.Substring(0, 1))
    if ($drive.DriveType -ne [IO.DriveType]::Fixed) { throw 'The game must be on a drive that is built into this PC, not on a network or a USB stick.' }
    if (-not $drive.IsReady) { throw "Drive $($full.Substring(0, 2)) is not ready." }
    if ((Join-Path $full 'EOSSDK-Win64-Shipping.dll').Length -ge 260) { throw 'The path of the game''s folder is too long for Windows. Move the game to a shorter one.' }
    if (-not (Test-Path -LiteralPath $full -PathType Container)) { throw "The game's folder does not exist: $full" }
    for ($at = $full; $at.Length -gt 3; $at = Split-Path -Parent $at) {
        if (Test-IsLink (Get-Item -LiteralPath $at -Force)) { throw "The path of the game's folder goes through a link: $at. Use the real folder." }
    }
    return $full
}

# ---------------------------------------------------------------- other programs

function Get-RunningGame {
    # The game's programs that run now. Other games have a launcher.exe too: only the one beside an ironsight.exe counts.
    param([switch]$GameOnly)
    $names = @('ironsight')
    if (-not $GameOnly) { $names += 'crashsender1400', 'launcher' }
    foreach ($process in @(Get-Process -Name $names -ErrorAction SilentlyContinue)) {
        if ($process.ProcessName -ieq 'launcher') {
            $path = $null
            try { $path = $process.Path } catch { $path = $null }
            if (-not $path -or -not (Test-Path -LiteralPath (Join-Path (Split-Path -Parent $path) 'ironsight.exe'))) { continue }
        }
        $process
    }
}

function ConvertTo-ArgumentLine {
    # A list of arguments as one line, so that a Windows program reads the same list out of it: quotes round what has
    # spaces or quotes, and backslashes doubled where a quote follows them.
    param([string[]]$Arguments)
    $parts = foreach ($argument in $Arguments) {
        if ($argument -and $argument -notmatch '[\s"]') { $argument; continue }
        $text = [regex]::Replace([string]$argument, '(\\*)"', '$1$1\"')
        '"' + [regex]::Replace($text, '(\\+)$', '$1$1') + '"'
    }
    return ($parts -join ' ')
}

function Set-WhileWaiting {
    # A window gives something to do here (drawing itself) while the scripts wait for a program.
    param([scriptblock]$Action)
    $script:WhileWaiting = $Action
}

function Wait-Moment {
    param([int]$Milliseconds = 50)
    if ($script:WhileWaiting) { & $script:WhileWaiting }
    Start-Sleep -Milliseconds $Milliseconds
}

function New-HiddenStart {
    param([Parameter(Mandatory)][string]$FilePath, [string[]]$Arguments, [string]$WorkingDirectory, [hashtable]$Environment)
    $start = New-Object Diagnostics.ProcessStartInfo
    $start.FileName = $FilePath
    $start.Arguments = ConvertTo-ArgumentLine $Arguments
    $start.UseShellExecute = $false
    $start.CreateNoWindow = $true
    $start.WindowStyle = [Diagnostics.ProcessWindowStyle]::Hidden
    if ($WorkingDirectory) { $start.WorkingDirectory = $WorkingDirectory }
    if ($Environment) { foreach ($name in $Environment.Keys) { $start.EnvironmentVariables[$name] = [string]$Environment[$name] } }
    return $start
}

function Invoke-HiddenProgram {
    # Runs a program without a window and waits for it. InputBytes go to its standard input, which is then closed.
    param([Parameter(Mandatory)][string]$FilePath, [string[]]$Arguments, [string]$WorkingDirectory, [hashtable]$Environment,
        [byte[]]$InputBytes, [int]$TimeoutSeconds = 120)
    $start = New-HiddenStart $FilePath $Arguments $WorkingDirectory $Environment
    $start.RedirectStandardOutput = $true
    $start.RedirectStandardError = $true
    $start.RedirectStandardInput = $true
    $start.StandardOutputEncoding = New-Object Text.UTF8Encoding $false
    $start.StandardErrorEncoding = New-Object Text.UTF8Encoding $false
    $process = [Diagnostics.Process]::Start($start)
    try {
        $output = $process.StandardOutput.ReadToEndAsync()
        $problems = $process.StandardError.ReadToEndAsync()
        try {
            if ($InputBytes) { $process.StandardInput.BaseStream.Write($InputBytes, 0, $InputBytes.Length) }
            $process.StandardInput.Close()
        } catch [IO.IOException] {
            Write-Verbose 'The program ended before it read its input.'
        }
        $until = [DateTime]::UtcNow.AddSeconds($TimeoutSeconds)
        while (-not $process.HasExited) {
            if ([DateTime]::UtcNow -gt $until) {
                $process.Kill()
                throw "$([IO.Path]::GetFileName($FilePath)) did not answer in $TimeoutSeconds seconds."
            }
            Wait-Moment
        }
        $process.WaitForExit()
        return [pscustomobject]@{ ExitCode = $process.ExitCode; Output = $output.Result; Error = $problems.Result }
    } finally {
        $process.Dispose()
    }
}

function Get-LastLine {
    param([string]$Text)
    $lines = @(([string]$Text) -split '\r?\n' | Where-Object { $_.Trim() })
    if ($lines.Count) { return $lines[-1].Trim() }
    return ''
}

function Get-WindowsPowerShell {
    return (Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe')
}

# ---------------------------------------------------------------- an administrator's rights

function Test-IsElevated {
    return (New-Object Security.Principal.WindowsPrincipal ([Security.Principal.WindowsIdentity]::GetCurrent())).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

function Get-QuotedText {
    # Any text as one PowerShell string. PowerShell takes the curly quotes for quotes too.
    param([string]$Text)
    return "'" + [regex]::Replace($Text, '[\u0027\u2018-\u201B]', '$0$0') + "'"
}

function Get-AdministratorCommand {
    # What the administrator's PowerShell is told to do. It makes a folder that only administrators can change, copies
    # Run-AsAdministrator.ps1 there, checks the copy, runs it and deletes the folder. Exit code 5: the copy wasn't right.
    # Short, because Windows may cut a longer one off. No double quotes, because Windows reads those itself.
    param([string]$PackageRoot, [string]$Manifest, [string]$HelperHash, [string]$What, [string]$GameRoot, [string]$ResultPath, [switch]$KeepRevival)
    $more = ''
    if ($GameRoot) { $more += " -GameRoot $(Get-QuotedText $GameRoot)" }
    if ($KeepRevival) { $more += ' -KeepRevival' }
    return (@(
            '$ErrorActionPreference=''Stop'''
            '$env:PSModulePath=[IO.Path]::Combine($PSHOME,''Modules'')'                          # Windows' own modules, none of the user's
            "`$s=$(Get-QuotedText $PackageRoot)"
            '$d=[IO.Path]::Combine([Environment]::GetFolderPath(''CommonApplicationData''),''Ironsight-''+[guid]::NewGuid())'
            '$a=New-Object Security.AccessControl.DirectorySecurity'
            '$a.SetSecurityDescriptorSddlForm(''O:BAG:BAD:P(A;OICI;FA;;;BA)(A;OICI;FA;;;SY)'')'  # administrators and Windows, nobody else
            '[void][IO.Directory]::CreateDirectory($d,$a)'
            '$c=5'
            'try{$f=[IO.Path]::Combine($d,''Run-AsAdministrator.ps1'')'
            '[IO.File]::Copy([IO.Path]::Combine($s,''scripts'',''Run-AsAdministrator.ps1''),$f)'
            "if((Get-FileHash -LiteralPath `$f).Hash -eq '$HelperHash'){& `$f -Source `$s -Manifest $Manifest -What $What$more -ResultPath $(Get-QuotedText $ResultPath)"
            '$c=$LASTEXITCODE}}finally{try{[IO.Directory]::Delete($d,$true)}catch{}}'
            'exit $c') -join ';')
}

function Invoke-AsAdministrator {
    # Runs that command with an administrator's rights and gives its exit code; Windows asks the player. $null: the answer was No.
    param([Parameter(Mandatory)][string]$PackageRoot, [Parameter(Mandatory)][string]$What, [string]$GameRoot, [Parameter(Mandatory)][string]$ResultPath, [switch]$KeepRevival)
    $list = Join-Path $PackageRoot 'MANIFEST.sha256'
    $found = @([IO.File]::ReadAllLines($list) | Where-Object { $_ -match '^[0-9A-Fa-f]{64} \*scripts/Run-AsAdministrator\.ps1$' })
    if ($found.Count -ne 1) { throw 'A part of this launcher is missing. Extract the ZIP again into a new folder and start there.' }
    $command = Get-AdministratorCommand -PackageRoot $PackageRoot -Manifest (Get-Sha256 $list) -HelperHash $found[0].Substring(0, 64) -What $What -GameRoot $GameRoot -ResultPath $ResultPath -KeepRevival:$KeepRevival
    $arguments = @('-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-Command', $command)
    if (Test-IsElevated) { return (Invoke-HiddenProgram -FilePath (Get-WindowsPowerShell) -Arguments $arguments -TimeoutSeconds 1800).ExitCode }
    try {
        $process = Start-Process -FilePath (Get-WindowsPowerShell) -ArgumentList (ConvertTo-ArgumentLine $arguments) -Verb RunAs -WindowStyle Hidden -PassThru
        [void]$process.Handle                                   # (without this the exit code is lost)
    } catch {
        for ($cause = $_.Exception; $cause; $cause = $cause.InnerException) {
            if ($cause -is [ComponentModel.Win32Exception] -and $cause.NativeErrorCode -eq 1223) { return $null }
        }
        throw "Windows did not start the part that needs an administrator: $($_.Exception.Message)"
    }
    while (-not $process.HasExited) { Wait-Moment 100 }
    return $process.ExitCode
}

function Get-LauncherPython {
    param([Parameter(Mandatory)][string]$PackageRoot, [switch]$NoWindow)
    $name = 'python.exe'
    if ($NoWindow) { $name = 'pythonw.exe' }
    $path = Join-Path (Join-Path $PackageRoot 'runtime') $name
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw 'A part of this launcher is missing (runtime). Install it again.' }
    return $path
}

function Invoke-LauncherPython {
    # The launcher's own Python with the launcher's own modules.
    param([Parameter(Mandatory)][string]$PackageRoot, [Parameter(Mandatory)][string[]]$Arguments, [byte[]]$InputBytes, [int]$TimeoutSeconds = 120)
    $python = Get-LauncherPython -PackageRoot $PackageRoot
    return (Invoke-HiddenProgram -FilePath $python -Arguments $Arguments -WorkingDirectory $PackageRoot -InputBytes $InputBytes `
            -TimeoutSeconds $TimeoutSeconds -Environment @{ PYTHONPATH = (Join-Path $PackageRoot 'src') })
}

function Assert-LauncherRuntime {
    # Before a player's sign-in is given to it: is this the Python that came with the launcher?
    param([Parameter(Mandatory)][string]$PackageRoot)
    $done = Invoke-LauncherPython -PackageRoot $PackageRoot -Arguments @('-B', '-s', '-c', 'import sitecustomize; sitecustomize.require_reviewed_runtime()')
    if ($done.ExitCode -ne 0) { throw "The launcher's own Python is damaged. Install the launcher again. $(Get-LastLine $done.Error)" }
}

Export-ModuleMember -Function *-*
