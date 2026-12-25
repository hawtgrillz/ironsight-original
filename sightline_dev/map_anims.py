# SPDX-License-Identifier: AGPL-3.0-only
"""Animated map objects kept in step: AllAnimationInfo cb (an earlier decision,
the owner, Nov 7; a player).

The official server sent every player cb at the round start (every value
0) and then every 10 s, on every map but four: for each animated object of
the map, its 8-byte object id, a kind byte and a value. The game's handler
(scene vtable slot +0x210, 0x1403112a0) reads them in a loop:

    u64 object id, u8 kind, then kind 1: f32 = the animation's current
    time (set on the object's playing track, 0x14044f2b0: track +0x24, only
    while it plays); kind 0: u32 ms (x 0.001 into object +0x58).

Ours never sent it, so each game ran the map's animations (Oceanfront's
cranes and containers, Titan's silo doors, fans, flags...) from whenever it
had loaded the map: two players' games, and a late joiner's, showed them
at different points, and what one player saw cover another didn't.

map_anims.json (tools/map_anims_from_replays.py) holds each map's objects
and how their time ran in the official recordings, fitted from consecutive
values (~10 s apart): time = g(rate x seconds since the round start), g =
lin (no loop), wrap (loop of L), ping (back and forth over L), or a
constant. Only objects whose values fitted (95 %+ of the pairs) are sent;
the rest keep running on their own, as before.
"""
from __future__ import annotations

import json
import math
import os
import struct

from . import matchstate as _matchstate

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "map_anims.json")
PERIOD = 10.0          # s between syncs (official: 9.99-10.03 s apart)

try:
    with open(PATH, encoding="utf-8") as _fh:
        DATA = json.load(_fh).get("maps", {})
except (OSError, ValueError):
    DATA = {}

# Objects whose time runs from one of the map's own events, not from the
# round start. Bio Lab's train (Nov 10, the "Invisible Train" squashed them
# 7:30 in): its object (00b069648300d184) was fitted as a plain line (lin,
# 30 x seconds), so from the second run on every sync put it past the end of
# its 106 s animation, out of sight, while its kill volumes (hazards.py,
# run from run_ani_train_anima1) still came through the station. The
# official server sent 30 x the seconds since the latest
# run_ani_train_anima1 (within 0.03 s in 35 recordings; runs 121.0 s apart)
# and left it out of the cb while the train waited between runs. "since":
# the event; "play": seconds the animation runs (after that: not sent).
# Outpost's two wind turbines (Nov 10): outpost.trg starts
# wind_propeller01_start.bea (5,101 frames, no loop) on run_ani_t_pro01ma1 /
# t_pro02ma1 at the round start, and wind_propeller01_ani.bea (101 frames,
# looped) on run_ani_t_pro01_ema1 / t_pro02_ema1 170 s in. Fitted as a wrap
# of 5,100 frames, ours started the first one over every 170 s and gave the
# looped spin its times; the official cb sent 30 x the seconds since the
# start (8 of 8 recordings) and left both out once it ended (from 180 s).
# Checked the same way (tools: every object's value over whole matches): the
# rest follow the round start's clock, as fitted.
# Oceanfront's ship and crane run (Nov 11): fitted as plain lines,
# ours went on past their ends for the whole match (and to late joiners),
# while the official cb sent 30 x the seconds since run_ani_start_anima2 /
# run_ani_start_ani2ma1 (within 0.05 s, 247 and 611 entries) and none after
# them (at most 70.2 s of the ship's 73 s, 180.4 s of the crane's 185 s).
EVENT_OBJECTS = {"1015": {"00b069648300d184": {"since": b"run_ani_train_anima1", "rate": 30.0, "play": 106.0}},
                 "1011": {"0000009b463ad163": {"since": b"run_ani_t_pro01ma1", "rate": 30.0, "play": 170.0},
                          "0000009c463ad163": {"since": b"run_ani_t_pro02ma1", "rate": 30.0, "play": 170.0}},
                 "1007": {"0000009ba6915160": {"since": b"run_ani_start_anima2", "rate": 30.0, "play": 73.0},
                          "00d2006403108293": {"since": b"run_ani_start_ani2ma1", "rate": 30.0, "play": 185.0}}}
for _mp, _objs in EVENT_OBJECTS.items():
    for _o in DATA.get(_mp, []):
        if _o.get("id") in _objs:
            _o.update(_objs[_o["id"]])
            _o["g"] = "since"

# The cb's other kind (0): a u32 of milliseconds, for objects the players'
# presses move (Nov 11: a player). Official, every cb entry of Discovery's two cable cars
# (686 in 63 recordings) was kind 0 with the ms since its
# mov_obj_cable_<a|b>_trmo1 (to within 0.1 s), sent from the next 10 s tick
# while it ran (at most 27,954 ms), none between runs; Skypark's gondola
# (128) the same from mov_obj_t_gon1mo1 (at most 14,665 ms). Ours sent no cb
# on either map. "play": seconds after the event the entry is sent.
# (map_anims_events, off unless set.) Each car's own run (Dec 18, hide.trg move_to_object):
# cable_a 23 s, cable_b 28 s (the 27,954 ms above was cable_b's; cable_a's recorded chain ends at 23.1 s).
KIND0_OBJECTS = {"1016": {"00000424b1048070": {"since": b"mov_obj_cable_b_trmo1", "play": 28.0},
                          "00000024b1048070": {"since": b"mov_obj_cable_a_trmo1", "play": 23.0}},
                 "1005": {"00000000b0358e41": {"since": b"mov_obj_t_gon1mo1", "play": 15.0}}}
