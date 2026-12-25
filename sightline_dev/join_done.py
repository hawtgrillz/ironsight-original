# SPDX-License-Identifier: AGPL-3.0-only
"""What a map's scripts have moved, for a player who joins under way: standing where it ended, not played again.

Dec 23, a player, Outpost by name: whoever joins late sees the animations again that everyone
else already had. The join catch-up (login_flow.map_catch_up) sent each part's latest start and finish. In the game a
start (run_ani_: lua_call_start_animation, mov_obj_: lua_call_move_to_object) always plays from the first frame, the
time in the message is not used, and a finish (lua_call_finish_animation) does nothing at all. So Outpost's tower fell
once more, Dam's gates opened, Tower's centre turned, each as long as it takes, for every late joiner; Dam's platforms
and Ironwork's cranes, always under way, were up to 20 s behind.

The official servers put it in the join state CA (layout: ocean_ca.py; 116 recordings):
  S1  a clip under way: object, slot (the state it goes to), event name, 1, frame, 1 = played backwards
      a move under way: ..., 0, ms so far, the place it left, the place it goes to, seconds
  S2  a move that is over: object, 0, the same two places and seconds: the object stands at the second one at once
Dam (83.rep), Ironwork (52.rep) and Bio Lab (46.rep) hold every kind; the tests rebuild those rows byte for byte. A clip
that is over goes into S1 just before its last frame, not into S2 as the official one did: in a game that has only just
loaded the map that record starts the clip over (seen on Oceanfront, Dec 22: ocean_ca.py).

join_done.json (tools/join_done_from_maps.py, from the maps' own files): for each start event its object and the clip's
last frame and rate, or the move's two places and time. A start carries the state from before: 0 goes forward (to place
b), 1 back.

Where a part is follows from its latest start and the time since; the finish isn't needed (Cloud 9's gondola has none).
In a round mode the maps start over with each round, in the official games too (the first press of a round carries state
0, after gates that were left open), so a start from an earlier round no longer counts and is not sent.

Match setting "join_done" (off unless set).
"""
from __future__ import annotations

import json
import os
import struct

from . import matchstate as _matchstate

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "join_done.json")
END_MARGIN_S = 0.1            # a clip that is over is sent this long before its end: it plays out and stands
FLAG_AT = 21                  # in a start's body: the state from before

try:
    with open(PATH, encoding="utf-8") as _fh:
        DATA = json.load(_fh)["maps"]
except (OSError, ValueError, KeyError):
    DATA = {}

# kept across a reload of the server code: (map, object) -> (start event, its state, monotonic s, round)
_S: dict = _matchstate.__dict__.setdefault("JOIN_DONE_STATE", {})


def reset() -> None:
    """A new match: nothing has moved."""
    _S.clear()


def event(msg: bytes) -> tuple[str, int]:
    """(name, state) of a 98 trigger event ("" for anything else)."""
    if msg[:1] != b"\x98" or len(msg) < 3:
        return "", 0
    end = 2 + msg[1]
    return msg[2:end].decode("latin-1"), msg[end + FLAG_AT] if len(msg) > end + FLAG_AT else 0


def part(map_id, name: str):
    return (DATA.get(str(map_id)) or {}).get(name)


def note(map_id, msgs, now: float, gen, only_new: bool = False) -> None:
    """These went to everyone at `now`. gen: the round (map_triggers' count of resets). only_new: a part this round has
    already moved keeps what it has."""
    had = {k for k, v in list(_S.items()) if v[3] == gen} if only_new else ()
    for m in msgs:
        name, state = event(m)
        p = part(map_id, name)
        if p is not None and (str(map_id), p["obj"]) not in had:
            _S[(str(map_id), p["obj"])] = (name, state, now, gen)


def _way(start: list, end: list, ms: int) -> bytes:
    """A move's two places (waypoint key, position, rotation; the one it left has no key) and its seconds."""
    return bytes(8) + struct.pack("<6f", *start[1:]) + bytes.fromhex(end[0]) + struct.pack("<7f", *end[1:], ms / 1000.0)


def row(name: str, p: dict, state: int, since: float) -> tuple[int, bytes]:
    """(section 1 or 2, record) of a part `since` seconds after its start; (0, b"") for a clip the join state can't name."""
    if p.get("swap"):
        return 0, b""
    obj, n = bytes.fromhex(p["obj"]), name.encode()
    since = max(0.0, since)
    if "last" in p:
        back = bool(state) and p["two_way"]
        frame = min(since, p["last"] / p["rate"] - END_MARGIN_S) * p["rate"]
        slot = 1 if p["two_way"] and not back else 0
        return 1, (obj + struct.pack("<IB", slot, len(n)) + n + b"\x01"
                   + struct.pack("<fB", p["last"] - frame if back else frame, back))
    # a door's events have their own direction, a move goes by its state
    back = bool(state) and not p.get("door")
    way = _way(p["b" if back else "a"], p["a" if back else "b"], p["ms"])
    if since * 1000.0 >= p["ms"]:
        return 2, obj + b"\x00" + way
    slot = state if p.get("door") else int(not back)
    return 1, obj + struct.pack("<IB", slot, len(n)) + n + b"\x00" + struct.pack("<I", int(since * 1000)) + way


def join(map_id, now: float, gen, skip=()) -> bytes:
    """The CA with every part this round has moved, where it is now (b"" for none). skip: start events that stay out."""
    s1, s2 = [], []
    for (mp, _obj), (name, state, at, g) in list(_S.items()):
        if mp != str(map_id) or g != gen or name in skip:
            continue
        section, r = row(name, part(map_id, name) or {"swap": True}, state, now - at)
        if section:
            (s1 if section == 1 else s2).append(r)
    if not s1 and not s2:
        return b""
    return b"\xca" + struct.pack("<H", len(s1)) + b"".join(s1) + struct.pack("<H", len(s2)) + b"".join(s2) + bytes(2)


def left_out(map_id, msg: bytes, gen, skip=()) -> bool:
    """A start that a joiner must not get: its part is in the CA, or it moved in an earlier round only. The start of a
    clip the CA can't name (Outpost's propellers from 170 s on, a loop) goes out as long as it is the latest."""
    name, _state = event(msg)
    if name.startswith("camshake_"):
        return True                       # the ground shook when the tower came down, not now
    p = part(map_id, name)
    if p is None or name in skip:
        return False
    had = _S.get((str(map_id), p["obj"]))
    if had is None or had[0] in skip:
        return False
    return not (p.get("swap") and had[0] == name and had[3] == gen)
