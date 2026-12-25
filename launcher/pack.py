#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Put a changed launcher into a working package.

    python3 launcher/pack.py <unzipped Ironsight-Original folder> [--dll <EOSSDK-Win64-Shipping.dll>] [--exe <ironsight.exe>]

Copies this folder's scripts and programs over the ones in the unzipped ZIP, writes the hashes the launcher checks into the
scripts, and writes the list of files (MANIFEST.sha256) anew. The ZIP is needed because it holds what this repository
doesn't: Python for Windows and the changed copies of the game's tables, texts and screens.

--dll   the EOS library, if you built it yourself (eos_standin/README.md)
--exe   the game's own, unchanged ironsight.exe: needed only if you changed PATCHES in src/exe_patch.py
"""
import argparse
import hashlib
import os
import re
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
NOT_PACKED = {"pack.py", "README.md"}
SCRIPTS = ("Prepare-IronsightGame.ps1", "Install-IronsightPlayer.ps1", "Launch-IronsightAccount.ps1", "Start-RetailLab.ps1")
TOP_LINE = "# The files of this launcher and their SHA-256. The installer goes on only if all of them are there and unchanged."


def sha(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest().upper()


def read(path):
    with open(path, encoding="utf-8", newline="") as fh:
        return fh.read()


def write(path, text):
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)


def new_hash(package, name, earlier, new):
    """The value of $name everywhere in the scripts; the one before joins the list $earlier in Prepare."""
    prepare = os.path.join(package, "scripts", SCRIPTS[0])
    old = re.search(r"\$%s = \(\s*'([0-9A-F]{64})'" % name, read(prepare)).group(1)
    if old == new:
        return
    for script in SCRIPTS:
        path = os.path.join(package, "scripts", script)
        text = read(path).replace(old, new)
        text = re.sub(r"(\$%s = @\((\r?\n))" % earlier, lambda m: f"{m.group(1)}  '{old}',{m.group(2)}", text, count=1)
        write(path, text)


def new_exe(package, exe):
    """What the game's program looks like after src/exe_patch.py."""
    path = os.path.join(package, "src", "exe_patch.py")
    text = read(path)
    space = {"__name__": "exe_patch"}
    exec(compile(text, path, "exec"), space)
    with open(exe, "rb") as fh:
        data = fh.read()
    if hashlib.sha256(data).hexdigest().upper() != space["RETAIL"]:
        sys.exit("--exe is not the game's own ironsight.exe (a launcher keeps it as ironsight.exe.retail)")
    done = hashlib.sha256(space["patched_from"](data)).hexdigest().upper()
    old = space["EXPECTED"]
    if done != old:
        text = text.replace(f'EXPECTED = "{old}"', f'EXPECTED = "{done}"')
        write(path, text.replace("OLD_PATCHED = {", f'OLD_PATCHED = {{"{old}",\n               ', 1))
        new_hash(package, "expectedPatchedExeHash", "priorPatchedExeHashes", done)


def main():
    ask = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ask.add_argument("package")
    ask.add_argument("--dll")
    ask.add_argument("--exe")
    said = ask.parse_args()
    package = os.path.abspath(said.package)
    if not os.path.isfile(os.path.join(package, "MANIFEST.sha256")):
        sys.exit(f"{package} is not an unzipped Ironsight-Original folder")
    for folder, inside, names in os.walk(HERE):
        inside[:] = [d for d in inside if d not in ("eos_standin", "__pycache__")]
        for name in names:
            rel = os.path.relpath(os.path.join(folder, name), HERE)
            if rel not in NOT_PACKED:
                os.makedirs(os.path.dirname(os.path.join(package, rel)), exist_ok=True)
                shutil.copyfile(os.path.join(folder, name), os.path.join(package, rel))
    dll = os.path.join(package, "patch", "EOSSDK-Win64-Shipping.dll")
    if said.dll:
        shutil.copyfile(said.dll, dll)
    new_hash(package, "expectedProxyHash", "priorReviewedProxyHashes", sha(dll))
    if said.exe:
        new_exe(package, said.exe)
    files = []
    for folder, inside, names in os.walk(package):
        if os.path.basename(folder) == "__pycache__":
            shutil.rmtree(folder)
            inside[:] = []
            continue
        files += [os.path.relpath(os.path.join(folder, n), package).replace(os.sep, "/") for n in names]
    lines = [TOP_LINE] + [f"{sha(os.path.join(package, f))} *{f}" for f in sorted(files, key=str.encode) if f != "MANIFEST.sha256"]
    write(os.path.join(package, "MANIFEST.sha256"), "\r\n".join(lines) + "\r\n")
    print(f"{len(files) - 1} files. Start Play alone.cmd in {package}")


if __name__ == "__main__":
    main()
