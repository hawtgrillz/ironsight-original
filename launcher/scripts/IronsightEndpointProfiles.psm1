# SPDX-License-Identifier: AGPL-3.0-only
# Which server this launcher plays on (client\ironsight-endpoints.json), where its sign-ins are kept, and who has the
# ports on this PC that the game connects to. regional_relay_cli.py checks the server list by the same rules.
# Windows PowerShell 5.1 and PowerShell 7.

Set-StrictMode -Version 3.0
$ErrorActionPreference = 'Stop'

Import-Module (Join-Path $PSScriptRoot 'IronsightCommon.psm1')

# The list as it was packed. make-package writes this value, also for packages people make themselves.
$script:ExpectedEndpointManifestSha256 = (
  'B2906A2FA3EBA07CAEDBA254B7D59DC672FD3F1234C17ACEAF4C07D0B4567BA9'
)

$script:PackageRoot = Split-Path -Parent $PSScriptRoot

# The ports the game uses on this PC. The server and regional_endpoints.py have the same table.
$script:LobbyTcpPorts = 443, 30444
$script:RegionPorts = [ordered]@{
    nae = 30447, 30449
    deu = 30448, 30450
    bug = 30451, 30452
    beu = 30453, 30454
    sea = 30455, 30456
    pna = 30457, 30458
    peu = 30459, 30460
}

# ---------------------------------------------------------------- the server list

function Assert-List {
    param($Good, [string]$What)
    if (-not $Good) { throw "The launcher's server list is wrong: $What. Install the launcher again." }
}

function Assert-ListFields {
    param($Data, [string[]]$Names, [string]$What, [string[]]$Optional = @())
    Assert-List ($Data -is [Management.Automation.PSCustomObject]) "$What is no object"
    $found = @($Data.PSObject.Properties | ForEach-Object { $_.Name })
    foreach ($name in $found) { Assert-List ($Names -ccontains $name) "$What has a field too many" }
    foreach ($name in $Names) { Assert-List ($found -ccontains $name -or $Optional -ccontains $name) "$What has no $name" }
}

function Get-ListPort {
    param($Port, [string]$What)
    Assert-List (($Port -is [int] -or $Port -is [long]) -and $Port -ge 1 -and $Port -le 65535) "$What has a wrong port"
    return [int]$Port
}

function Get-ListHost {
    param($Name, [string]$What, [bool]$Loopback)
    Assert-List ($Name -is [string] -and $Name) "$What has no address"
    $address = $null
    if ($Name -match '^[0-9.]+$' -or $Name.Contains(':')) {
        Assert-List ([Net.IPAddress]::TryParse($Name, [ref]$address) -and ($Name.Contains(':') -or $Name -match '^\d+\.\d+\.\d+\.\d+$')) "$What has a wrong address"
        $first = $address.GetAddressBytes()[0]
        Assert-List (-not ($address.Equals([Net.IPAddress]::Any) -or $address.Equals([Net.IPAddress]::IPv6Any))) "$What has a wrong address"
        Assert-List (-not $address.IsIPv6Multicast -and ($Name.Contains(':') -or $first -lt 224 -or $first -gt 239)) "$What has a wrong address"
        Assert-List ($Loopback -or -not [Net.IPAddress]::IsLoopback($address)) "$What is on this PC"
        return $Name
    }
    Assert-List (Test-ListName $Name) "$What has a wrong address"
    Assert-List ($Loopback -or $Name -ine 'localhost') "$What is on this PC"
    return $Name
}

function Test-ListName {
    param($Name)
    $part = '[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?'
    return ($Name -is [string] -and $Name.Length -le 253 -and $Name -cmatch "\A$part(\.$part)*\z")
}

function Get-ListServer {
    param($Data, [string]$What, [bool]$Loopback)
    $pins = $Data.tcp_certificate_sha256
    Assert-List ($pins -is [array] -and $pins.Count -ge 1 -and $pins.Count -le 8) "$What has wrong certificates"
    $pins = @(foreach ($pin in $pins) {
            Assert-List ($pin -is [string] -and $pin -match '\A[0-9A-Fa-f]{64}\z') "$What has a wrong certificate"
            $pin.ToUpperInvariant()
        })
    Assert-List (@($pins | Select-Object -Unique).Count -eq $pins.Count) "$What names a certificate twice"
    $name = $null
    if ($Data.PSObject.Properties['tls_server_name']) {
        $name = $Data.tls_server_name
        Assert-List (Test-ListName $name) "$What has a wrong TLS name"
    }
    $primary = Get-ListPort $Data.primary_tcp_port $What
    $channel = Get-ListPort $Data.channel_tcp_port $What
    Assert-List ($primary -ne $channel) "$What has one port twice"
    return @{ Host = (Get-ListHost $Data.host $What $Loopback); Primary = $primary; Channel = $channel; Pins = $pins; TlsName = $name }
}

