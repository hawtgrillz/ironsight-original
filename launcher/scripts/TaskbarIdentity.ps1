# SPDX-License-Identifier: AGPL-3.0-only
# (Dec 23, a player: "never thought about changing the PowerShell icon?") The launcher's own identity
# for Windows' taskbar. The window runs in powershell.exe: without this Windows files it under PowerShell, and "Pin to
# taskbar" pins PowerShell. With an ID of its own on the process, the window and the shortcuts, the taskbar shows the
# launcher and pins the launcher.
# A pinned icon is a copy of the shortcut, and every version is a new folder. So the shortcuts start PlayerClient\start,
# which stays: Python's own signed starter, start_ironsight.pyw and current.json with the installed version. Icons that are
# pinned already are never touched.
# Everything here is cosmetic: a failure leaves the launcher as it was.
$taskbarId = 'IronsightOriginal.Launcher'
$taskbarName = 'Ironsight Original'

function Initialize-TaskbarIdentity {
  if ('IronsightTaskbar.Shell' -as [type]) { return }
  Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using System.Runtime.InteropServices.ComTypes;

namespace IronsightTaskbar {
  [StructLayout(LayoutKind.Sequential, Pack = 4)]
  public struct Key {
    public Guid Format;
    public uint Id;
    public Key(uint id) { Format = new Guid("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3"); Id = id; }
  }

  [StructLayout(LayoutKind.Sequential)]
  public struct Variant {
    public ushort Type;
    public ushort R1, R2, R3;
    public IntPtr Value;
    public IntPtr Rest;
  }

  [ComImport, Guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  public interface IPropertyStore {
    void GetCount(out uint count);
    void GetAt(uint index, out Key key);
    void GetValue(ref Key key, out Variant value);
    void SetValue(ref Key key, ref Variant value);
    void Commit();
  }

  public static class Shell {
    [DllImport("shell32.dll", PreserveSig = false)]
    static extern void SetCurrentProcessExplicitAppUserModelID([MarshalAs(UnmanagedType.LPWStr)] string id);
    [DllImport("shell32.dll", PreserveSig = false)]
    static extern void SHGetPropertyStoreForWindow(IntPtr window, ref Guid iid, [MarshalAs(UnmanagedType.Interface)] out IPropertyStore store);
    [DllImport("ole32.dll")]
    static extern int PropVariantClear(ref Variant value);

    const uint RelaunchCommand = 2, RelaunchIcon = 3, RelaunchName = 4, AppId = 5;
    const ushort Text = 31;
    static IntPtr shown = IntPtr.Zero;

    static void Set(IPropertyStore store, uint id, string text) {
      var key = new Key(id);
      var value = new Variant();
      if (text != null) { value.Type = Text; value.Value = Marshal.StringToCoTaskMemUni(text); }
      try { store.SetValue(ref key, ref value); } finally { PropVariantClear(ref value); }
    }

    static string Get(IPropertyStore store, uint id) {
      var key = new Key(id);
      Variant value;
      store.GetValue(ref key, out value);
      try { return value.Type == Text ? Marshal.PtrToStringUni(value.Value) : ""; } finally { PropVariantClear(ref value); }
    }

    public static void SetProcess(string id) { SetCurrentProcessExplicitAppUserModelID(id); }

    static IPropertyStore OfWindow(IntPtr window) {
      var iid = new Guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99");
      IPropertyStore store;
      SHGetPropertyStoreForWindow(window, ref iid, out store);
      return store;
    }

    public static string ReadWindow(IntPtr window, uint id) {
      var store = OfWindow(window);
      try { return Get(store, id); } finally { Marshal.ReleaseComObject(store); }
    }

    // what "Pin to taskbar" pins when no shortcut with this ID is there
    public static void SetWindow(IntPtr window, string id, string command, string name, string icon) {
      var store = OfWindow(window);
      try {
        Set(store, RelaunchCommand, command);
        Set(store, RelaunchName, name);
        Set(store, RelaunchIcon, icon);
        Set(store, AppId, id);
        shown = window;
      } finally { Marshal.ReleaseComObject(store); }
    }

    // Windows wants a window's properties taken off before the window goes
    public static void ClearWindow() {
      if (shown == IntPtr.Zero) { return; }
      var store = OfWindow(shown);
      shown = IntPtr.Zero;
      try {
        foreach (uint id in new uint[] { RelaunchCommand, RelaunchName, RelaunchIcon, AppId }) { Set(store, id, null); }
      } finally { Marshal.ReleaseComObject(store); }
    }

    // the ID on a shortcut file; false when it has it already (nothing written)
    public static bool SetShortcut(string path, string id) {
      object link = Activator.CreateInstance(Type.GetTypeFromCLSID(new Guid("00021401-0000-0000-C000-000000000046")));
      try {
        var file = (IPersistFile)link;
        file.Load(path, 2);
        var store = (IPropertyStore)link;
        if (Get(store, AppId) == id) { return false; }
        Set(store, AppId, id);
        store.Commit();
        file.Save(path, true);
        return true;
      } finally { Marshal.ReleaseComObject(link); }
    }
  }
}
'@
}

function Set-ProcessTaskbarId {
  # before the first window of this process
  try {
    Initialize-TaskbarIdentity
    [IronsightTaskbar.Shell]::SetProcess($taskbarId)
  }
  catch { }
}

function Get-TaskbarPlace {
  # the desktop and Start menu shortcuts of this launcher that exist, by their name
  foreach ($folder in @([Environment+SpecialFolder]::DesktopDirectory, [Environment+SpecialFolder]::Programs)) {
    $directory = [Environment]::GetFolderPath($folder)
    if ([string]::IsNullOrWhiteSpace($directory)) { continue }
    $path = Join-Path $directory ($taskbarName + '.lnk')
    if (Test-Path -LiteralPath $path -PathType Leaf) { $path }
  }
}

function Test-StartsLauncherIn {
  # does this shortcut start the launcher from this folder (a version, all versions, or the folder that stays)?
  param($Shortcut, [string]$Folder)
  $text = [string]$Shortcut.TargetPath + ' ' + [string]$Shortcut.Arguments
  return ($text.IndexOf($Folder.TrimEnd('\', '/') + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase) -ge 0 -and
    $text -match '(?i)start_ironsight\.pyw|Launch-IronsightGui\.ps1|ironsight_host\.py')
}

function Test-SameFile {
  param([string]$One, [string]$Other)
  if (!(Test-Path -LiteralPath $Other -PathType Leaf)) { return $false }
  $sha = [Security.Cryptography.SHA256]::Create()
  try {
    return [BitConverter]::ToString($sha.ComputeHash([IO.File]::ReadAllBytes($One))) -ceq
      [BitConverter]::ToString($sha.ComputeHash([IO.File]::ReadAllBytes($Other)))
  }
  finally { $sha.Dispose() }
}

function Copy-LauncherStart {
  # the starter's few files into the folder that stays; all of them or none (one may be running)
  param([string]$PackageRoot, [string]$StartRoot)
  $files = [ordered]@{ 'start_ironsight.pyw' = Join-Path $PackageRoot 'scripts\start_ironsight.pyw' }
  foreach ($pattern in @('python.exe', 'pythonw.exe', 'python3*.dll', 'python3*.zip', 'python3*._pth', 'vcruntime140*.dll', '_ctypes.pyd', 'libffi-*.dll')) {
    foreach ($file in @(Get-ChildItem -LiteralPath (Join-Path $PackageRoot 'runtime') -Filter $pattern -File)) { $files[$file.Name] = $file.FullName }
  }
  foreach ($icon in @(Get-ChildItem -LiteralPath (Join-Path $PackageRoot 'client') -Filter '*.ico' -File -ErrorAction SilentlyContinue | Select-Object -First 1)) {
    $files['launcher.ico'] = $icon.FullName
  }
  if (!(Test-Path -LiteralPath $StartRoot -PathType Container)) { $null = New-Item -ItemType Directory -Path $StartRoot -Force }
  $changed = @($files.Keys | Where-Object { !(Test-SameFile -One $files[$_] -Other (Join-Path $StartRoot $_)) })
  foreach ($name in $changed) {
    $place = Join-Path $StartRoot $name
    if (Test-Path -LiteralPath $place -PathType Leaf) { [IO.File]::Open($place, 'Open', 'ReadWrite', 'None').Dispose() }
  }
  foreach ($name in $changed) { [IO.File]::Copy($files[$name], (Join-Path $StartRoot $name), $true) }
}

function Update-LauncherShortcut {
  # The desktop and Start menu shortcuts start the folder that stays and carry the launcher's ID; each file is changed in
  # place. Returns how the launcher is started, or nothing when this isn't the installed version (an older one that is
  # still running, a folder somebody unpacked).
  param([Parameter(Mandatory = $true)][string]$PackageRoot, [Parameter(Mandatory = $true)][string]$GameRoot)
  try {
    $PackageRoot = [IO.Path]::GetFullPath($PackageRoot).TrimEnd('\', '/')
    $release = Split-Path -Leaf $PackageRoot
    if ($release -notmatch '^[0-9a-f]{20}$') { return }
    $releases = Split-Path -Parent $PackageRoot
    $startRoot = Join-Path (Split-Path -Parent $releases) 'start'
    $statePath = Join-Path $startRoot 'current.json'
    $known = $null
    try { $known = [IO.File]::ReadAllText($statePath) | ConvertFrom-Json } catch { }
    $knownRelease = ''
    $ownServer = ''
    if ($null -ne $known) {
      if ($known.PSObject.Properties['release']) { $knownRelease = [string]$known.release }
      if ($known.PSObject.Properties['own_server']) { $ownServer = [string]$known.own_server }
    }
    # the desktop shortcut (the Start menu's without one) says which version is installed: the installer and an update
    # point it at the version's own folder, and here it moves on to the folder that stays
    $shell = New-Object -ComObject WScript.Shell
    $places = @(Get-TaskbarPlace)
    if ($places.Count -eq 0) {
      if ($knownRelease -cne $release) { return }
    } else {
      $first = $shell.CreateShortcut($places[0])
      if (Test-StartsLauncherIn -Shortcut $first -Folder $PackageRoot) {
        $ownServer = ''
        $match = [regex]::Match([string]$first.Arguments, '(?i)"([^"]*ironsight_host\.py)"')
        if ($match.Success) { $ownServer = $match.Groups[1].Value }
      } elseif (!(Test-StartsLauncherIn -Shortcut $first -Folder $startRoot) -or $knownRelease -cne $release) { return }
    }
    try { if ($knownRelease -cne $release) { Copy-LauncherStart -PackageRoot $PackageRoot -StartRoot $startRoot } } catch { }   # the files there go on working
    $starter = Join-Path $startRoot $(if ($ownServer) { 'python.exe' } else { 'pythonw.exe' })
    $script = Join-Path $startRoot 'start_ironsight.pyw'
    if (!(Test-Path -LiteralPath $starter -PathType Leaf) -or !(Test-Path -LiteralPath $script -PathType Leaf)) { return }
    $now = [ordered]@{ release = $release; game = $GameRoot; own_server = $ownServer } | ConvertTo-Json
    if (!(Test-Path -LiteralPath $statePath -PathType Leaf) -or [IO.File]::ReadAllText($statePath) -cne $now) {
      [IO.File]::WriteAllText($statePath, $now, [Text.UTF8Encoding]::new($false))
    }
    $icon = Join-Path $startRoot 'launcher.ico'
    if (!(Test-Path -LiteralPath $icon -PathType Leaf)) { $icon = Join-Path $GameRoot 'ironsight.exe' }
    $start = [pscustomobject]@{ TargetPath = $starter; Arguments = '"' + $script + '"'; WorkingDirectory = $startRoot; IconLocation = "$icon,0" }
    foreach ($path in $places) {
      try {
        $shortcut = $shell.CreateShortcut($path)
        if (!(Test-StartsLauncherIn -Shortcut $shortcut -Folder $releases) -and !(Test-StartsLauncherIn -Shortcut $shortcut -Folder $startRoot)) { continue }
        $differs = $false
        foreach ($name in @('TargetPath', 'Arguments', 'WorkingDirectory', 'IconLocation')) {
          if ([string]$shortcut.$name -cne [string]$start.$name) {
            $shortcut.$name = [string]$start.$name
            $differs = $true
          }
        }
        if ($differs) { $shortcut.Save() }
        Initialize-TaskbarIdentity
        $null = [IronsightTaskbar.Shell]::SetShortcut($path, $taskbarId)
      }
      catch { }   # this one stays as it is
    }
    return $start
  }
  catch { }
}

function Set-WindowTaskbarIdentity {
  # what "Pin to taskbar" on the running launcher pins; $Start is Update-LauncherShortcut's answer
  param([Parameter(Mandatory = $true)]$Form, $Start)
  try {
    if ($null -eq $Start) { return }
    Initialize-TaskbarIdentity
    $Form.Add_HandleDestroyed({ try { [IronsightTaskbar.Shell]::ClearWindow() } catch { } })
    [IronsightTaskbar.Shell]::SetWindow($Form.Handle, $taskbarId,
      ('"' + $Start.TargetPath + '" ' + $Start.Arguments), $taskbarName, [string]$Start.IconLocation)
  }
  catch { }
}
