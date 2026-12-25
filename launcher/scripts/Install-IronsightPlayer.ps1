# SPDX-License-Identifier: AGPL-3.0-only
# Installs this launcher for the Windows user who starts it, and prepares the installed game for it. The package holds no
# game: it has to be on this PC already. Windows PowerShell 5.1 and PowerShell 7.
#
#   Install-IronsightPlayer.ps1 [-SourceGameRoot <folder>] [-Quiet]        exit code 0: done, 1: not
#
# The launcher goes into the user's own folder (PlayerClient\releases), each version beside the ones before it. The game
# stays where it is; what is changed there stands at the top of Prepare-Base.ps1.
param(
    [Alias('GameRoot')][string]$SourceGameRoot,
    [switch]$Quiet
)

Set-StrictMode -Version 3.0
$ErrorActionPreference = 'Stop'

# The game's program: its own, ours of today, ours of earlier launchers. And our EOS library. The build tools write these
# values, and the host program reads them from here.
$expectedExeHash = (
  'BCB600328A1AAC579913C9E1878EFED2CF3C5ADD541AA9DDFA0EF696B5E23A1B'
)
$expectedPatchedExeHash = (
  'DC917F800DB182329792B7FAD3D9FECCE6820FD210E2E681F0AE4F6E2935E3B3'
)
$priorPatchedExeHashes = @(
  '119A1D923D5CF482F28CFA1C51C71E95D10931778C028979AEAF8B3730F3E0C3',
  '7F0A0851E7D750F65B836C0F703002FD4311432891FD71C6D4935C3C579E52C2',
  'CDC4CD408CE328EFB02CEC326B87230EAD1C6C6DBC139E5CA4A0CC82E9301252',
  '97B33FCE973889F9D3708C3CCD40E807CD30EB304D6A7D072F19AEC91749E77B',
  '64CEFDDF28ADE8D69843D0651F0719AEBAB892BE42E9DFE424B9759A6A041B1C',
  'A6E219A1A2321BF29573998E43BCBAE794B38EDB55A3B95C024CE94A46D702D4',
  '84974D2E0DE4E39821D4EF78D1C9E7201349760B4719AAEFB1D31ED1C5F525B6',
  '64975AF273E002D200517C045DAE12756D6CEC35EF93E965F6FF2F4DB5D5BA6D',
  'ED6424900AA5DEC7B39C039040C0BA7040DA1461E3292F20873A8B027C1C52C2',
  'F24E26E4EFCB4E484D3543C728E722759CBB9C99CDE21D0885DD85CF7AF1720E',
  '0E571D7CEB3F75F8F081CDA7136FC57D115B08F2361BA5C193970A6E58615FE4',
  'F822A33E3D3BFFE9A15986965A89E8B0F5D979EBC26D815262F97D067D4BD316',
  '4E1694F2F8B69C0B956255FFE45C241BB21C2FA0764B435C7777AC8A8853A5FA',
  '697FD313106673FF863C6795199B0C6EC1285CCB0C4B006FE19115A7449367E3',
  '1C4B5AEAB60F86FB2589067493C399F47CAD5E7F00F61570B92DB775D0A01F1C',
  '5610DF65E5C27A11143A882F96C0541967494B596688718D343AF47E8CC6B704',
  'C3F9BD3A9757F2B4BE4282FABE7A5FEE2155EC936B0320F6D08E46D25401CBAD',
  '2A275C5BEE2EE933429DDC0F83853F9F6E9BACD12C24E0A1A84D62C151582437',
  '763810768E4F2E444F477D86636748BA74EA570A85358F86A875CDE50C30D85F',
  'D94CD1479940D6490A84E9D5EA0492F2194F7761A0FFDA2641040E6F31CDBC9C',
  '60C4A0EEF9BBB75C64CDED33B28E9E091D2EE20081E104FFE6A6CEBAAF927B08',
  'ADA46612E624E415CC959F37A9FC1F0C31B4BBD31BED88463848631A2F7534F7',
  '92DC892B7B8312E22C4C4A875F8647795C476E470C8599688548ED6BF6B66B2E',
  'DDCAB8520B1599FCD9C89364537FB06EF3899A5B08945254761358CAECD13255',
  'C8F7ADA4CE32DE4ED438BE0B15DA97999B381439600E730556E65E332919DBCE',
  'A6D20A15D9152A15FB54E62B95820BD60477F08E8227DF42271F358720448A5C',
  '9F0A5A6442187DDB4F70E51640961121593CDD62CDB44C0BDDC6C430E20117CF',
  '56415C67B930B0623D38A935BCA6924D464877B3B0D84381B6BEB58A5E7206B7',
  'C6A70709215E164C4950C562D5E8F81D13463179C2E27EDFD432C0F05BFDA905',
  'F161FCE2B8A8169CCF8294213CA294AAB1E3D56BCB3CB4DF6E2D451A8CBA2D56',
  'E854B18DC7378ADA098295DE0ED631F9A082F48B1E583DF05F7FEB075F4AAAD4',
  'A40C65F1CD2C97EB4B58A5E0586AC0226AFCE1E940276B998FA2957524D817E6',
  'AC9285F8501FF4ABE843B84275A324AFCE0ECA53B850ED5A61D197BD6D891313',
  '41E92104EA824BD2047EADDDFFDC16645298D0280D423712EE8B51B650F85B65',
  '8BBB8BFEB9926E640F2232328210A889D2804BF3A8AC5FEC1239C82A7D394248',
  '627F524BF2A176E6B941A44741F40D679CAB0FF261B2B14303B67FC20C827FBB',
  '203B77F60EF10FE21CB99A1B484D51455364ABFAD1A89EE6A130D250DA1B0350'
)
$expectedProxyHash = (
  'EF6F5E946FAA0CC633EAE963D15924908B9300F16D320A2A761CED32084B25E1'
)