_S0: dict = {"on": False}        # login_flow sets "on" from map_anims_events


def objects(map_id) -> list:
    objs = DATA.get(str(map_id)) or []
    if _S0.get("loops_off"):
        # (Dec 23, "round_map_restart") from the second round on the official sync held only what the map's script or a press
        # moved: fans, flags and belts had stopped with the round, in the games too (15 of 16 recordings on maps that
        # start over; on the four that run on they stayed in it)
        objs = [o for o in objs if o.get("g") == "since"]
    if _S0.get("on"):
        extra = [dict(o, id=i, g="since", kind=0, rate=1.0) for i, o in (KIND0_OBJECTS.get(str(map_id)) or {}).items()]
        if extra:
            return list(objs) + extra
    return objs

# kept across a reload of the server code (login_flow reloads this module)
_S: dict = _matchstate.__dict__.setdefault("MAP_ANIMS_STATE", {"map": None, "live_at": None, "sent": -1})
_S.setdefault("events", {})       # event name -> when the map's scripts last sent it (on_sent)


def value(obj: dict, seconds: float) -> float:
    """An object's animation time `seconds` after the round start."""
    g = obj.get("g")
    if g == "const":
        return float(obj.get("v", 0.0))
    x = float(obj.get("rate", 30.0)) * max(0.0, seconds)
    L = float(obj.get("L") or 0.0)
    if g == "wrap" and L > 0:
        return math.fmod(x, L)
    if g == "ping" and L > 0:
        m = math.fmod(x, 2 * L)
        return m if m <= L else 2 * L - m
    return x


def since_value(map_id, obj: dict, now: float | None):
    """An event-timed object's time now, or None while it isn't playing (not
    sent: the official cb left Bio Lab's train out between its runs)."""
    if now is None or _S.get("map") not in (None, map_id):
        return None
    t = (_S.get("events") or {}).get(obj["since"])
    if t is None or not 0.0 <= now - t < float(obj.get("play", 0.0)):
        return None
    return float(obj.get("rate", 30.0)) * (now - t)


def msg(map_id, seconds: float, now: float | None = None) -> bytes | None:
    """AllAnimationInfo cb for the map's objects at that time (None: no
    objects). now: the clock for the event-timed objects (EVENT_OBJECTS)."""
    objs = objects(map_id)
    if not objs:
        return None
    out = [b"\xcb"]
    for o in objs:
        if o.get("g") == "since":
            v = since_value(map_id, o, now)
            if v is None:
                continue
            if o.get("kind") == 0:
                out.append(bytes.fromhex(o["id"]) + b"\x00" + struct.pack("<I", min(0xFFFFFFFF, int(round(v * 1000.0)))))
                continue
        else:
            v = 0.0 if seconds <= 0 else value(o, seconds)
        out.append(bytes.fromhex(o["id"]) + b"\x01" + struct.pack("<f", v))
    return b"".join(out) if len(out) > 1 else None


def on_sent(map_id, msgs, now: float) -> None:
    """The map's scripts sent msgs: note when each event-timed object's event went."""
    wanted = {o["since"] for o in objects(map_id) if o.get("g") == "since"}
    if not wanted:
        return
    if _S.get("map") != map_id:
        _S.update(map=map_id, live_at=None, sent=-1, events={})
    for m in msgs:
        if m[:1] == b"\x98" and len(m) > 2 and m[2:2 + m[1]] in wanted:
            _S.setdefault("events", {})[m[2:2 + m[1]]] = now


def reset(map_id=None) -> None:
    _S.update(map=map_id, live_at=None, sent=-1, events={})


def tick(map_id, live_at, send, now: float) -> int:
    """At the round start (all 0) and every PERIOD after it, the map's
    objects' times to everyone (send(list)). Returns the number sent (0/1)."""
    if live_at is None or now < live_at or not objects(map_id):
        return 0
    if _S["map"] != map_id or _S["live_at"] != live_at:
        _S.update(map=map_id, live_at=live_at, sent=-1)
    n = int((now - live_at) // PERIOD)
    if n <= _S["sent"]:
        return 0
    _S["sent"] = n
    m = msg(map_id, n * PERIOD if n > 0 else 0.0, now)
    if m is None:
        return 0
    send([m])
    return 1


def join_state(map_id, live_at, now: float) -> list[bytes]:
    """For a game coming into a match under way: the objects' times now."""
    if live_at is None or now < live_at:
        return []
    m = msg(map_id, now - live_at, now)
    return [m] if m is not None else []
