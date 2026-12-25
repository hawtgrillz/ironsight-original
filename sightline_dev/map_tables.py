# SPDX-License-Identifier: AGPL-3.0-only
"""The maps' spawn points and breakable objects (spawn_groups.json, map_objects.json; tools/make_map_tables.py writes both
from the game's level files and the official recordings, and says how).

spawns()             {"<map id>": {"base": {"0": NAF's start, "1": EDEN's}, "base_extra": the same for the points other
                     modes and later stages use, "respawn": both teams' shared points, "ffa": the level's third group}}
                     Starts are the level's own spots; the shared and third-group points are moved by the respawn shift,
                     as the official servers put a respawning player down.
objects_message(m)   the C0 the official server sent before JoinGame: every breakable of the map with its health
full_health(m)       {8-byte object key: health}
"""
from __future__ import annotations

import json
import os
import struct

HERE = os.path.dirname(os.path.abspath(__file__))
SPAWNS_PATH = os.path.join(HERE, "spawn_groups.json")
OBJECTS_PATH = os.path.join(HERE, "map_objects.json")
_SPAWNS: dict = {}
_OBJECTS: dict = {}


def _read(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def object_key(name: str) -> bytes:
    """An object's 8-byte key: its name, packed (tools/objkeys.py)."""
    v = len(name) << 60
    for i, c in enumerate(name):
        v |= (ord(c) - 97 if "a" <= c <= "z" else 26 + ord(c) - 48 if "0" <= c <= "9" else 36) << (54 - 6 * i)
    return v.to_bytes(8, "little")


def spawns() -> dict:
    if not _SPAWNS:
        data = _read(SPAWNS_PATH)
        dx, dy, dz = data.get("respawn_shift") or (0, 0, 0)
        for name, row in (data.get("levels") or {}).items():
            back = {k: [[x + dx, y + dy, z + dz] for x, y, z in row.get(k, [])] for k in ("shared", "anyone")}
            _SPAWNS[str(data["ids"][name])] = {
                "base": {"0": row.get("naf", []), "1": row.get("eden", [])},
                "base_extra": {"0": row.get("naf_more", []), "1": row.get("eden_more", [])},
                "respawn": back["shared"], "ffa": back["anyone"]}
    return _SPAWNS


def full_health(map_id) -> dict:
    if not _OBJECTS:
        data = _read(OBJECTS_PATH)
        for name, row in (data.get("levels") or {}).items():
            _OBJECTS[str(data["ids"][name])] = {object_key(o): float(hp) for o, hp in row.items()}
    return _OBJECTS.get(str(map_id), {})


def objects_message(map_id) -> bytes | None:
    row = full_health(map_id)
    if not row:
        return None
    return b"\xc0" + struct.pack("<I", len(row)) + b"".join(k + struct.pack("<f", hp) for k, hp in row.items())