$packageRoot = Split-Path -Parent $PSScriptRoot
$product = $null

# ---------------------------------------------------------------- the package

function Get-RelativeFiles {
    # Every file below a folder, as MANIFEST.sha256 writes them.
    param([string]$Root)
    $from = $Root.TrimEnd('\', '/').Length + 1
    foreach ($file in Get-ChildItem -LiteralPath $Root -Recurse -File -Force) { $file.FullName.Substring($from).Replace('\', '/') }
}

function Read-Manifest {
    # path -> SHA-256
    param([string]$Root)
    $path = Join-Path $Root 'MANIFEST.sha256'
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw 'The list of files (MANIFEST.sha256) is missing.' }
    $files = New-Object 'Collections.Generic.Dictionary[string,string]' ([StringComparer]::OrdinalIgnoreCase)
    foreach ($line in [IO.File]::ReadAllLines($path)) {
        if (-not $line.Trim() -or $line.StartsWith('#')) { continue }
        if ($line -notmatch '^([0-9A-Fa-f]{64}) \*(\S.*)$') { throw 'The list of files (MANIFEST.sha256) is damaged.' }
        $hash, $name = $Matches[1], $Matches[2]
        if ($name -match '[\\:]' -or $name.StartsWith('/') -or @($name -split '/') -contains '..' -or $name -ieq 'MANIFEST.sha256') { throw "The list of files names a wrong path: $name" }
        if ($files.ContainsKey($name)) { throw "The list of files names a file twice: $name" }
        $files.Add($name, $hash)
    }
    if (-not $files.Count) { throw 'The list of files (MANIFEST.sha256) is empty.' }
    return , $files
}

function Assert-Package {
    # Everything on the list is there and right, and nothing else is there.
    param([string]$Root)
    $stuck = @()
    foreach ($old in @(Get-ChildItem -LiteralPath $Root -Recurse -File -Force -Filter '*.pyc' | Where-Object { $_.Directory.Name -eq '__pycache__' })) {
        try { Remove-Item -LiteralPath $old.FullName -Force } catch { $stuck += $old.FullName }      # an administrator's Python made it
    }
    $listed = Read-Manifest $Root
    $found = New-Object 'Collections.Generic.HashSet[string]' ([StringComparer]::OrdinalIgnoreCase)
    foreach ($name in Get-RelativeFiles $Root) { [void]$found.Add($name) }
    $missing = @($listed.Keys | Where-Object { -not $found.Contains($_) -or (Get-Sha256 (Join-Path $Root $_)) -ne $listed[$_] })
    $ignored = @($stuck | ForEach-Object { $_.Substring($Root.TrimEnd('\', '/').Length + 1).Replace('\', '/') })
    $extra = @($found | Where-Object { -not $listed.ContainsKey($_) -and $_ -ine 'MANIFEST.sha256' -and $ignored -notcontains $_ })
    if (-not $missing.Count -and -not $extra.Count) { return }
    $text = 'This launcher''s files are not complete.'
    if ($missing.Count) { $text += "`r`nMissing or changed: " + (($missing | Sort-Object | Select-Object -First 8) -join ', ') }
    if ($extra.Count) { $text += "`r`nNot part of it: " + (($extra | Sort-Object | Select-Object -First 8) -join ', ') }
    throw "$text`r`nUnpack the ZIP again into a new, empty folder and start Install Ironsight.cmd there."
}

# ---------------------------------------------------------------- the game

function Test-IsGame {
    param([string]$Folder)
    $exe = Join-Path $Folder 'ironsight.exe'
    if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) { return $false }
    if ((@($expectedExeHash, $expectedPatchedExeHash) + $priorPatchedExeHashes) -contains (Get-Sha256 $exe)) { return $true }
    $own = "$exe.retail"                     # changed by a launcher of ours that is newer than this one
    return ((Test-Path -LiteralPath $own -PathType Leaf) -and (Get-Sha256 $own) -eq $expectedExeHash)
}

function Get-SteamLibraries {
    $steam = foreach ($place in @(@('HKCU:\Software\Valve\Steam', 'SteamPath'), @('HKLM:\SOFTWARE\Valve\Steam', 'InstallPath'), @('HKLM:\SOFTWARE\WOW6432Node\Valve\Steam', 'InstallPath'))) {
        try { (Get-ItemProperty -LiteralPath $place[0] -ErrorAction Stop).($place[1]) } catch { continue }
    }
    foreach ($root in @($steam | Where-Object { $_ })) {
        $root.Replace('/', '\')
        try {
            $text = [IO.File]::ReadAllText([IO.Path]::Combine($root, 'steamapps', 'libraryfolders.vdf'))
            foreach ($found in [regex]::Matches($text, '"(?:path|\d+)"\s+"([^"]+[\\/][^"]*)"')) { $found.Groups[1].Value.Replace('\\', '\') }
        } catch { continue }
    }
}

function Find-Game {
    # Beside the package, then in all of Steam's libraries. $null: not found.
    $places = @($packageRoot, (Split-Path -Parent $packageRoot), (Get-Location -PSProvider FileSystem).ProviderPath)
    foreach ($library in @(Get-SteamLibraries | Select-Object -Unique)) {
        try { $places += @(Get-ChildItem -LiteralPath ([IO.Path]::Combine($library, 'steamapps', 'common')) -Directory -ErrorAction Stop | ForEach-Object { $_.FullName }) } catch { continue }
    }
    foreach ($place in $places) {
        try { if ($place -and (Test-IsGame $place)) { return $place } } catch { continue }
    }
    return $null
}

function Select-GameFolder {
    Add-Type -AssemblyName System.Windows.Forms
    $dialog = New-Object Windows.Forms.FolderBrowserDialog
    $dialog.Description = 'Where is Ironsight installed? Choose the folder with ironsight.exe in it.'
    $dialog.ShowNewFolderButton = $false
    try {
        if ($dialog.ShowDialog() -ne [Windows.Forms.DialogResult]::OK) { throw 'No game folder was chosen. Nothing was changed.' }
        return $dialog.SelectedPath
    } finally { $dialog.Dispose() }
}

function Resolve-Game {
    if ($SourceGameRoot) { $folder = Assert-GameFolder $SourceGameRoot }
    else {
        $folder = Find-Game
        if (-not $folder) {
            if ($Quiet) { throw 'Ironsight was not found on this PC.' }
            $folder = Select-GameFolder
        }
        $folder = Assert-GameFolder $folder
    }
    if (-not (Test-IsGame $folder)) { throw "There is no Ironsight this launcher knows in $folder. If it is the right folder, let Steam check the game's files, then start this again." }
    return $folder
}

# ---------------------------------------------------------------- the launcher's own place

function Install-Release {
    # A copy of the package in the user's folder, named by its list of files. Returns its path.
    param([string]$Releases)
    $name = (Get-Sha256 (Join-Path $packageRoot 'MANIFEST.sha256')).Substring(0, 20).ToLowerInvariant()
    $target = Join-Path $Releases $name
    if ($packageRoot -ieq $target) { return $target }
    [void](New-Item -ItemType Directory -Path $Releases -Force)
    if (Test-Path -LiteralPath $target) {
        $whole = $false
        try { Assert-Package $target; $whole = $true } catch { $whole = $false }
        if ($whole) { return $target }
        Remove-Release $target $Releases
    }
    $beside = Join-Path $Releases ('.install-' + [guid]::NewGuid().ToString('N'))
    try {
        [void](New-Item -ItemType Directory -Path $beside)
        Get-ChildItem -LiteralPath $packageRoot -Force | Copy-Item -Destination $beside -Recurse -Force
        Assert-Package $beside
        Move-Item -LiteralPath $beside -Destination $target
    } finally {
        if (Test-Path -LiteralPath $beside) { Remove-Item -LiteralPath $beside -Recurse -Force -ErrorAction SilentlyContinue }
    }
    return $target
}

function Remove-Release {
    # One version's folder. Never the one that runs now, and nothing that isn't directly in releases.
    param([string]$Path, [string]$Releases)
    $full = [IO.Path]::GetFullPath($Path)
    if ((Split-Path -Parent $full) -ine [IO.Path]::GetFullPath($Releases).TrimEnd('\') -or (Split-Path -Leaf $full) -cnotmatch '^[0-9a-f]{20}$') { throw "Not a version of this launcher: $full" }
    if ($packageRoot -ieq $full) { throw 'This version of the launcher runs right now and is damaged. Unpack the ZIP again and install from there.' }
    if (Test-IsLink (Get-Item -LiteralPath $full -Force)) { [IO.Directory]::Delete($full); return }          # (the link, not what it leads to)
    Remove-Item -LiteralPath $full -Recurse -Force
}

function Remove-OldReleases {
    # The version before the new one stays, for the case that the new one doesn't work.
    param([string]$Releases, [string]$Installed)
    try {
        $others = @(Get-ChildItem -LiteralPath $Releases -Directory -Force | Where-Object { $_.Name -cmatch '^[0-9a-f]{20}$' -and $_.FullName -ine $Installed -and $_.FullName -ine $packageRoot } |
                Sort-Object LastWriteTimeUtc -Descending)
        foreach ($old in @($others | Select-Object -Skip 1)) { try { Remove-Release $old.FullName $Releases } catch { continue } }
    } catch { return }
}

# ---------------------------------------------------------------- preparing the game

function Invoke-Prepare {
    # In a process of its own, because only that can be given an administrator's rights. Exit code 3: it needs them.
    # Everything else but 0 is a real problem, which an administrator would have too.
    param([string]$Installed, [string]$Game, [string]$ResultFolder)
    $result = Join-Path $ResultFolder ('prepare-' + [guid]::NewGuid().ToString('N') + '.txt')
    try {
        $code = 3
        if (-not (Test-IsElevated)) {
            $arguments = @('-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File', [IO.Path]::Combine($Installed, 'scripts', 'Prepare-IronsightGame.ps1'),
                '-PackageRoot', $Installed, '-GameRoot', $Game, '-ResultPath', $result, '-NoAdmin')
            $code = (Invoke-HiddenProgram -FilePath (Get-WindowsPowerShell) -Arguments $arguments -TimeoutSeconds 1800).ExitCode
        }
        if ($code -eq 3) {
            if (Test-Path -LiteralPath $result) { Remove-Item -LiteralPath $result -Force }
            $code = Invoke-AsAdministrator -PackageRoot $Installed -What Prepare -GameRoot $Game -ResultPath $result
            if ($null -eq $code) { throw 'Windows'' question for an administrator''s approval was answered with No, so nothing in the game was changed. Start this again and answer Yes.' }
            if ($code -eq 5) { throw 'The launcher''s files changed while it was being installed, so nothing in the game was changed. Extract the ZIP again into a new folder, then try again.' }
        }
        if ($code -eq 0) { return }
        $lines = @()
        if (Test-Path -LiteralPath $result) { $lines = @([IO.File]::ReadAllLines($result)) }
        if ($lines.Count -ge 2 -and $lines[1].Trim()) { throw $lines[1].Trim() }
        throw 'The game could not be prepared. Close Ironsight and Steam''s own check of its files, then try again.'
    } finally {
        if (Test-Path -LiteralPath $result) { Remove-Item -LiteralPath $result -Force -ErrorAction SilentlyContinue }
    }
}

# ---------------------------------------------------------------- shortcuts

function Install-DesktopShortcut {
    # On the desktop and in the Start menu. One that is there is changed in place, so that it keeps where it lies.
    param([Parameter(Mandatory)][string]$InstalledRoot, [Parameter(Mandatory)][string]$GameRoot)
    $client = Join-Path $InstalledRoot 'client'
    $about = [IO.File]::ReadAllText((Join-Path $client 'product.json')) | ConvertFrom-Json
    $data = Join-Path $env:LOCALAPPDATA $about.data_folder
    $runtime = Join-Path $InstalledRoot 'runtime'
    $target = Join-Path $runtime 'pythonw.exe'
    $arguments = '"{0}" -GameRoot "{1}"' -f (Join-Path (Join-Path $InstalledRoot 'scripts') 'start_ironsight.pyw'), $GameRoot
    $ownServer = Join-Path (Join-Path $data 'OwnServer') 'ironsight_host.py'
    if ($about.loopback_server -and (Test-Path -LiteralPath $ownServer -PathType Leaf)) {
        $list = [IO.File]::ReadAllText((Join-Path $client 'ironsight-endpoints.json')) | ConvertFrom-Json
        if ($list.profiles.Public.auth_host -eq '127.0.0.1') {             # this PC is the server: start that too
            $target = Join-Path $runtime 'python.exe'
            $arguments = '-I -B -X utf8 "{0}" again' -f $ownServer
        }
    }
    $icon = (Join-Path $GameRoot 'ironsight.exe') + ',0'
    if ($about.icon) { $icon = (Join-Path $InstalledRoot ($about.icon.Replace('/', '\'))) + ',0' }
    $wanted = [ordered]@{ TargetPath = $target; Arguments = $arguments; WorkingDirectory = $InstalledRoot; IconLocation = $icon; Description = $about.shortcut_text }
    $shell = New-Object -ComObject WScript.Shell
    $write = {
        param([string]$Path)
        $link = $shell.CreateShortcut($Path)
        $changed = -not (Test-Path -LiteralPath $Path)
        foreach ($name in $wanted.Keys) { if ([string]$link.$name -cne $wanted[$name]) { $link.$name = $wanted[$name]; $changed = $true } }
        if ($changed) { $link.Save() }
    }
    $desktop = [Environment]::GetFolderPath('DesktopDirectory')
    $menu = [Environment]::GetFolderPath('Programs')
    foreach ($folder in @($desktop, $menu)) {
        $path = Join-Path $folder ($about.shortcut + '.lnk')
        try {
            if (Test-Path -LiteralPath $path) {
                $item = Get-Item -LiteralPath $path -Force
                if ($item.PSIsContainer -or ($item.PSObject.Properties['LinkType'] -and $item.LinkType)) { throw "There is something else with the shortcut's name: $path" }
                try { & $write $path } catch { Remove-Item -LiteralPath $path -Force; & $write $path }
            } else { & $write $path }
        } catch {
            if ($folder -eq $desktop) { throw }                             # the Start menu may fail
        }
    }
    # The shortcut of this launcher's first versions had another name. Only one that starts this launcher is taken away.
    $old = Join-Path $desktop 'Ironsight.lnk'
    if ($about.shortcut -ine 'Ironsight' -and (Test-Path -LiteralPath $old -PathType Leaf)) {
        try {
            $link = $shell.CreateShortcut($old)
            $mine = '\' + $about.data_folder + '\PlayerClient\'
            if ($link.Arguments.Contains('Launch-IronsightGui.ps1') -and ($link.Arguments + ' ' + $link.WorkingDirectory).Contains($mine)) { Remove-Item -LiteralPath $old -Force }
        } catch { return }
    }
}

# ---------------------------------------------------------------- the steps

function Assert-Trusted {
    # A friend's ZIP: the player has to know what that means before anything happens. Nothing in the ZIP could check it for them,
    # because whoever made it could have changed the check as well.
    if ($Quiet -or -not $product.loopback_server) { return }
    $list = [IO.File]::ReadAllText([IO.Path]::Combine($packageRoot, 'client', 'ironsight-endpoints.json')) | ConvertFrom-Json
    $address = [string]$list.profiles.Public.auth_host
    if ($address -eq '127.0.0.1') { return }
    Add-Type -AssemblyName System.Windows.Forms
    $text = "Only go on if this ZIP is from someone you know and trust.`r`n`r`nThis program gets an administrator's rights on your PC, to prepare the game. Whoever made the ZIP could have put anything in it.`r`n`r`nThe server it connects to: $address`r`n`r`nDo you trust the person who sent it to you?"
    if ([Windows.Forms.MessageBox]::Show($text, $product.name, 'YesNo', 'Warning', 'Button2') -ne [Windows.Forms.DialogResult]::Yes) { throw 'Nothing was changed.' }
}

function Show-Box {
    param([string]$Text, [string]$Kind = 'Information')
    Add-Type -AssemblyName System.Windows.Forms
    $title = 'Ironsight'
    if ($product) { $title = $product.name }
    [void][Windows.Forms.MessageBox]::Show($Text, $title, 'OK', $Kind)
}

function Write-QuietError {
    param([string]$Text)
    try {
        $folder = Join-Path (Get-LauncherDataRoot $product) 'PlayerClient'
        [void](New-Item -ItemType Directory -Path $folder -Force)
        [IO.File]::WriteAllLines((Join-Path $folder 'last-update-error.txt'), [string[]]@([DateTime]::UtcNow.ToString('yyyy-MM-ddTHH:mm:ssZ'), $Text))
    } catch { Write-Warning $Text }
}

try {
    Import-Module (Join-Path $PSScriptRoot 'IronsightCommon.psm1')
    $product = Get-LauncherProduct -PackageRoot $packageRoot
    Assert-Package $packageRoot
    Assert-Trusted
    if ((Get-Sha256 ([IO.Path]::Combine($packageRoot, 'patch', 'EOSSDK-Win64-Shipping.dll'))) -ne $expectedProxyHash) { throw 'The launcher''s EOS library is not the one it should be. Unpack the ZIP again.' }
    $game = Resolve-Game
    $playerClient = Join-Path (Get-LauncherDataRoot $product) 'PlayerClient'
    $releases = Join-Path $playerClient 'releases'
    $installed = Install-Release $releases
    $began = [DateTime]::UtcNow.AddSeconds(-2)
    Invoke-Prepare -Installed $installed -Game $game -ResultFolder $playerClient
    $copy = @(Get-ChildItem -LiteralPath (Join-Path $game 'ini') -Filter "My settings * before $($product.shortcut)*.ini" -File -ErrorAction SilentlyContinue | Where-Object { $_.LastWriteTimeUtc -ge $began })
    Install-DesktopShortcut -InstalledRoot $installed -GameRoot $game
    try {
        . (Join-Path (Join-Path $installed 'scripts') 'TaskbarIdentity.ps1')
        [void](Update-LauncherShortcut -PackageRoot $installed -GameRoot $game)
    } catch { Write-Verbose 'The taskbar keeps what it had.' }
    Remove-OldReleases $releases $installed
    $about = ''
    if ($copy.Count) { $about = "A copy of your keys and settings, as they were before: $($copy[0].FullName)" }
    if (-not $Quiet) { Show-Box ("Ironsight is ready. Start it with ""$($product.shortcut)"" on your desktop.`r`n`r`n$about").Trim() }
    elseif ($about) { Write-Output $about }
    exit 0
} catch {
    $message = $_.Exception.Message
    if ($Quiet) { Write-QuietError $message } else {
        try { Show-Box $message 'Error' } catch { Write-Warning $message }
    }
    Write-Output $message
    exit 1
}
