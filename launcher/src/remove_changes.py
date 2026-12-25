#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Give the game its own files back (scripts\\Remove-Ironsight.ps1 calls this).

    python3 remove_changes.py <game's folder> [--keep-others]

--keep-others: another launcher for this game is on this PC too. The large archives it downloaded stay in data; the game
doesn't read them any more, and that launcher doesn't have to load them again.

Everything comes from the copies the launcher kept beside the files when it changed them. Each thing by itself: one that
doesn't work is named, and the others are still done. Exit code 0: all of it; 1: something is left, see the lines "NOT".
Running it again does no harm.
"""
import hashlib
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
KEEP_OTHERS = "--keep-others" in sys.argv[2:]
sys.path.insert(0, HERE)

import exe_patch  # noqa: E402
import other_archives  # noqa: E402
import wpg_patch  # noqa: E402

EOS, EOS_OWN = "EOSSDK-Win64-Shipping.dll", "B0591A96E7DAA4A1031FFF1FC1FF4332285E1D38D9676C33AB32D9DA2FF8F765"
KEPT = ".pre-ironsight-player"
# An archive written anew (wpg_patch._rebuild) that was cut off half-way: it lies beside the real one under exactly these names.
HALF_WRITTEN = tuple(name + ".wpg.rebuild.tmp" for name in ("ui", "script", "sound_weapon", "weapon_option", "weapon_sw",
                                                              "map_apartment", "map_riverside"))
# The settings the launcher writes. Everything else in these files is the player's own (keys, picture, sound) and stays.
SETTINGS = {
    "config.ini": [("login", "id")],
    "ini/ironsight.ini": [("crash", "url.*"), ("vivox", "url.*"), ("bannerlink", "url.*")],
    "ini/ironsight_local.ini": [("crash", "url.*"), ("vivox", "url.*"), ("bannerlink", "url.*"), ("bannerlink", "count_.*"),
                                ("network", "ip"), ("network", "port"), ("renderer", "decal_quality")],
}


def sha256(path: str) -> str:
    with open(path, "rb") as fh:
        return hashlib.file_digest(fh, "sha256").hexdigest().upper()


def write(path: str, data: bytes) -> None:
    with open(path + ".new", "wb") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(path + ".new", path)


# ---------------------------------------------------------------- one thing each: what was done, "" for nothing

def half_written(game: str) -> str:
    gone = []
    for name in HALF_WRITTEN:
        path = os.path.join(game, "data", name)
        if os.path.isfile(path) and not os.path.islink(path):
            os.remove(path)
            gone.append(name)
    return "removed from data, half-written: " + ", ".join(gone) if gone else ""


def archives(game: str) -> str:
    said = wpg_patch.restore_others(os.path.join(game, "data"), set())
    bad = [line for line in said if "not changed" in line]
    if bad:
        raise ValueError("; ".join(bad[:5]))
    return f"{len(said)} of the game's own tables, texts and screens are back" if said else ""


def others(game: str) -> str:
    if KEEP_OTHERS:
        return "the other launcher's archives are out of the game's list" if other_archives.clean_list(game) else ""
    gone = other_archives.remove(game)
    return "removed from data: " + ", ".join(gone) if gone else ""


def program(game: str) -> str:
    exe = os.path.join(game, "ironsight.exe")
    kept = exe + ".retail"
    said = exe_patch.restore(exe)
    if sha256(exe) != exe_patch.RETAIL:
        raise ValueError("ironsight.exe is still not the game's own")
    if os.path.isfile(kept):
        os.remove(kept)
    return "ironsight.exe is the game's own again" if said == "restored" else ""


def library(game: str) -> str:
    path = os.path.join(game, EOS)
    kept = path + ".orig"
    if os.path.isfile(path) and sha256(path) == EOS_OWN:
        if os.path.isfile(kept) and sha256(kept) == EOS_OWN:
            os.remove(kept)
        return ""
    if not os.path.isfile(kept) or sha256(kept) != EOS_OWN:
        raise ValueError(f"the kept copy of {EOS} is missing or damaged")
    os.replace(kept, path)
    return EOS + " is the game's own again"


def parts(text: str) -> list:
    """[(section, key, line)] of a settings file, both in small letters; key "" for everything that sets nothing."""
    section, out = "", []
    for line in text.splitlines(keepends=True):
        head = re.match(r"(?:\xef\xbb\xbf|\ufeff)?\s*\[([^\]]*)\]", line)
        key = re.match(r"\s*([^=\[;#\s][^=]*?)\s*=", line)
        if head:
            section = head[1].strip().lower()
        out.append((section, "" if head or not key else key[1].lower(), line))
    return out


def settings_back(now: str, before: str, ours: list) -> str:
    """now, but for our settings: those are as they were before. One that wasn't there goes."""
    def is_ours(section, key):
        return bool(key) and any(section == s and re.fullmatch(k, key) for s, k in ours)
    was = {}
    for section, key, line in parts(before):
        if is_ours(section, key):
            was.setdefault((section, key), line)
    out = []
    for section, key, line in parts(now):
        if not is_ours(section, key):
            out.append(line)
        elif (section, key) in was:
            old = was.pop((section, key))
            out.append(old if old.endswith("\n") else old + "\r\n")
    # a section that wasn't there before and has nothing in it any more goes too
    known = {section for section, _key, _line in parts(before)}
    rows = parts("".join(out))
    full = {section for section, _key, line in rows if line.strip() and not line.lstrip("\ufeff\xef\xbb\xbf \t").startswith("[")}
    return "".join(line for section, _key, line in rows if section in known or section in full or not section)


def read_ini(path: str) -> tuple:
    """(text, how to write it). Every byte stays what it was, a zero byte too: once, one in the file made this put back the
    whole old file, and the player's keys were gone."""
    with open(path, "rb") as fh:
        data = fh.read()
    how = "utf-16-le" if data[:2] == b"\xff\xfe" else "latin-1"
    return data.decode(how, "surrogatepass" if how != "latin-1" else "strict"), how


def settings(game: str) -> str:
    done = []
    for name, ours in SETTINGS.items():
        path = os.path.join(game, *name.split("/"))
        kept = path + KEPT
        if not os.path.isfile(kept):
            continue
        before, how = read_ini(kept)
        new = before
        if os.path.isfile(path):                                  # only our own lines go back, the player's stay
            now, how = read_ini(path)
            new = settings_back(now, before, ours)
        write(path, new.encode(how, "surrogatepass" if how != "latin-1" else "strict"))
        os.remove(kept)
        done.append(name)
    return "settings back in " + ", ".join(done) if done else ""


STEPS = (("the program", program), ("the EOS library", library), ("half-written archives", half_written), ("the tables, texts and screens", archives),
         ("another launcher's archives", others), ("the settings", settings))


def main(argv: list) -> int:
    if not 2 <= len(argv) <= 3 or argv[2:] not in ([], ["--keep-others"]) or not os.path.isfile(os.path.join(argv[1], "ironsight.exe")):
        print("NOT done: this isn't the game's folder")
        return 2
    left = 0
    for name, step in STEPS:
        try:
            said = step(argv[1])
            print(said if said else f"Nothing to do: {name}")
        except (Exception, SystemExit) as exc:
            left = 1
            print(f"NOT done: {name}: {exc}")
    return left


if __name__ == "__main__":
    sys.exit(main(sys.argv))
