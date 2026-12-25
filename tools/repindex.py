#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Replay index: one pass over every official .rep, kept on disk, so replay
questions take seconds instead of minutes.

    python3 tools/repindex.py            build or refresh the index
    python3 tools/repindex.py --stats    what is in it

For every recording: size, mtime, sha1 (duplicates are dropped), map name,
mode, the offset where its record stream starts (finding it was half of
every parse), record count, length in ms, and how many messages of each
opcode it holds in each direction.

protocol_diff.rep_records() and official_matches() use the cached offset and
sha1 by themselves. Scripts filter before parsing anything:

    import repindex
    for m in repindex.matches(mode=14):                 # Secure Point only
    for m in repindex.matches(op=0xa1, side="C"):       # recordings with a C a1
    paths = repindex.files(map="map01016")
"""
from __future__ import annotations

import argparse
import glob
import hashlib
import json
import os
import struct
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
INDEX_PATH = os.environ.get("REPLAY_INDEX", "replay_index.json")
ROOTS = ("recordings/**/*.rep", "game/replay/*.rep")
VERSION = 1

_cache: dict | None = None


def all_paths() -> list[str]:
    out = set()
    for pattern in ROOTS:
        out.update(glob.glob(pattern, recursive=True))
    return sorted(out)


# The official servers closed on Aug 6, 2025. Recordings dated after that
# (86 from Jul-Sep 2026 in the collection, Nov 7) were made on another,
# unofficial server: entity ids 1, 2, 0x10001 ..., no CheckSecurityPacket 6f,
# RewardInfo cd, ExtGamePacket f9, EntityAttach fa, ChallengeInfo cc, and a
# RewardInfo-like body under bb. files() leaves them out unless asked.
OFFICIAL_UNTIL = "2025-08-06"


def recorded(raw: bytes):
    """The recording's date, "YYYY-MM-DD" (the header's SYSTEMTIME at 8)."""
    try:
        y, mo, _dw, d = struct.unpack_from("<4H", raw, 8)
    except struct.error:
        return None
    return f"{y:04d}-{mo:02d}-{d:02d}" if 2015 < y < 2100 and 1 <= mo <= 12 else None


def header(raw: bytes):
    """(map name, mode) from a recording's first bytes."""
    try:
        ml = struct.unpack_from("<I", raw, 24)[0]
        if not 0 < ml < 64:
            return None, None
        return raw[28:28 + ml].decode("latin1"), struct.unpack_from("<I", raw, 28 + ml)[0]
    except struct.error:
        return None, None


def find_start(d: bytes):
    """The first offset whose u8 kind, u32 time, u16 length chain runs to the
    end of the file (protocol_diff.rep_records' search)."""
    def run(s):
        j, c = s, 0
        while j + 7 <= len(d):
            k, _t, n = struct.unpack_from("<BIH", d, j)
            if n == 0 or n > 8192 or j + 7 + n > len(d) or k > 4:
                break
            j += 7 + n
            c += 1
        return c, j
    s = 0x40
    while s < len(d):
        c, j = run(s)
        if c > 200 and j >= len(d) - 16:
            return s
        s += 1
    return None


def index_one(path: str) -> dict:
    st = os.stat(path)
    d = open(path, "rb").read()
    mp, mode = header(d)
    old = d[:4] == b"REPL" and struct.unpack_from("<I", d, 4)[0] < 20
    e = {"size": st.st_size, "mtime": int(st.st_mtime), "sha1": hashlib.sha1(d).hexdigest(),
         "map": mp, "mode": mode, "start": None, "records": 0, "ms": 0, "ops": {},
         "fmt": 16 if old else 23, "rec": recorded(d)}
    if old:
        # 2021 (header version 15 / 16): u32 time, u16 length, no kind
        # byte, server to client only (protocol_diff.find_old_start)
        sys.path.insert(0, HERE)
        import protocol_diff
        start = protocol_diff.find_old_start(d)
        if start is None:
            return e
        e["start"] = start
        recs = protocol_diff._old_records_from(d, start)
        e["records"] = len(recs)
        e["ms"] = max((t for _k, t, _p in recs), default=0)   # (a few end with older times)
        e["ops"] = dict(Counter("S%02x" % p[0] for _k, _t, p in recs if p))
        return e
    start = find_start(d)
    if start is None:
        return e
    e["start"] = start
    ops: Counter = Counter()
    j, n_rec, last = start, 0, 0
    while j + 7 <= len(d):
        k, t, n = struct.unpack_from("<BIH", d, j)
        if k in (0, 2) and n:
            ops[("S" if k == 0 else "C") + "%02x" % d[j + 7]] += 1
        if not (t > last + 600000 or t < last - 600000):
            last = t
        n_rec += 1
        j += 7 + n
    e["records"] = n_rec
    e["ms"] = last
    e["ops"] = dict(ops)
    return e