function Read-ServerList {
    # Every rule, for the regions that are switched off too. Returns those that are on.
    param([string]$Path, [string]$ExpectedSha256, [bool]$Loopback)
    Assert-OrdinaryFile $Path 'The launcher''s server list'
    Assert-List ((Get-Sha256 $Path) -eq $ExpectedSha256) 'it is not the one that came with this launcher'
    $doc = $null
    try { $doc = [IO.File]::ReadAllText($Path) | ConvertFrom-Json } catch { $doc = $null }
    Assert-ListFields $doc @('schema_version', 'default_profile', 'profiles') 'it'
    Assert-List (($doc.schema_version -is [int] -or $doc.schema_version -is [long]) -and $doc.schema_version -eq 4) 'it is of another version'
    Assert-List ($doc.default_profile -is [string] -and $doc.default_profile -ceq 'Public') 'it has another default'
    Assert-ListFields $doc.profiles @('Public') 'profiles'
    $data = $doc.profiles.Public
    Assert-ListFields $data @('enabled', 'auth_host', 'auth_port', 'auth_certificate_sha256', 'transport_security', 'default_region', 'information', 'regions') 'Public'
    Assert-List ($data.enabled -is [bool] -and $data.enabled) 'Public is switched off'
    Assert-List ($data.transport_security -is [string] -and $data.transport_security -ceq 'tls-aead-v2') 'Public has another encryption'
    $authHost = Get-ListHost $data.auth_host 'the sign-in' $Loopback
    $authPort = Get-ListPort $data.auth_port 'the sign-in'
    Assert-List ($data.auth_certificate_sha256 -is [string] -and $data.auth_certificate_sha256 -match '\A[0-9A-Fa-f]{64}\z') 'the sign-in has a wrong certificate'
    $server = 'host', 'primary_tcp_port', 'channel_tcp_port', 'tcp_certificate_sha256', 'tls_server_name'
    Assert-ListFields $data.information $server 'information'
    [void](Get-ListServer $data.information 'information' $Loopback)
    Assert-List ($data.regions -is [Management.Automation.PSCustomObject]) 'there are no regions'
    $regions = @($data.regions.PSObject.Properties)
    Assert-List ($regions.Count -ge 1 -and $regions.Count -le 8) 'there must be 1 to 8 regions'
    $on = @(foreach ($entry in $regions) {
            Assert-List ($entry.Name -cmatch '\A[a-z][a-z0-9_]{0,31}\z' -and $script:RegionPorts.Contains($entry.Name)) 'a region is unknown'
            $what, $region = "region $($entry.Name)", $entry.Value
            Assert-ListFields $region ($server + 'enabled', 'display_name', 'gameplay_udp_port') $what @('tls_server_name')
            Assert-List ($region.enabled -is [bool]) "$what is neither on nor off"
            Assert-List ($region.display_name -is [string] -and $region.display_name -cmatch '\A[ -~]{1,64}\z') "$what has a wrong name"
            $found = Get-ListServer $region $what $Loopback
            $udp = Get-ListPort $region.gameplay_udp_port $what
            Assert-List (@($authPort, $found.Primary, $found.Channel, $udp | Select-Object -Unique).Count -eq 4) "$what has one port twice"
            if (-not $region.enabled) { continue }
            [pscustomobject]@{
                Name = 'Public'; RegionKey = $entry.Name; RegionName = $region.display_name
                IsDefaultRegion = ($data.default_region -is [string] -and $data.default_region -ceq $entry.Name)
                AuthHost = $authHost; AuthPort = $authPort; AuthCertificateSha256 = $data.auth_certificate_sha256.ToUpperInvariant()
                Host = $found.Host; PrimaryTcpPort = $found.Primary; ChannelTcpPort = $found.Channel; GameplayUdpPort = $udp
                TcpCertificateSha256 = $found.Pins; TlsServerName = $found.TlsName
            }
        })
    Assert-List (@($on | Where-Object { $_.IsDefaultRegion }).Count -eq 1) 'the default region is not on'
    return $on
}

function Get-IronsightEndpointRegions {
    param([ValidateSet('Public')][string]$Name = 'Public')
    $product = Get-LauncherProduct -PackageRoot $script:PackageRoot
    $path = Join-Path (Join-Path $script:PackageRoot 'client') 'ironsight-endpoints.json'
    return (Read-ServerList -Path $path -ExpectedSha256 $script:ExpectedEndpointManifestSha256 -Loopback $product.loopback_server)
}

function Resolve-IronsightEndpointProfile {
    param([ValidateSet('Public')][string]$Name = 'Public', [string]$Region)
    $regions = @(Get-IronsightEndpointRegions -Name $Name)
    if ($Region) { $found = @($regions | Where-Object { $_.RegionKey -ceq $Region }) } else { $found = @($regions | Where-Object { $_.IsDefaultRegion }) }
    if ($found.Count -ne 1) { throw "This launcher has no region '$Region'." }
    return $found[0]
}

# ---------------------------------------------------------------- whose server, and where its sign-ins are

function Test-IronsightOurServer {
    param([Parameter(Mandatory)][string]$Pin)
    return (@((Get-LauncherProduct -PackageRoot $script:PackageRoot).own_sign_in_certificates) -icontains $Pin)
}

