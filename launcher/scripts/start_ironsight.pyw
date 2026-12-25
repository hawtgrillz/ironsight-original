# SPDX-License-Identifier: AGPL-3.0-only
# Starts the launcher (scripts\Launch-IronsightGui.ps1) with no console window.
# Dec 5 2026: Kaspersky deleted the desktop shortcut as HEUR:Trojan.WinLNK.Agent.gen, because a
# shortcut that starts PowerShell hidden with -ExecutionPolicy Bypass is what malware shortcuts look like.
# The desktop and Start menu shortcuts now start this file with the package's own runtime\pythonw.exe
# (signed by the Python Software Foundation), and this file starts PowerShell.
#   pythonw.exe start_ironsight.pyw [-GameRoot "<game folder>"]
# Dec 23 2026: the shortcuts start the copy in PlayerClient\start (TaskbarIdentity.ps1 puts it there). That folder stays,
# while every version has a folder of its own: an icon pinned to the taskbar works after an update too. The copy reads
# current.json beside it for the installed version.
import json
import os
import re
import subprocess
import sys

CREATE_NO_WINDOW = 0x08000000
AGAIN = "\nReinstall Ironsight."


def installed(here):
    """The installed version's folder, and current.json's contents. The newest one there is, when that one is gone."""
    releases = os.path.join(os.path.dirname(here), "releases")
    try:
        with open(os.path.join(here, "current.json"), encoding="utf-8-sig") as f:
            now = json.load(f)
    except (OSError, ValueError):
        now = {}
    if not isinstance(now, dict):
        now = {}
    try:
        others = sorted(os.listdir(releases), key=lambda n: os.path.getmtime(os.path.join(releases, n)), reverse=True)
    except OSError:
        others = []
    for name in [str(now.get("release", ""))] + others:
        folder = os.path.join(releases, name)
        if re.fullmatch("[0-9a-f]{20}", name) and os.path.isfile(os.path.join(folder, "scripts", "Launch-IronsightGui.ps1")):
            return folder, now
    raise RuntimeError("No installed launcher was found in " + releases + AGAIN)


def main():
    scripts = os.path.dirname(os.path.abspath(__file__))
    game = ""
    if not os.path.isfile(os.path.join(scripts, "Launch-IronsightGui.ps1")):
        folder, now = installed(scripts)
        host = str(now.get("own_server") or "")
        if host and os.path.isfile(host):       # a server on this PC: it starts first, in this window
            python = os.path.join(folder, "runtime", "python.exe")
            return subprocess.call([python, "-I", "-B", "-X", "utf8", host, "again"], cwd=folder)
        scripts, game = os.path.join(folder, "scripts"), str(now.get("game") or "")
    gui = os.path.join(scripts, "Launch-IronsightGui.ps1")
    powershell = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                              "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    for need in (gui, powershell):
        if not os.path.isfile(need):
            raise RuntimeError("A launcher file is missing: " + need + AGAIN)
    args = [powershell, "-NoLogo", "-NoProfile", "-NonInteractive", "-STA", "-WindowStyle", "Hidden",
            "-ExecutionPolicy", "Bypass", "-File", gui]
    rest = sys.argv[1:]
    if len(rest) >= 2 and rest[0].lower() == "-gameroot" and rest[1]:
        game = rest[1]
    if game:
        args += ["-GameRoot", game]
    subprocess.Popen(args, cwd=os.path.dirname(scripts), creationflags=CREATE_NO_WINDOW, close_fds=True)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, "The Ironsight launcher could not start.\n\n" + str(exc),
                                             "Ironsight", 0x10)
        except Exception:
            pass
        sys.exit(1)