def load() -> dict:
    global _cache
    if _cache is None:
        try:
            with open(INDEX_PATH, encoding="utf-8") as fh:
                data = json.load(fh)
            _cache = data if data.get("version") == VERSION else {"version": VERSION, "files": {}}
        except (OSError, ValueError):
            _cache = {"version": VERSION, "files": {}}
    return _cache


def entry(path: str):
    """The index entry for a path, if it still describes the file on disk."""
    e = load()["files"].get(os.path.realpath(path))
    if e is None:
        return None
    try:
        st = os.stat(path)
    except OSError:
        return None
    if st.st_size != e["size"] or int(st.st_mtime) != e["mtime"]:
        return None
    return e


def build(workers: int = 2, quiet: bool = False) -> dict:
    data = load()
    files = data["files"]
    paths = [os.path.realpath(p) for p in all_paths()]
    # (entries from before the 2021 format was read have no "fmt": the
    # unreadable ones among them are indexed again)
    todo = [p for p in paths if entry(p) is None or (entry(p)["start"] is None and "fmt" not in entry(p))]
    for p in paths:                 # the recording date (added Nov 7) for older entries
        e = entry(p)
        if e is not None and "rec" not in e:
            with open(p, "rb") as fh:
                e["rec"] = recorded(fh.read(24))
    for gone in set(files) - set(paths):
        del files[gone]
    if not quiet:
        print(f"{len(paths)} recordings, {len(todo)} to index", file=sys.stderr)
    with ProcessPoolExecutor(max_workers=workers) as ex:
        for i, (p, e) in enumerate(zip(todo, ex.map(index_one, todo, chunksize=4))):
            files[p] = e
            if not quiet and (i + 1) % 50 == 0:
                print(f"  {i + 1}/{len(todo)}", file=sys.stderr)
    tmp = INDEX_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, separators=(",", ":"))
    os.replace(tmp, INDEX_PATH)
    return data


def files(mode=None, map=None, op=None, side: str = "S", min_ms: int = 0, unique: bool = True,
          official: bool = True) -> list[str]:
    """Recordings matching the filters (mode int or set, map name or set,
    op: opcode the recording holds in that direction), one per sha1.
    official: only those from the official servers (dated up to
    OFFICIAL_UNTIL); False takes the later, unofficial ones too."""
    modes = {mode} if isinstance(mode, int) else set(mode) if mode is not None else None
    maps = {map} if isinstance(map, str) else set(map) if map is not None else None
    key = None if op is None else side + "%02x" % op
    seen, out = set(), []
    for p, e in sorted(load()["files"].items()):
        if e.get("start") is None or e["ms"] < min_ms:
            continue
        if official and (e.get("rec") or "") > OFFICIAL_UNTIL:
            continue
        if modes is not None and e["mode"] not in modes:
            continue
        if maps is not None and e["map"] not in maps:
            continue
        if key is not None and not e["ops"].get(key):
            continue
        if unique:
            if e["sha1"] in seen:
                continue
            seen.add(e["sha1"])
        out.append(p)
    return out


def matches(**filters):
    """protocol_diff.official_matches over the matching recordings."""
    sys.path.insert(0, HERE)
    import protocol_diff
    return protocol_diff.official_matches(files(**filters))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--stats", action="store_true")
    ap.add_argument("--workers", type=int, default=2)
    a = ap.parse_args()
    if not a.stats:
        build(a.workers)
    data = load()
    fl = data["files"]
    uniq = {e["sha1"]: e for e in fl.values() if e.get("start") is not None}
    late = sum(1 for e in uniq.values() if (e.get("rec") or "") > OFFICIAL_UNTIL)
    print(f"{len(fl)} files, {len(uniq)} distinct recordings ({late} after the official servers closed)")
    modes = Counter(e["mode"] for e in uniq.values())
    print("by mode:", dict(sorted(modes.items(), key=lambda kv: -kv[1])))
    maps = Counter(e["map"] for e in uniq.values())
    print("by map:", dict(sorted(maps.items(), key=lambda kv: -kv[1])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
