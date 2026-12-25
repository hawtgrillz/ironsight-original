#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Archives that another launcher for this game (the Ironsight Revival's) put into the game: out of the game's list, and out of
its data folder when this launcher is removed. This launcher adds none.

    python3 other_archives.py <game>               take them out of the list; the files stay for that launcher
    python3 other_archives.py <game> --remove      and delete the files

The game reads the archives that stand in ini\\ironsight.ini, [Core] packages=. With the other launcher's in front of them it
would show that launcher's guns, maps and pictures. Theirs are called revival or revival_<something>; z0 to z9 and creator_1 are
its test maps. Everything else in the list stays as it is.
"""
import os
import re
import sys

THEIRS = re.compile(r"revival(_[a-z0-9_]{1,40})?|z[0-9]|creator_[0-9]{1,2}")
LIST = re.compile(r"(\s*packages\s*=\s*)([^\r\n]*)(\r?\n?)", re.I)


def change_list(text: str) -> str:
    """ironsight.ini without them."""
    lines, section = text.splitlines(keepends=True), ""
    for n, line in enumerate(lines):
        head = re.match(r"\s*\[([^\]]*)\]", line)
        if head:
            section = head[1].strip().lower()
        found = LIST.fullmatch(line) if section == "core" else None
        if not found:
            continue
        there = found[2].split(",")
        stay = [part for part in there if not THEIRS.fullmatch(part.strip().lower())]
        if len(stay) == len(there):
            return text
        lines[n] = found[1] + ",".join(part for part in stay if part.strip()) + found[3]
        return "".join(lines)
    raise ValueError("ini\\ironsight.ini has no list of archives")


def clean_list(game: str) -> bool:
    ini = os.path.join(game, "ini", "ironsight.ini")
    with open(ini, encoding="latin-1", newline="") as fh:
        text = fh.read()
    new = change_list(text)
    if new == text:
        return False
    with open(ini + ".new", "w", encoding="latin-1", newline="") as fh:
        fh.write(new)
    os.replace(ini + ".new", ini)
    return True


def remove(game: str) -> list:
    """First out of the list, then the files. Their names."""
    clean_list(game)
    data, gone = os.path.join(game, "data"), []
    for file in sorted(os.listdir(data)):
        name, end = os.path.splitext(file.lower())
        if end == ".wpg" and THEIRS.fullmatch(name):
            os.remove(os.path.join(data, file))
            gone.append(file)
    return gone


def main(argv: list) -> int:
    if len(argv) == 3 and argv[2] == "--remove":
        gone = remove(argv[1])
        print("removed " + ", ".join(gone) if gone else "nothing to remove")
    elif len(argv) == 2:
        print("another launcher's archives are out of the game's list" if clean_list(argv[1]) else "nothing to do")
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
