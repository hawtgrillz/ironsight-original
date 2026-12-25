# SPDX-License-Identifier: AGPL-3.0-only
"""Puts the game's own menus back in data\\ui.wpg (Start-RetailLab.ps1, at Play).

    python ui_restore.py <game>\\data\\ui.wpg

Launchers of Dec 1-3 2026 could change the menus' look at Play; Dec 3's took that out again. They kept the bytes they
replaced in <ui.wpg>.reskin: an RPKG of them, plus __applied__.json (entry -> SHA-256 of what was written). Every entry
that still holds what was written gets its own bytes back, one that a launcher update replaced since is left as it is,
and the file goes. On any error the archive is left as it was.
"""
from __future__ import annotations

import hashlib
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import wpg_patch  # noqa: E402

ENTRY = 140


def read_index(data: bytes) -> list:
    if data[:4] != b"RPKG":
        raise ValueError("not an RPKG archive")
    out = []
    for i in range(struct.unpack_from("<I", data, 136)[0]):
        o = 140 + ENTRY * i
        out.append((data[o:o + 128].split(b"\0")[0].decode("latin-1"), *struct.unpack_from("<II", data, o + 128)))
    return out


def rebuilt(data: bytes, index: list, repl: dict) -> bytes:
    """the archive with these entries' bytes, every entry back to back"""
    head, parts, at = bytearray(data[:140 + ENTRY * len(index)]), [], 140 + ENTRY * len(index)
    for i, (name, off, size) in enumerate(index):
        part = repl.get(name, data[off:off + size])
        struct.pack_into("<II", head, 140 + ENTRY * i + 128, at, len(part))
        parts.append(part)
        at += len(part)
    return bytes(head) + b"".join(parts)


def restore(path: str) -> str:
    kept_path = path + ".reskin"
    if not os.path.isfile(kept_path):
        return "nothing to restore"
    with open(kept_path, "rb") as fh:
        raw = fh.read()
    kept = {name: raw[off:off + size] for name, off, size in read_index(raw)}
    written = json.loads(kept.pop("__applied__.json", b"{}").decode("utf-8"))
    with open(path, "rb") as fh:
        data = fh.read()
    index = read_index(data)
    repl = {name: kept[name] for name, off, size in index if name in kept
            and written.get(name) == hashlib.sha256(data[off:off + size]).hexdigest().upper()}
    if repl:
        tmp = path + ".restore.tmp"
        with open(tmp, "wb") as fh:
            fh.write(rebuilt(data, index, repl))
            fh.flush()
            os.fsync(fh.fileno())
        wpg_patch.check_layout(tmp)
        os.replace(tmp, path)
    os.remove(kept_path)
    return "%d entries restored" % len(repl)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(2)
    try:
        print(restore(sys.argv[1]))
    except Exception as exc:                         # one line for the launcher's log
        print("%s: %s" % (type(exc).__name__, exc), file=sys.stderr)
        sys.exit(1)