function Get-IronsightStateRoot {
    # One folder for each server that isn't ours: a sign-in made for one is never shown to another.
    param([Parameter(Mandatory)][ValidatePattern('^[0-9A-Fa-f]{64}$')][string]$Pin)
    $name = 'AccountLaunch'
    if (-not (Test-IronsightOurServer -Pin $Pin)) { $name = 'AccountLaunch-' + $Pin.Substring(0, 12).ToLowerInvariant() }
    $env:IRONSIGHT_STATE_FOLDER = $name          # the launcher's Python programs read it (state_dir.py)
    return [IO.Path]::GetFullPath((Join-Path (Get-LauncherDataRoot (Get-LauncherProduct -PackageRoot $script:PackageRoot)) $name))
}

# ---------------------------------------------------------------- the ports on this PC

function Get-IronsightRelayPorts {
    # All of them, also of regions this server doesn't have: a relay left over from another launcher may hold those.
    return [pscustomobject]@{
        Tcp = [int[]]@($script:LobbyTcpPorts + @($script:RegionPorts.Values | ForEach-Object { $_[0] }))
        Udp = [int[]]@($script:RegionPorts.Values | ForEach-Object { $_[1] })
        Regions = @($script:RegionPorts.Keys | ForEach-Object { [pscustomobject]@{ Key = $_; Tcp = $script:RegionPorts[$_][0]; Udp = $script:RegionPorts[$_][1] } })
    }
}

function New-PortOwner {
    param([string]$Protocol, [string]$Address, [int]$Port, [int]$Owner)
    return [pscustomobject]@{ Protocol = $Protocol; LocalAddress = $Address; LocalPort = $Port; OwningProcess = $Owner }
}

function Get-IronsightPortOwner {
    # From netstat, whose words are in the language of Windows: a listener is known by its remote port 0.
    param([Parameter(Mandatory)][ValidateSet('Tcp', 'Udp')][string]$Protocol, [Parameter(Mandatory)][int[]]$Port)
    $lines = & (Join-Path $env:SystemRoot 'System32\netstat.exe') -a -n -o
    foreach ($line in $lines) {
        if ($line -notmatch '^\s*(TCP|UDP)\s+(\S+):(\d+)\s+\S+:(\d+|\*)\s+(?:.*\s)?(\d+)\s*$') { continue }
        $kind, $address, $local, $remote, $owner = $Matches[1], $Matches[2], [int]$Matches[3], $Matches[4], [int]$Matches[5]
        if ($kind -ine $Protocol -or $Port -notcontains $local) { continue }
        if ($Protocol -eq 'Tcp' -and $remote -ne '0') { continue }
        New-PortOwner $Protocol $address.Trim('[', ']') $local $owner
    }
}

function Get-IronsightTcpIpPortOwner {
    # The same from Windows' own cmdlets, IPv4 only; nothing where they are missing.
    param([Parameter(Mandatory)][ValidateSet('Tcp', 'Udp')][string]$Protocol, [Parameter(Mandatory)][int[]]$Port, [int]$ProcessId = 0)
    $cmdlet = 'Get-NetTCPConnection'
    if ($Protocol -eq 'Udp') { $cmdlet = 'Get-NetUDPEndpoint' }
    if (-not (Get-Command $cmdlet -ErrorAction SilentlyContinue)) { return }
    $found = @()
    try { $found = @(& $cmdlet -LocalPort $Port -ErrorAction SilentlyContinue) } catch { $found = @() }
    foreach ($entry in $found) {
        if (([string]$entry.LocalAddress).Contains(':')) { continue }
        if ($Protocol -eq 'Tcp') {
            if ([int]$entry.RemotePort -ne 0) { continue }
            if ([string]$entry.State -ne 'Listen' -and [int]$entry.OwningProcess -ne $ProcessId) { continue }
        }
        New-PortOwner $Protocol ([string]$entry.LocalAddress) ([int]$entry.LocalPort) ([int]$entry.OwningProcess)
    }
}

function Get-IronsightListenerOwner {
    # Both lists together: a security program can hide listeners from one of them.
    param([Parameter(Mandatory)][ValidateSet('Tcp', 'Udp')][string]$Protocol, [Parameter(Mandatory)][int[]]$Port, [int]$ProcessId = 0)
    $seen = @{}
    foreach ($entry in @(Get-IronsightPortOwner -Protocol $Protocol -Port $Port) + @(Get-IronsightTcpIpPortOwner -Protocol $Protocol -Port $Port -ProcessId $ProcessId)) {
        $key = "$($entry.LocalAddress) $($entry.LocalPort) $($entry.OwningProcess)"
        if ($seen.ContainsKey($key)) { continue }
        $seen[$key] = $true
        $entry
    }
}

Export-ModuleMember -Function Resolve-IronsightEndpointProfile, Get-IronsightEndpointRegions, Test-IronsightOurServer, Get-IronsightStateRoot,
    Get-IronsightRelayPorts, Get-IronsightPortOwner, Get-IronsightTcpIpPortOwner, Get-IronsightListenerOwner
