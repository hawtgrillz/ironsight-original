# SPDX-License-Identifier: AGPL-3.0-only
"""Map hazards the server applies: Titan's rocket blast burns whoever stands
in the launch pit; Station's trains kill whoever is on the track.

Titan (57 replays): when the blast starts (98 main_death_on, 41 s into every
73 s cycle, map_ambient.py) everyone in the pit loses 5 HP every ~120 ms,
each tick an Attack bf from themselves with weapon 0xffff (62 bytes) and a
98 death1 naming them on the pit's trigger object; the ticks stop ~2.7 s
after the start. A pit death is a KillPlayer from the victim to
themselves, weapon 0xffff. The pit: the 41 burnt players' positions, all
within 590 cm of (-925, -410) on its floor (y -67).

Nov 11 (a player: rode the rocket up as it was put together, dropped
into the pit's dust ~4.5 s after the launch and wasn't hurt): only the
first moments burn. The trigger stays switched on for 10 s (main_death_on
to main_death_off), but in the official recordings (30 blasts, 298 ticks)
the last tick of a blast came 2.52 to 2.67 s after the start, and 76
players were in the pit later than 2.6 s, many running about in it for
seconds (one 4.2 to 9.0 s), none hurt. The dust that hangs on for the 10 s
blinds the bots ("cloud") but doesn't burn. The window was 2.4 s here
(from 478 ticks seen before): now 2.7 s, so someone who runs in late takes
the last two or three ticks as they did officially.

Station (16 replays, 11 train deaths): each train carries a kill volume,
death1 / death2 in station.trg (type "stay", 500 damage every 100 ms, so
one tick kills), boxes in station.bsn (objects 000000db / 000000dc
3101c460): track 1 at x 437 starting at z -13000, track 2 at x -266 starting
at z +13000. Both trains start with run_ani_train_anima1 / ani2ma2 (every
32 s, map_ambient.py) and cross the station at ~17 m/s, their front 35 m
from a centre moving 1715 cm/s from the start. Only the front kills
(Oct 23, the owner: ours killed on the roof and along the sides): the 4 deaths
with positions were 0.1 to 2.8 m behind that front, players 2 m from the
track's centre line died (x half 200), bodies were pushed up to 1.5 m ahead
of it, and 9 players rode the roof (y 351) 20-64 m behind it unhurt. So the
kill zone is the front 2 m ahead to 3.5 m behind, below the roof (y < 300;
the track floor is at -96). A death is the victim's own bf at 0 HP and 98
death1 / death2 naming them.

A player the train rams head-on is pushed along in front of it by their own
game, and kept there while our timeline of the train runs a little behind
the game's: 2 m ahead was too little, so nobody it rammed straight on died
(Oct 30). The zone reaches 5 m ahead of the front (0.3 s of the
train's run: on the track there, it hits).

Bio Lab (Oct 30: the train never hurt anyone):
the train's kill volumes (train_die1-6 in farm.trg, stay, every 100 ms)
ride on the train's animation (farm train_ani.bea, decoded into
hazard_anims.json: in from 320 m away, standing at the platform from 27 s
to 85 s, out again; 106 s, run_ani_train_anima1 every 121 s). Their boxes
at the platform (farm.bsn): the locomotive's front (train_die1 / 2, at z
-3799 / -3929) and the cars (train_die4 / 5 / 6), all on the track at x
-2412; the train runs towards -z. All 18 official deaths on Bio Lab (22
replays) fall in those boxes as the train stood at that frame (within 1.5 m
in z: bodies pushed ahead), and only while it moved (a player: a standing
train shouldn't kill).

Ironwork (Oct 30): the press worked by the two buttons has a kill volume
under it, death1 in ironwork.trg (stay, every 100 ms, 9999 damage), box in
ironwork.bsn (object 000000db 3101c460: centre (-486, 127, -193), 21.3 x
1.0 x 6.7 m). Button 1's chain switches it on as the press reaches the
bottom (on_off_button_1fon4, 10.0 s after the press), button 2's switches
it off (on_off_button_2fon4) and the match starts with it off
(on_off_start_hideon4). The official deaths under it: feet at y 171 in that
box (8 of 9; bodies up to 0.5 m outside it in z). Ours kills in it for the
first second after it switches on: after that the press itself fills it.

Outpost (Oct 30): at the storm's end (run_ani_boom_anima1, 140 s in) the wind tower
falls (wind_tower.bea), and its three kill volumes (death1-3 in
outpost.trg: stay, every 100 ms) ride on its segments, each until 1 s after
that segment hits the ground (3.8 / 5.05 / 5.6 s). Their path, box and
rotation every 0.1 s are in hazard_anims.json (tools/outpost_fan.py). The 5
official deaths in 13 storms were all within 1 m of those boxes (the
margin), and none of the players who lived was.

Downtown (Dec 18; no official recording of the map):
the tram a player sends with a switch (map_scripts.py) carries two kill
volumes, death2 / death3 in downtown.trg (stay, every 100 ms, 100 damage,
both/server), children of tram01 in downtown.bsn: a 25 cm plane across the
track at each end of the tram, from just over the road to 2.35 m up. They
ride tram_ani.bea (hazard_anims.json downtown_tram, tools/downtown_tram.py:
23.4 s, west stop to east stop, up to 8.8 m/s; played backwards on every
second run, the run event's flag 1). As at Bio Lab, only a moving tram
kills, and a plane kills on the side it moves towards (TRAM_AHEAD: a tick
is 88 cm of its run, and the player's own game pushes them ahead of it) and
a little behind (TRAM_BEHIND: our clock runs ahead of the players' by the
lag), the end that leads only. Bots keep off the whole tram (front plane to back plane) for the next
2 s. Only run when map_scripts' events reach on_sent ("map_script_hazards").
"""
from __future__ import annotations

import bisect
import math
import struct
import time

HAZARDS = {
    1001: [{
        "start": b"main_death_on",
        "seconds": 2.7,
        "every": 0.12,
        "damage": 5.0,
        "kill_flag": 0x08,                  # KillPlayer flags: an explosion (official 16 of 16)
        "centre": (-925.0, -410.0),
        "radius": 590.0,
        "y_max": 50.0,
        "event": bytes.fromhex("9806646561746831"),
        "object": bytes.fromhex("000000db3101c46006000000"),
        # the launch's dust over the pit, for the bots' eyes (Nov 8, a bot in it sniped them through it). As long as the death
        # trigger stays on (main_death_on to main_death_off: 10.0 s on the
        # tape), over the pit and its ring.
        "cloud": {"seconds": 10.0, "radius": 750.0, "y": (-150.0, 900.0)},
    }],
    1024: [{
        "start": b"run_ani_train_anima1",
        "seconds": 17.2,
        "every": 0.1,
        "damage": 500.0,
        "box": {"x": (437.0, 200.0), "y": (-250.0, 300.0), "z0": -13000.0, "speed": 1715.0, "z_half": 3498.0,
                "front": (500.0, 350.0)},
        "event": bytes.fromhex("9806646561746831"),
        "object": bytes.fromhex("000000db3101c46006000000"),
    }, {
        "start": b"run_ani_train_ani2ma2",
        "seconds": 17.2,
        "every": 0.1,
        "damage": 500.0,
        "box": {"x": (-266.0, 200.0), "y": (-250.0, 300.0), "z0": 13000.0, "speed": -1715.0, "z_half": 3498.0,
                "front": (500.0, 350.0)},
        "event": bytes.fromhex("9806646561746832"),
        "object": bytes.fromhex("000000dc3101c46006000000"),
    }],
    1015: [{
        "start": b"run_ani_train_anima1",
        "seconds": 106.0,
        "every": 0.1,
        "damage": 500.0,
        "anim": "biolab_train",
        # (z at the platform, half length) per volume; all on the track
        "cars": ((-3799.0, 95.0), (-3929.0, 40.0), (-1667.0, 375.0), (-682.0, 370.0), (598.0, 665.0)),
        "track": (-2412.0, 210.0),          # x centre, half width (deaths 2 m off the centre line)
        "feet": (-170.0, 250.0),            # the track bed is at y -83
        "margin": 150.0,
        "min_speed": 30.0,                  # cm/s: a standing train doesn't kill
        "event": bytes.fromhex("980a747261696e5f64696532"),        # train_die2
        "object": bytes.fromhex("1c810c648300d1a406000000"),
    }],
    # Ironwork's press, as it comes down (Oct 31: under it as it
    # landed, they were put on top instead of dying). Official deaths came 3.1
    # to 5.3 s into the down movement (the 98 run_ani_press_anima1 that says
    # down: PRESSES), each when the plate's underside was 170 to 205 cm above
    # the victim's feet. The map's own kill volume (on_off_button_1fon4 to
    # _2fon4) is only switched on while it is up, then off as it lands. So:
    # from the down event, for its 10 s, whoever's feet are on the bed under
    # the plate (x, z in "area", feet at least "floor") with the underside
    # (press_01.bea, bone 2, by time) at most "head" above them; anyone on
    # top of it (feet above the underside, by "gap") is carried down, not hurt.
    1008: [{
        "start": None,
        "press": True,
        "seconds": 10.0,
        "every": 0.1,
        "damage": 500.0,
        "area": ((-1551.0, -590.0), (579.0, 200.0)),
        "floor": 100.0,
        "head": 210.0,
        "gap": 50.0,
        "underside": ((0.0, 661.7), (0.5, 662.1), (1.0, 662.3), (1.5, 650.3), (2.0, 618.8), (2.5, 571.7),
                      (3.0, 513.1), (3.5, 447.4), (4.0, 378.9), (4.5, 311.8), (5.0, 250.5), (5.5, 199.2),
                      (6.0, 162.2), (6.5, 143.8), (7.0, 139.9), (10.0, 140.0)),
        "event": bytes.fromhex("9806646561746831"),
        "object": bytes.fromhex("000000db3101c46006000000"),
    }],
    # Outpost's wind tower, as it falls at the storm's end (see the top)
    1011: [{
        "start": b"run_ani_boom_anima1",
        "seconds": seconds,
        "every": 0.1,
        "damage": 500.0,
        "fall": name,
        "margin": 100.0,
        "event": b"\x98\x06death" + str(n).encode(),
        "object": bytes([0, 0, 0, 0xDA + n]) + bytes.fromhex("3101c46006000000"),
    } for n, name, seconds in ((1, "outpost_fan1", 3.8), (2, "outpost_fan2", 5.05), (3, "outpost_fan3", 5.6))],
    # Riverside's river and basin (Nov 20, rebuilt level of test launcher). A player:
    # the level's
    # invisible walls over the water let bullets through but the game drew their impact on them. The level now has
    # only its 1 m stone parapets there, and the water is deadly instead: whoever falls in dies, as off a map's edge
    # or into the sea (no trigger of the level's own: always on, no death event). The water of riverside_plan_v3
    # (east river x 12..63 m, z -14..15; basin x -24..12, z -22..13), 30 cm in from the quays (the basin runs on
    # into the river), feet below 3 m: the street is at 5.05 m, the bridge decks at 5 m, the canal path at 1.5 m
    # beside the basin (x < -24 m), the river bed at -1 m.
    1012: [{"always": True, "every": 0.1, "damage": 500.0,
            "static": ((1230.0, -1000.0, -1370.0), (6400.0, 300.0, 1470.0))},
           {"always": True, "every": 0.1, "damage": 500.0,
            "static": ((-2370.0, -1000.0, -2170.0), (1250.0, 300.0, 1270.0))}],
    # Downtown's tram (see the top): its east plane (death2) and its west plane (death3); the first also keeps the
    # bots off the whole tram ("danger")
    1021: [{
        "start": b"run_ani_tram_anima1",
        "seconds": 701 / 30.0,
        "every": 0.1,
        "damage": 100.0,
        "tram": "downtown_tram",
        "plane": "front",
        "outer": 1.0,                       # its outside: the tram's east end (+x of the car)
        "danger": True,
        "event": b"\x98\x06death2",
        "object": bytes.fromhex("000000dc3101c46006000000"),
    }, {
        "start": b"run_ani_tram_anima1",
        "seconds": 701 / 30.0,
        "every": 0.1,
        "damage": 100.0,
        "tram": "downtown_tram",
        "plane": "back",
        "outer": -1.0,
        "event": b"\x98\x06death3",
        "object": bytes.fromhex("000000dd3101c46006000000"),
    }],
}
WEAPON = 0xFFFF

import json as _json
import os as _os
try:
    with open(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "hazard_anims.json"),
              encoding="utf-8") as _fh:
        ANIMS = {k: v for k, v in _json.load(_fh).items() if k != "comment"}
except (OSError, ValueError):
    ANIMS = {}


def anim_z(name: str, t: float):
    """The animated run (cm) t seconds into the animation, or None past it."""
    a = ANIMS.get(name)
    if not a or t < 0:
        return None
    f = t * a["fps"] / a["step"]
    z = a["z"]
    if f >= len(z) - 1:
        return None if t * a["fps"] > a["frames"] else float(z[-1])
    i = int(f)
    return z[i] + (z[i + 1] - z[i]) * (f - i)


# A level's water as a grid (Nov 21, Riverside's developers' layout, gen_v5): its river has no straight sides, so
# two boxes no longer cover it. <map>_water.json beside this file (a gen_v5 build's bots/riverside_water.json:
# x0, z0, cell, nx, nz, bits = base64 of one bit per cell, row by row along x, least bit first; feet_max) replaces
# the map's hazards with one always-on water hazard; without the file the boxes above stay (the 19.4x test builds).
WATER_FILES = {1012: "riverside_water.json"}


def water_at(w, pos) -> bool:
    """pos (feet, cm) over a water cell of grid w and below its feet_max"""
    if pos[1] > w["feet_max"]:
        return False
    i = int((pos[0] - w["x0"]) // w["cell"])
    k = int((pos[2] - w["z0"]) // w["cell"])
    if not (0 <= i < w["nx"] and 0 <= k < w["nz"]):
        return False
    n = k * w["nx"] + i
    return bool((w["_bits"][n >> 3] >> (n & 7)) & 1)


def load_water(map_id: int, path: str | None = None) -> bool:
    """HAZARDS[map_id] from its water file, if there is one (True when loaded)"""
    import base64
    name = WATER_FILES.get(map_id)
    path = path or (_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), name) if name else None)
    if not path or not _os.path.exists(path):
        return False
    try:
        with open(path, encoding="utf-8") as fh:
            w = _json.load(fh)
        w["_bits"] = base64.b64decode(w["bits"])
        if len(w["_bits"]) * 8 < int(w["nx"]) * int(w["nz"]):
            return False
    except (OSError, ValueError, KeyError, TypeError):
        return False
    hz = [{"always": True, "every": 0.1, "damage": 500.0, "water": w}]
    c = w.get("collapse")
    if isinstance(c, dict) and {"c", "yaw", "half"} <= set(c):
        # the bus bridge in the middle (gen_v5 BUS_BRIDGE): from its collapse on (the tape's check_bridge_trigger,
        # or !bridge) its span over the water is deadly, whoever stands on it or comes onto it, and the bots' links
        # over it are closed (zone_blocked_links)
        hz.append({"start": COLLAPSE_EVENT, "seconds": float("inf"), "every": 0.1, "damage": 500.0,
                   "obox": {"c": [float(v) for v in c["c"]], "yaw": float(c["yaw"]),
                            "half": [float(v) for v in c["half"]]}})
    HAZARDS[map_id] = hz
    return True


COLLAPSE_EVENT = b"check_bridge_trigger"


def in_obox(b, pos, margin: float = 0.0) -> bool:
    """pos within a box turned yaw degrees about y (its local z runs along (-sin yaw, cos yaw), as res.place)"""
    a = math.radians(b["yaw"])
    dx, dz = pos[0] - b["c"][0], pos[2] - b["c"][2]
    lx = dx * math.cos(a) + dz * math.sin(a)
    lz = -dx * math.sin(a) + dz * math.cos(a)
    return (abs(lx) <= b["half"][0] + margin and abs(lz) <= b["half"][2] + margin
            and abs(pos[1] - b["c"][1]) <= b["half"][1])


# Outpost's fallen wind tower as a ramp (Dec 18). After the storm the tower's middle segment
# lies from a roof (y ~610) down to the street (x 1289 -> 2084, z ~2000-2130), and official players walked it, so
# 17 bot path points run along it (and over the top segment): no floor of the static grid within 1.5 m under them.
# Before the fall (run_ani_boom_anima1, 140 s in) those points hang in the air, and the roof's points linked to
# them let a bot walk off the roof. Each point inside where a segment lands (outpost_fan1-3's last box,
# FAN_MARGIN) with no grid floor within FAN_FLOOR_CM under it has its links closed until that segment is down.
# match_settings "bot_fan_paths" (default off).
FAN_SEGMENTS = {1011: (("outpost_fan1", 3.8), ("outpost_fan2", 5.05), ("outpost_fan3", 5.6))}
FAN_EVENT = b"run_ani_boom_anima1"
FAN_MARGIN = 60.0
FAN_FLOOR_CM = 150.0
_fan_cache: dict = {}


def _fan_sent(map_id, names, now: float) -> None:
    if map_id in FAN_SEGMENTS and FAN_EVENT in names:
        if _S.get("map") != map_id:
            reset(map_id)
        if _S.get("fan") is None:
            _S["fan"] = now


def fan_nodes(map_id, nodes, grid) -> dict:
    """index -> seconds after the fall's start that its segment is down, for the path points that stand on the
    fallen tower only."""
    segs = FAN_SEGMENTS.get(map_id)
    if not segs or not nodes or grid is None:
        return {}
    key = (map_id, len(nodes), id(grid))
    if _fan_cache.get("key") != key:
        out = {}
        for i, p in enumerate(nodes):
            for name, sec in segs:
                if in_fall(name, sec - 0.01, (p[0], p[1] - BODY_UP, p[2]), FAN_MARGIN):
                    if grid.floor_below(p[0], p[1] + 50.0, p[2], FAN_FLOOR_CM) is None:
                        out[i] = sec
                    break
        _fan_cache.update(key=key, nodes=out)
    return _fan_cache["nodes"]


def fan_blocked_links(map_id, nodes, edges, grid, now: float | None = None) -> set:
    """The links of the fallen tower's points while their segment isn't down yet (before the storm's end too)."""
    pts = fan_nodes(map_id, nodes, grid)
    if not pts:
        return set()
    fell = _S.get("fan") if _S.get("map") == map_id else None
    now = time.monotonic() if now is None else now
    out = set()
    for u, sec in pts.items():
        if fell is not None and now >= fell + sec:
            continue
        for v in (edges[u] if u < len(edges) else ()):
            out.add((u, v)); out.add((v, u))
    return out


def zone_blocked_links(map_id, nodes, edges, now: float | None = None) -> set:
    """the bots' links with an end in a running obox hazard (the collapsed bus bridge's span)"""
    hz = HAZARDS.get(map_id)
    if not hz or _S.get("map") != map_id:
        return set()
    boxes = [h["obox"] for i, h in enumerate(hz) if "obox" in h and i in _S["on"]]
    if not boxes:
        return set()
    key = (map_id, len(nodes), tuple(id(b) for b in boxes))
    cache = _S.setdefault("zone_links", {})
    if cache.get("key") != key:
        bad = {j for j, n in enumerate(nodes) if any(in_obox(b, n, 50.0) for b in boxes)}
        out = set()
        for u in bad:
            for v in (edges[u] if u < len(edges) else ()):
                out.add((u, v)); out.add((v, u))
        cache.update({"key": key, "links": out})
    return cache["links"]


# the boxes a map had before its water file (tests of the 19.4x levels' river use them)
BOX_HAZARDS = {_wm: list(HAZARDS.get(_wm) or []) for _wm in WATER_FILES}
for _wm in WATER_FILES:
    load_water(_wm)

BODY_UP = 90.0      # cm from a player's feet to the middle of their body


def fall_box(name: str, t: float):
    """(centre, rotation x y z w, half size) of a falling part's kill volume
    t seconds into its fall, or None past the recorded path."""
    a = ANIMS.get(name)
    if not a or t < 0:
        return None
    rows = a["path"]
    f = t * a["fps"] / a["step"]
    i = int(f)
    if i >= len(rows) - 1:
        return None if i > len(rows) - 1 else (rows[-1][:3], rows[-1][3:], a["half"])
    u = f - i
    r0, r1 = rows[i], rows[i + 1]
    c = [r0[k] + (r1[k] - r0[k]) * u for k in range(3)]
    return c, (r0 if u < 0.5 else r1)[3:], a["half"]


def in_fall(name: str, t: float, pos, margin: float = 0.0) -> bool:
    """Is a player (feet at pos) in the falling volume, t s into the fall?"""
    box = fall_box(name, t)
    if box is None:
        return False
    c, (qx, qy, qz, qw), half = box
    vx, vy, vz = pos[0] - c[0], pos[1] + BODY_UP - c[1], pos[2] - c[2]
    # into the box's own axes: rotate by the inverse rotation
    x, y, z = -qx, -qy, -qz
    tx, ty, tz = 2 * (y * vz - z * vy), 2 * (z * vx - x * vz), 2 * (x * vy - y * vx)
    lx = vx + qw * tx + (y * tz - z * ty)
    ly = vy + qw * ty + (z * tx - x * tz)
    lz = vz + qw * tz + (x * ty - y * tx)
    return abs(lx) <= half[0] + margin and abs(ly) <= half[1] + margin and abs(lz) <= half[2] + margin


def anim_speed(name: str, t: float) -> float:
    """cm/s, from 0.1 s either side."""
    a, b = anim_z(name, max(0.0, t - 0.1)), anim_z(name, t + 0.1)
    if a is None or b is None:
        return 0.0
    return (b - a) / (0.1 + min(0.1, t))


# Downtown's tram (see the top)
TRAM_AHEAD = 150.0      # cm past a plane on the side it moves towards
TRAM_BEHIND = 150.0     # cm the other way (into the tram)
TRAM_SIDE = 50.0        # cm past a plane's ends across the track
TRAM_FEET = (-210.0, 60.0)      # feet from the plane's centre (y): the road is 1.4 to 1.9 m under it
TRAM_MIN_SPEED = 30.0   # cm/s: a standing tram doesn't kill
TRAM_BOT_MARGIN = 100.0         # cm round the whole tram that the bots keep off


def tram_point(name: str, part: str, t: float):
    """[x, y, z, yaw] of a part of the tram (front / mid / back) t s into the forward animation, or None outside
    it."""
    a = ANIMS.get(name)
    if not a or t < 0 or t * a["fps"] > a["frames"]:
        return None
    rows = a[part]
    f = t * a["fps"] / a["step"]
    i = int(f)
    if i >= len(rows) - 1:
        return list(rows[-1])
    u = f - i
    r0, r1 = rows[i], rows[i + 1]
    return [r0[k] + (r1[k] - r0[k]) * u for k in range(4)]


def tram_run_t(h: dict, st: dict, now: float):
    """(seconds into the forward animation, 1 forward / -1 backwards) of a running tram, or None."""
    t = now - st["start"]
    if t < 0 or t > h["seconds"]:
        return None
    if st.get("back"):
        return h["seconds"] - t, -1
    return t, 1


def in_tram_plane(h: dict, st: dict, pos, now: float) -> bool:
    """Is a player (feet at pos) in the hazard's kill plane now: the tram moving, the plane on its way?"""
    run = tram_run_t(h, st, now)
    if run is None:
        return False
    t, way = run
    p, a, b = (tram_point(h["tram"], h["plane"], v) for v in (t, t - 0.1, t + 0.1))
    if p is None or a is None or b is None:
        return False
    half = ANIMS[h["tram"]]["half"]
    yaw = math.radians(p[3])
    c, s = math.cos(yaw), math.sin(yaw)
    move = ((b[0] - a[0]) * c + (b[2] - a[2]) * s) * way       # cm along the plane's x, as the tram goes now
    if abs(move) / 0.2 < TRAM_MIN_SPEED or move * h.get("outer", 1.0) < 0:
        return False                    # standing, or this end trails: it drives away from whoever is there
    dx, dz = pos[0] - p[0], pos[2] - p[2]
    along = (dx * c + dz * s) * (1.0 if move > 0 else -1.0)    # > 0: ahead of the plane
    across = -dx * s + dz * c
    return (-half[0] - TRAM_BEHIND <= along <= half[0] + TRAM_AHEAD and abs(across) <= half[2] + TRAM_SIDE
            and p[1] + TRAM_FEET[0] <= pos[1] <= p[1] + TRAM_FEET[1])


def _seg_dist(p, a, b):
    """(xz distance from p to segment ab, share along it)."""
    vx, vz = b[0] - a[0], b[2] - a[2]
    n = vx * vx + vz * vz
    u = 0.0 if n <= 0 else max(0.0, min(1.0, ((p[0] - a[0]) * vx + (p[2] - a[2]) * vz) / n))
    return math.hypot(p[0] - a[0] - vx * u, p[2] - a[2] - vz * u), u


def _tram_soon(h: dict, st: dict, pos, now: float, horizon: float) -> bool:
    """The running tram's body (back plane to the joint to the front plane) is over pos now or within horizon
    seconds, sampled every DANGER_ANIM_STEP (it goes under 0.9 m in one)."""
    half = ANIMS.get(h["tram"], {}).get("half") or (12.5, 117.5, 132.5)
    reach = half[2] + TRAM_BOT_MARGIN
    n = max(1, int(math.ceil(horizon / DANGER_ANIM_STEP)))
    for k in range(n + 1):
        run = tram_run_t(h, st, now + horizon * k / n)
        if run is None:
            continue
        pts = [tram_point(h["tram"], part, run[0]) for part in ("back", "mid", "front")]
        if any(q is None for q in pts):
            continue
        for a, b in ((pts[0], pts[1]), (pts[1], pts[2])):
            d, u = _seg_dist(pos, a, b)
            y = a[1] + (b[1] - a[1]) * u
            if d <= reach and y + TRAM_FEET[0] <= pos[1] <= y + TRAM_FEET[1]:
                return True
    return False


from . import matchstate as _matchstate

# kept across a reload of the server code (a deploy mid-blast); "on": hazard
# index -> {"start", "until", "next"}
_S: dict = _matchstate.__dict__.setdefault("HAZARDS_STATE", {"map": None, "on": {}})
_S.setdefault("on", {})


def reset(map_id=None) -> None:
    _S.update({"map": map_id, "on": {}, "lift": None, "centre": None, "ship": None, "press": None,
               "gates": {}, "crane": None, "cloud": {}, "fan": None})
    _ship_links_cache.pop("gangway_links", None)     # a new match's paths: worked out again


def on_sent(map_id, msgs, now: float | None = None, switches_only: bool = False) -> None:
    """The map's scripts just sent msgs (map_ambient.tick, or a press's chain:
    switches_only): a hazard starts?"""
    names = {m[2:2 + m[1]] for m in msgs if m[:1] == b"\x98" and len(m) > 2}
    _centre_sent(map_id, names, time.monotonic() if now is None else now)
    _fan_sent(map_id, names, time.monotonic() if now is None else now)
    _ship_sent(map_id, names, time.monotonic() if now is None else now)
    _crane_sent(map_id, msgs, time.monotonic() if now is None else now)
    _press_sent(map_id, msgs, time.monotonic() if now is None else now)
    _gates_sent(map_id, msgs, time.monotonic() if now is None else now)
    hz = HAZARDS.get(map_id)
    if not hz:
        return
    _lift_sent(map_id, names, time.monotonic() if now is None else now)
    for i, h in enumerate(hz):
        if "on" in h:
            # switched on and off by the map's own events (Ironwork's press)
            now = time.monotonic() if now is None else now
            if _S.get("map") != map_id:
                _S.update({"map": map_id, "on": {}})
            if any(n in names for n in h["off"]):
                _S["on"].pop(i, None)
            elif h["on"] in names and i not in _S["on"]:
                _S["on"][i] = {"start": now, "until": now + h.get("seconds", 1.0), "next": now}
            continue
        if switches_only:
            continue
        if h.get("start") is not None and h["start"] in names:
            now = time.monotonic() if now is None else now
            if _S.get("map") != map_id:
                _S.update({"map": map_id, "on": {}, "cloud": {}})
            _S["on"][i] = {"start": now, "until": now + h["seconds"], "next": now}
            if "tram" in h:
                _S["on"][i]["back"] = _run_flag(msgs, h["start"]) == 1       # played backwards: east to west
            if "cloud" in h:
                _S.setdefault("cloud", {})[i] = now + h["cloud"]["seconds"]


def _run_flag(msgs, name: bytes) -> int:
    """The flag of a 98 run event (byte 21 after its name, as Ironwork's press: 0 forward, 1 backwards)."""
    for m in msgs:
        if m[:1] == b"\x98" and len(m) > 2 and m[2:2 + m[1]] == name:
            body = m[2 + m[1]:]
            return body[21] if len(body) > 21 else 0
    return 0


def due(map_id, now: float | None = None) -> list[int]:
    """The hazards of the map that have a damage tick due now (counted)."""
    hz = HAZARDS.get(map_id)
    if not hz or _S.get("map") != map_id:
        return []
    now = time.monotonic() if now is None else now
    for i, h in enumerate(hz):
        if h.get("always") and i not in _S["on"]:
            _S["on"][i] = {"start": now, "until": float("inf"), "next": now}      # (Riverside's river)
    out = []
    for i, st in list(_S["on"].items()):
        if now >= st["until"]:
            _S["on"].pop(i, None)
            continue
        if now < st["next"]:
            continue
        st["next"] = max(st["next"], now) + hz[i]["every"]
        out.append(i)
    return out


DANGER_HORIZON = 2.1
# Nov 1 review: sampled every 0.7 s, Station's train (17 m/s, a kill window
# 8.5 m long) went 12 m between two looks, so a bot could step in front of
# it. Moving hazards are now checked along the way: a box train exactly, an
# animated one (Bio Lab's, up to 110 m/s as it comes in) by the stretch each
# car sweeps between looks 0.1 s apart. The rest stand still or move slowly
# (the press, Outpost's tower, Titan's pit): looked at every 0.35 s.
DANGER_ANIM_STEP = 0.1
DANGER_STEP = 0.35


def _box_soon(h: dict, st: dict, pos, now: float, horizon: float) -> bool:
    """A box train (Station's) reaches pos within horizon seconds, or its
    body is there now. The part of the track it kills on (front window
    -ahead..depth) moves at a steady speed, so the times it covers pos are
    an interval. For the bots' feet the whole train counts, front to tail
    (2 x z_half, the body the sight walls use too): Nov 4, a player,
    bots stepped onto the track right behind the front, where nothing
    kills, and walked through the passing cars."""
    b = h["box"]
    if not (abs(pos[0] - b["x"][0]) <= b["x"][1] and b["y"][0] <= pos[1] <= b["y"][1]):
        return False
    sign = 1.0 if b["speed"] > 0 else -1.0
    front = b["z0"] + b["speed"] * (now - st["start"]) + sign * b["z_half"]
    behind = (front - pos[2]) * sign
    ahead, depth = b["front"]
    return (behind <= max(depth, 2.0 * b["z_half"])
            and behind + abs(b["speed"]) * horizon >= -ahead)


def _anim_soon(h: dict, st: dict, pos, now: float, horizon: float) -> bool:
    """An animated train (Bio Lab's) sweeps pos within horizon seconds."""
    xc, xh = h["track"]
    if abs(pos[0] - xc) > xh or not (h["feet"][0] <= pos[1] <= h["feet"][1]):
        return False
    t0 = now - st["start"]
    n = max(1, int(math.ceil(horizon / DANGER_ANIM_STEP)))
    prev = None
    for k in range(n + 1):
        t = t0 + horizon * k / n
        z = anim_z(h["anim"], t)
        if z is None:
            prev = None
            continue
        moving = abs(anim_speed(h["anim"], t)) >= h["min_speed"]
        if prev is not None and (moving or prev[1]):
            lo_z, hi_z = min(prev[0], z), max(prev[0], z)
            for zc, zh in h["cars"]:
                w = zh + h["margin"]
                if zc - hi_z - w <= pos[2] <= zc - lo_z + w:
                    return True
        elif moving and any(abs(pos[2] - (zc - z)) <= zh + h["margin"] for zc, zh in h["cars"]):
            return True
        prev = (z, moving)
    return False


def danger_soon(map_id, pos, now: float | None = None) -> bool:
    """pos is inside one of the map's running hazards now or within the next
    two seconds (bots wait for a train to pass: bots._danger_ahead)."""
    hz = HAZARDS.get(map_id)
    if not hz or pos is None or _S.get("map") != map_id or not _S.get("on"):
        return False
    now = time.monotonic() if now is None else now
    for i in list(_S["on"]):
        try:
            h = hz[i]
            st = _S["on"].get(i)
            if st is None:
                continue
            if "box" in h:
                if _box_soon(h, st, pos, now, DANGER_HORIZON):
                    return True
                continue
            if "anim" in h:
                if _anim_soon(h, st, pos, now, DANGER_HORIZON):
                    return True
                continue
            if "tram" in h:
                if h.get("danger") and _tram_soon(h, st, pos, now, DANGER_HORIZON):
                    return True
                continue
            n = int(math.ceil(DANGER_HORIZON / DANGER_STEP))
            if any(inside(map_id, pos, i, now + DANGER_HORIZON * k / n) for k in range(n + 1)):
                return True
        except Exception:
            continue
    return False


def clouds(map_id, now: float | None = None) -> list:
    """(x, z, radius, y low, y high) of each hazard's dust up now (bots.smoke_clouds)."""
    hz = HAZARDS.get(map_id)
    cl = _S.get("cloud") or {}
    if not hz or not cl or _S.get("map") != map_id:
        return []
    now = time.monotonic() if now is None else now
    out = []
    for i, until in list(cl.items()):
        if now >= until or i >= len(hz) or "cloud" not in hz[i]:
            cl.pop(i, None)
            continue
        c, (cx, cz) = hz[i]["cloud"], hz[i]["centre"]
        out.append((cx, cz, c["radius"], c["y"][0], c["y"][1]))
    return out


def kill_flag(map_id, i: int = 0) -> int:
    """KillPlayer flags of a death by this hazard: 0x40 the world (trains,
    Outpost's tower, Ironwork's press), 0x08 an explosion (Titan's blast)."""
    try:
        return int(HAZARDS[map_id][i].get("kill_flag", 0x40))
    except (KeyError, IndexError, TypeError):
        return 0x40


def damage(map_id, i: int = 0) -> float:
    return HAZARDS[map_id][i]["damage"]


def press_underside(h: dict, t: float) -> float:
    """The press plate's underside (y) t seconds into its down movement."""
    rows = h["underside"]
    if t <= rows[0][0]:
        return rows[0][1]
    for (ta, ya), (tb, yb) in zip(rows, rows[1:]):
        if t <= tb:
            return ya + (yb - ya) * (t - ta) / (tb - ta)
    return rows[-1][1]


def inside(map_id, pos, i: int = 0, now: float | None = None) -> bool:
    hz = HAZARDS.get(map_id)
    if not hz or pos is None or i >= len(hz):
        return False
    h = hz[i]
    if "press" in h:
        st = _S["on"].get(i)
        if st is None or _S.get("map") != map_id:
            return False
        now = time.monotonic() if now is None else now
        if now >= st["until"]:
            return False
        (x0, z0), (x1, z1) = h["area"]
        if not (x0 <= pos[0] <= x1 and z0 <= pos[2] <= z1) or pos[1] < h["floor"]:
            return False
        under = press_underside(h, now - st["start"])
        return pos[1] < under + h["gap"] and under - pos[1] <= h["head"]
    if "fall" in h:
        st = _S["on"].get(i)
        if st is None or _S.get("map") != map_id:
            return False
        now = time.monotonic() if now is None else now
        return now < st["until"] and in_fall(h["fall"], now - st["start"], pos, h["margin"])
    if "tram" in h:
        st = _S["on"].get(i)
        if st is None or _S.get("map") != map_id:
            return False
        return in_tram_plane(h, st, pos, time.monotonic() if now is None else now)
    if "anim" in h:
        st = _S["on"].get(i)
        if st is None or _S.get("map") != map_id:
            return False
        now = time.monotonic() if now is None else now
        t = now - st["start"]
        z_now, speed = anim_z(h["anim"], t), anim_speed(h["anim"], t)
        if z_now is None or abs(speed) < h["min_speed"]:
            return False
        xc, xh = h["track"]
        if abs(pos[0] - xc) > xh or not (h["feet"][0] <= pos[1] <= h["feet"][1]):
            return False
        return any(abs(pos[2] - (zc - z_now)) <= zh + h["margin"] for zc, zh in h["cars"])
    if "static" in h:
        if i not in _S["on"] or _S.get("map") != map_id:
            return False
        lo, hi = h["static"]
        return all(lo[k] <= pos[k] <= hi[k] for k in range(3))
    if "water" in h:
        if i not in _S["on"] or _S.get("map") != map_id:
            return False
        return water_at(h["water"], pos)
    if "obox" in h:
        if i not in _S["on"] or _S.get("map") != map_id:
            return False
        return in_obox(h["obox"], pos)
    if "box" in h:
        st = _S["on"].get(i)
        if st is None:
            return False
        now = time.monotonic() if now is None else now
        b = h["box"]
        sign = 1.0 if b["speed"] > 0 else -1.0
        front = b["z0"] + b["speed"] * (now - st["start"]) + sign * b["z_half"]
        behind = (front - pos[2]) * sign          # < 0: ahead of the train
        ahead, depth = b["front"]
        return (abs(pos[0] - b["x"][0]) <= b["x"][1] and b["y"][0] <= pos[1] <= b["y"][1]
                and -ahead <= behind <= depth)
    cx, cz = h["centre"]
    return pos[1] <= h["y_max"] and math.hypot(pos[0] - cx, pos[2] - cz) <= h["radius"]


def box_gap(map_id, pos, i: int = 0, now: float | None = None):
    """For a box train (Station's): (cm the point is ahead of its front,
    < 0 behind it; seconds into its run) when the point is on its track and
    the train runs, else None (train_near log, Nov 13)."""
    hz = HAZARDS.get(map_id)
    if not hz or pos is None or i >= len(hz) or "box" not in hz[i]:
        return None
    st = _S["on"].get(i)
    if st is None:
        return None
    now = time.monotonic() if now is None else now
    b = hz[i]["box"]
    if abs(pos[0] - b["x"][0]) > b["x"][1] or not (b["y"][0] <= pos[1] <= b["y"][1]):
        return None
    sign = 1.0 if b["speed"] > 0 else -1.0
    front = b["z0"] + b["speed"] * (now - st["start"]) + sign * b["z_half"]
    return (pos[2] - front) * sign, now - st["start"]


# A running train is a wall for the bots' eyes (Oct 27, Station: a bot shot
# a player through the moving train; the sight grid only knows the station
# itself). Its body: the track's width, floor to roof (y -96 to 351, where
# the official riders stood), and the 70 m from its front back.
TRAIN_ROOF_Y = 360.0
TRAIN_FLOOR_Y = -120.0


# Station's elevator doors (Oct 30: bots shot through them).
# The elevator (vehicle_02 elevator.b3d at (1530, 530, 76), yaw -90) runs
# between the lower floor (y 27) and the upper one (y 530); its floor doors
# are part of the moving model, not of the level's meshes, so the bots' sight
# grid has an open doorway at each floor (x 1700-1725, z 0-150). Its
# animation (elevator_ani.bea, 5 s): the doors of the floor it leaves close
# in the first second, the car rides from 1.3 s to 4 s, and the doors of the
# floor it reaches open at the end. Our chains send main_elv_off when it goes
# up (a lower button) and main_elv_off_1 when it goes down (an upper one); a
# match starts with it down. So the upper doorway is a wall while it is down,
# the lower one while it is up, and both while it rides.
# (Dec 14, again, players' clip, re-read: the
# deathcam's red Guard Sentinel stood on the upper landing beside the shut doors, not in the car.) The car itself is
# part of the moving model too, so the grid has no car: at the upper floor the shaft's side is open above a 75 cm
# rail and its front has a gap past the doorframe, and 225 spots on the landing saw into the shut car. The car's own
# walls ride with it now ("car": inner x, z, floor heights, height, the door's z, the ride's start and end in the
# animation): back, sides, roof, floor and the front around the door, and the door too while it rides.
LIFTS = {
    1024: {"up": b"main_elv_off", "down": b"main_elv_off_1", "seconds": 5.0,
           "lower": (1690.0, 1735.0, 20.0, 320.0, -40.0, 190.0),
           "upper": (1690.0, 1735.0, 523.0, 820.0, -40.0, 190.0),
           "car": {"x": (1395.0, 1692.0), "z": (-135.0, 285.0), "floor": (21.0, 521.0), "height": 300.0,
                   "door": (-40.0, 190.0), "ride": (1.3, 4.0)}},
}
LIFT_WALL = 15.0        # cm: each car wall's thickness (outside its inner box)


def _lift_sent(map_id, names, now: float) -> None:
    lift = LIFTS.get(map_id)
    if not lift:
        return
    going = "down" if lift["down"] in names else "up" if lift["up"] in names else None
    if going is None:
        return
    if _S.get("map") != map_id:
        _S.update({"map": map_id, "on": {}})
    _S["lift"] = {"at": "upper" if going == "up" else "lower", "until": now + lift["seconds"]}


def lift_car_floor(map_id, now: float | None = None):
    """(the car's floor height now, riding?), None on a map without one."""
    lift = LIFTS.get(map_id)
    car = (lift or {}).get("car")
    if not car or _S.get("map") != map_id:
        return None
    now = time.monotonic() if now is None else now
    st = _S.get("lift") or {"at": "lower", "until": 0.0}
    lo, hi = car["floor"]
    dest = hi if st["at"] == "upper" else lo
    if now >= st["until"]:
        return dest, False
    t = lift["seconds"] - (st["until"] - now)          # seconds into the animation
    r0, r1 = car["ride"]
    f = min(1.0, max(0.0, (t - r0) / (r1 - r0)))
    start = lo if dest == hi else hi
    return start + (dest - start) * f, True


def lift_car_walls(map_id, now: float | None = None) -> list:
    """The car's walls where it is now (boxes): the door is open only while it stands at a floor (the doorway boxes
    say when that floor's doors are shut)."""
    at = lift_car_floor(map_id, now)
    if at is None:
        return []
    y, riding = at
    car = LIFTS[map_id]["car"]
    (x0, x1), (z0, z1), h, w = car["x"], car["z"], car["height"], LIFT_WALL
    d0, d1 = car["door"]
    top = y + h
    out = [(x0 - w, x0, y - w, top + w, z0 - w, z1 + w),            # back
           (x0 - w, x1 + w, y - w, top + w, z0 - w, z0),            # sides
           (x0 - w, x1 + w, y - w, top + w, z1, z1 + w),
           (x0 - w, x1 + w, top, top + w, z0 - w, z1 + w),          # roof
           (x0 - w, x1 + w, y - w, y - 2.0, z0 - w, z1 + w),        # floor (its top left to the feet standing on it)
           (x1, x1 + w, y - w, top + w, z0 - w, d0),                # front, beside the door
           (x1, x1 + w, y - w, top + w, d1, z1 + w)]
    if riding:
        out.append((x1, x1 + w, y - w, top + w, d0, d1))            # the door, shut while it rides
    return out


def lift_walls(map_id, now: float | None = None) -> list:
    """The elevator doorways that are shut right now, and the car's walls (boxes, as blockers)."""
    lift = LIFTS.get(map_id)
    if not lift or _S.get("map") != map_id:
        return []
    now = time.monotonic() if now is None else now
    st = _S.get("lift") or {"at": "lower", "until": 0.0}
    car = lift_car_walls(map_id, now)
    if now < st["until"]:
        return [lift["lower"], lift["upper"]] + car
    return [lift["upper"] if st["at"] == "lower" else lift["lower"]] + car


# Tower's turning centre (Oct 30: bots shot them through its glass;
# tools/tower_centre.py): placed props, so the bots' sight grid had only a
# ring at its glass sides. Each press (98 run_ani_tr_ani_01ma1, 5 s) takes it
# down 221 cm or back up: in the official recordings its floor is at y 75
# before the first press and after every even one, at -150 after every odd
# one. Its walls for each state are a small sight grid of their own (up: as
# placed; down and while it moves: what it fills both up and down), with the
# shaft and gates around it in both. A match starts with it up.
CENTRES = {
    1019: {"press": b"run_ani_tr_ani_01ma1", "seconds": 5.0,
           "up": "tower_centre_up", "down": "tower_centre_down"},
}


def _centre_sent(map_id, names, now: float) -> None:
    c = CENTRES.get(map_id)
    if not c or c["press"] not in names:
        return
    if _S.get("map") != map_id:
        _S.update({"map": map_id, "on": {}, "lift": None, "centre": None, "ship": None})
    st = _S.get("centre") or {"presses": 0, "until": 0.0}
    if now < st["until"]:
        return                    # the same press seen again (broadcast and ambient tick)
    _S["centre"] = {"presses": st["presses"] + 1, "until": now + c["seconds"]}


def centre_state(map_id, now: float | None = None) -> str | None:
    """"up" or "down" (also while it moves), None on a map without one."""
    if map_id not in CENTRES:
        return None
    st = _S.get("centre") if _S.get("map") == map_id else None
    if not st:
        return "up"
    now = time.monotonic() if now is None else now
    if now < st["until"] or st["presses"] % 2:
        return "down"
    return "up"


def centre_walls(map_id, now: float | None = None) -> list:
    """The turning centre's sight grid for its state now ([] if none)."""
    state = centre_state(map_id, now)
    if state is None:
        return []
    from . import sight3d
    g = sight3d.part_for(CENTRES[map_id][state])
    return [g] if g is not None else []


# The centre's own floor (Dec 17). Its top floor (y 74-94: the points official players
# stood on while it was up, heat 296-758) goes 221 cm down with it, but the bots' points there stayed at the top:
# while it was down they were 2.2 m in the air and still joined to the bridges at its edge, so bots could walk out
# over the shaft and stand in the air. Now those 11 points follow it (centre_node_heights, through the bots'
# nav_heights_hook, as the Ironwork press's points do), and while it is down a link from one of them that climbs or
# drops more than CENTRE_LINK_RISE closes (centre_floor_links): they join the lowered floor's points instead. Only
# the height follows; its quarter turn is left out (its shape is 97% the same turned, tools/tower_centre.py).
# match_settings "bot_centre_floor" false: as before.
CENTRE_FLOORS = {
    1019: {"drop": 221.0,
           "points": [(0, -545, 74), (-293, -47, 84), (0, -450, 84), (-7, -317, 84), (-260, -184, 84), (260, -172, 84),
                      (5, 515, 74), (-328, 56, 84), (-50, 405, 89), (-230, 205, 84), (-110, 280, 94)]},
}
CENTRE_NODE_RADIUS = 15.0      # cm: the nearest lowered-floor point to any of them is 28 cm away
CENTRE_LINK_RISE = 120.0       # cm: bots.CLIMB_MAX_RISE
_CENTRE_NODES: dict = {}


def _centre_floor_nodes(map_id, nodes) -> dict:
    """{node index: y up} for the bots' points on the turning centre's floor (found up or already lowered)."""
    cf = CENTRE_FLOORS.get(map_id)
    if not cf or not nodes:
        return {}
    key = (map_id, id(nodes), len(nodes))
    found = _CENTRE_NODES.get(key)
    if found is None:
        found = {}
        for x, z, y_up in cf["points"]:
            for i, n in enumerate(nodes):
                if (math.hypot(n[0] - x, n[2] - z) <= CENTRE_NODE_RADIUS
                        and (abs(n[1] - y_up) <= 15.0 or abs(n[1] - (y_up - cf["drop"])) <= 15.0)):
                    found[i] = float(y_up)
        _CENTRE_NODES.clear()
        _CENTRE_NODES[key] = found
    return found


def centre_node_heights(map_id, nodes, now: float | None = None) -> dict:
    """{node index: y} for the bots' points on the turning centre's floor by its state (up: as recorded; down or
    moving: CENTRE_FLOORS drop lower). {} on a map without one."""
    state = centre_state(map_id, now)
    found = _centre_floor_nodes(map_id, nodes) if state is not None else {}
    if not found:
        return {}
    drop = 0.0 if state == "up" else CENTRE_FLOORS[map_id]["drop"]
    return {i: y - drop for i, y in found.items()}


def centre_floor_links(map_id, nodes, edges, now: float | None = None) -> set:
    """While the centre is down: the links from a point on its floor that climb or drop more than CENTRE_LINK_RISE
    (to the bridges at its edge, left 2.2 m above it), both ways, measured at the heights that state gives them."""
    if centre_state(map_id, now) != "down" or not nodes or not edges:
        return set()
    ys = centre_node_heights(map_id, nodes, now)
    out = set()
    for i, y in ys.items():
        for v in (edges[i] if i < len(edges) else ()):
            if v < len(nodes) and abs(ys.get(v, nodes[v][1]) - y) > CENTRE_LINK_RISE:
                out.add((i, v))
                out.add((v, i))
    return out


# Ironwork's press (Oct 30: bots shoot through it, and when it
# goes up they walk in the air; tools/ironwork_press.py). It is a placed prop,
# so the bots' sight grid never had it; its head and plate ride up 5.6 m
# (press_01.bea, 10 s) to make a bridge between the upper walkways, and come
# back down to make the floor (the plate's top at y 321, as a match starts).
# The map event 98 run_ani_press_anima1 says which way: byte 21 after its
# name is 0 for up, 1 for down (11 official matches). Walls: its sight grid
# for the state (while it moves, the state it left for the first half, the
# next one for the second: 2 of 222 official hit lines blocked). Paths: the
# bots' nodes on the plate are at its top while it is down; up, at the floor
# under it, where the official players stood then (171 on the bed, a bit
# higher at its edges): [x, z, y down, y up], within NODE_RADIUS.
PRESSES = {
    1008: {"event": b"run_ani_press_anima1", "seconds": 10.0,
           "grids": {"down": "ironwork_press_down", "up": "ironwork_press_up"},
           "nodes": [(515, -35, 321, 240), (495, -355, 321, 171), (185, -35, 321, 171), (175, -360, 321, 171),
                     (-320, -407, 321, 171), (-203, -200, 321, 171), (-245, 135, 321, 240),
                     (-320, 7, 321, 171), (-1552, -356, 321, 208), (-1105, -360, 321, 171),
                     (-1115, -35, 321, 171), (-775, -200, 321, 171)]},
}
NODE_RADIUS = 40.0


def _press_sent(map_id, msgs, now: float) -> None:
    pr = PRESSES.get(map_id)
    if not pr:
        return
    for m in msgs:
        if m[:1] != b"\x98" or len(m) < 2 or m[2:2 + m[1]] != pr["event"]:
            continue
        body = m[2 + m[1]:]
        if len(body) <= 21:
            continue
        to = "up" if body[21] == 0 else "down"
        if _S.get("map") != map_id:
            reset(map_id)
        st = _S.get("press") or {"at": "down", "to": "down", "start": -1e9}
        if to == st["to"]:
            continue                       # going there or there already (the same event again)
        was = st["to"] if now >= st["start"] + pr["seconds"] else st["at"]
        _S["press"] = {"at": was, "to": to, "start": now}
        for i, h in enumerate(HAZARDS.get(map_id) or ()):
            if h.get("press"):
                if to == "down":
                    _S["on"][i] = {"start": now, "until": now + h["seconds"], "next": now}
                else:
                    _S["on"].pop(i, None)


def press_state(map_id, now: float | None = None):
    """(state for its walls, settled state or "moving") of the map's press;
    None on a map without one."""
    pr = PRESSES.get(map_id)
    if not pr:
        return None
    st = _S.get("press") if _S.get("map") == map_id else None
    if not st:
        return "down", "down"
    now = time.monotonic() if now is None else now
    if now >= st["start"] + pr["seconds"]:
        return st["to"], st["to"]
    return (st["at"] if now < st["start"] + pr["seconds"] / 2 else st["to"]), "moving"


# Cruise's centre bar (Nov 1, two players;
# tools/cruise_bar.py). It is a placed prop the map's triggers move, so the
# bots' sight grid never had it. As placed it is up at the upper deck; the
# round's start chain brings it down and every press of its buttons sends it
# the other way (run_ani_bar_movema1, then ~7.9 s later fin_ani_bar_movema1
# with flag 1 down / 0 up: 109 official recordings). Its walls for each state
# are a small grid (down: doors open; moving: what it fills both up and
# down), picked by the state map_triggers keeps for its object.
BARS = {
    1020: {"object": bytes.fromhex("0040540e43464080"),
           "up": "cruise_bar_up", "down": "cruise_bar_down", "moving": "cruise_bar_moving"},
}


def bar_state(map_id, now: float | None = None) -> str | None:
    """"up", "down" or "moving"; None on a map without one. Before anything
    has moved it this round it is as placed: up."""
    b = BARS.get(map_id)
    if not b:
        return None
    from . import map_triggers
    flag, moving = map_triggers.object_state(map_id, b["object"], now)
    if moving:
        return "moving"
    return "down" if flag == 1 else "up"


# Bots walked through the bar (Dec 15, Cruise TDM !report). Its walls were only ever in the bots' eyes; their
# paths crossed it in every state. A path link whose line (SHIP_LINK_HEIGHTS up) passes through the bar where it is
# right now is closed, both ways (one set per state, worked out once). match_settings "bot_bar_paths" false: as before.
_bar_links_cache: dict = {}


def bar_blocked_links(map_id, nodes, edges, now: float | None = None) -> set:
    state = bar_state(map_id, now)
    if state is None or not nodes or not edges:
        return set()
    return _walls_blocked_links(("bar", str(map_id), state), bar_walls(map_id, now), nodes, edges)


# Tower's turning centre (Dec 17, our fix-reuse audit of the Cruise bar fix above): its walls were
# only in the bots' eyes (centre_walls), so 32 path links crossed it while up and 6 while down. The same rule closes
# them. match_settings "bot_centre_paths" false: as before.
def centre_blocked_links(map_id, nodes, edges, now: float | None = None) -> set:
    state = centre_state(map_id, now)
    if state is None or not nodes or not edges:
        return set()
    return _walls_blocked_links(("centre", str(map_id), state), centre_walls(map_id, now), nodes, edges)


# Ironwork's press (Dec 17, the Tower rule again): its walls were only in the bots' eyes
# (press_walls); press_node_heights moves the plate's points, but a link through the press stayed open. Down, 19 links
# cross it: 17 to or between the 10 bed points under the plate (y 171-179, inside the press then) and 2 from the
# walkways past its edge; only the bed points are cut off, the plate stays reachable. Up, one long link
# (-1180, 145, -647) -> (-1110, 171, -112) through a leg goes, nothing cut off. The cache
# key holds both the walls' state and the points' state (the points' heights follow press_state()[1]).
# match_settings "bot_press_paths" false: as before.
def press_blocked_links(map_id, nodes, edges, now: float | None = None) -> set:
    got = press_state(map_id, now)
    if got is None or not nodes or not edges:
        return set()
    return _walls_blocked_links(("press", str(map_id)) + tuple(got), press_walls(map_id, now), nodes, edges)


def _walls_blocked_links(tag, walls, nodes, edges) -> set:
    key = tag + (id(nodes), len(nodes), id(edges))
    hit = _bar_links_cache.get(key)
    if hit is not None:
        return hit
    out = set()
    if walls:
        boxes = [_wall_box(w) for w in walls]
        for u, es in enumerate(edges):
            if u >= len(nodes):
                break
            a = nodes[u]
            for v in es:
                if v <= u or v >= len(nodes):
                    continue
                b = nodes[v]
                lo_x, hi_x, lo_z, hi_z = min(a[0], b[0]), max(a[0], b[0]), min(a[2], b[2]), max(a[2], b[2])
                for w, (x0, x1, z0, z1) in zip(walls, boxes):
                    if hi_x < x0 or lo_x > x1 or hi_z < z0 or lo_z > z1:
                        continue
                    if any(not w.clear((a[0], a[1] + h, a[2]), (b[0], b[1] + h, b[2]), 0.0, 0.0)
                           for h in SHIP_LINK_HEIGHTS):
                        out.add((u, v))
                        out.add((v, u))
                        break
    if len(_bar_links_cache) > 12:
        _bar_links_cache.clear()
    _bar_links_cache[key] = out
    return out


def bar_walls(map_id, now: float | None = None) -> list:
    state = bar_state(map_id, now)
    if state is None:
        return []
    from . import sight3d
    g = sight3d.part_for(BARS[map_id][state])
    return [g] if g is not None else []


# Cruise's bar is a lift between the decks, and the map's grid has a hole where it stands (Dec 17, pugna Cruise TDM,
# 12 bots: two bot_air at (698, 234, 562) and (719, 214, -72), 222 and 202 cm over the lowered bar). The bots' points in
# that hole come from players' tracks in 2 m cells (map_nav_extra.json): the floor (y ~25), the raised bar's top (~303)
# and, between them, cells of players riding it (y 207-253) that no state of the bar has a floor under, joined to both
# with near-vertical links: bots climbed the column through the air (Dec 15). A point in
# the hole stands only where the bar's grid for its state has a floor within BAR_FLOOR_UP / BAR_FLOOR_GAP of its feet
# (40 cm across, as the bot check looks); while it moves, either state's floor. Every link of a point that doesn't stand
# closes, both ways: the riding cells always, the top while the bar is down (a bot left there steps off: bots'
# _unstrand). The top keeps its own links while the bar is up, with no way onto it until bots learn to ride the bar.
# match_settings "bot_bar_floor" false: as before.
BAR_FLOOR_UP = 30.0
BAR_FLOOR_GAP = 60.0
_bar_floor_cache: dict = {}


def _bar_stands(g, x: float, y: float, z: float) -> bool:
    for dx in (-40.0, 0.0, 40.0):
        for dz in (-40.0, 0.0, 40.0):
            f = g.floor_below(x + dx, y + BAR_FLOOR_UP, z + dz, BAR_FLOOR_UP + BAR_FLOOR_GAP)
            if f is not None and f <= y + BAR_FLOOR_UP:
                return True
    return False


def bar_hole_points(map_id, nodes, grid) -> dict:
    """{state: set of the points in the bar's hole of the map grid that stand on the bar in that state} plus
    "hole": all of them. {} on a map without a bar or without the grids."""
    b = BARS.get(map_id)
    if not b or grid is None or not nodes:
        return {}
    key = (map_id, id(nodes), len(nodes), id(grid))
    hit = _bar_floor_cache.get(key)
    if hit is not None:
        return hit
    from . import sight3d
    parts = {st: sight3d.part_for(b[st]) for st in ("up", "down")}
    if any(g is None for g in parts.values()):
        return {}
    g0 = parts["up"]
    x0, x1 = g0.ox, g0.ox + g0.sx * g0.v
    z0, z1 = g0.oz, g0.oz + g0.sz * g0.v
    hole = {i for i, n in enumerate(nodes)
            if x0 <= n[0] <= x1 and z0 <= n[2] <= z1 and grid.floor_below(n[0], 2000.0, n[2], 3000.0) is None}
    out = {"hole": hole}
    for st, g in parts.items():
        out[st] = {i for i in hole if _bar_stands(g, *nodes[i][:3])}
    _bar_floor_cache.clear()
    _bar_floor_cache[key] = out
    return out


def bar_floor_links(map_id, nodes, edges, grid, now: float | None = None) -> set:
    """Every link of a point in the bar's hole with no bar floor under it in the bar's state now, both ways."""
    state = bar_state(map_id, now)
    if state is None or not edges:
        return set()
    pts = bar_hole_points(map_id, nodes, grid)
    if not pts:
        return set()
    stand = pts["up"] | pts["down"] if state == "moving" else pts[state]
    out = set()
    for i in pts["hole"] - stand:
        for v in (edges[i] if i < len(edges) else ()):
            if 0 <= v < len(nodes):
                out.add((i, v))
                out.add((v, i))
    return out


# Cable cars and gondolas (Dec 18, Cloud 9, Discovery / Hide). Each moves
# in a straight line between two waypoint objects of its level (.trg move_to_object: the car, its time, its state, then
# end A and end B; from A, where the .bsn places it, the first move's flag is 1), started by a press of the F box at
# either station (map_triggers: input_f_f_gon1 / 2, input_f_cable_a01 / 02, b01 / 02; the press's recorded chains move
# the object below for 16.6 / 23.1 / 28.1 s). Cloud 9's gondola runs at y 30 over a drop: the map's grid has no floor
# along its 44 m track (x 2852-3507), and 28 bot points from players riding it ran its whole length, joined to the
# walkway beside it, so bots walked the track in the air wherever the gondola was. Discovery's cars run 4-13 m up;
# their riders' points were dropped at load (prune_floating, Dec 15), so none of theirs is in the air.
# CARS[map]: object (map_triggers' state key), seconds (.trg), a / b (the waypoints), boxes (each end's F box from the
# .bsn: centre, half extents x, y, z, turned to the world), half (the track's half width across).
CARS = {
    "1005": [{"name": "gon1", "object": bytes.fromhex("0000005be318e464"), "seconds": 15.0,
              "a": (2980.0, 30.0, 2825.0), "b": (2980.0, 30.0, -1589.0),
              "boxes": (((3180.0, 29.0, 2937.0), (327.5, 209.5, 224.5)),        # f_gon1, yaw 90
                        ((3153.1, 29.0, -1495.5), (327.5, 209.5, 224.5))),       # f_gon2
              "half": 330.0, "stops": ((3180.0, 35.0, 2937.0), (3153.1, 35.0, -1495.5)),
              "buttons": ("input_f_f_gon1", "input_f_f_gon2"), "lead": 0.07}],
    "1016": [{"name": "cable_a", "object": bytes.fromhex("d1440224b10480a0"), "seconds": 23.0,
              "a": (-1205.3, 1323.0, -5653.8), "b": (-1200.3, 1463.3, 3389.4),
              "boxes": (((-1074.0, 869.0, -5650.0), (235.5, 161.0, 225.0)),       # cable_a01
                        ((-1131.0, 1019.0, 3595.0), (322.5, 174.5, 300.5))),      # cable_a02
              # (its riders stood at y 750 / 890, 42-45 cm over the F boxes' bottoms, in 13.rep and 44.rep)
              "half": 330.0, "stops": ((-1074.0, 750.0, -5650.0), (-1131.0, 890.0, 3595.0)),
              "buttons": ("input_f_cable_a01", "input_f_cable_a02"), "lead": 0.02},
             {"name": "cable_b", "object": bytes.fromhex("d1440624b10480a0"), "seconds": 28.0,
              "a": (-1722.2, 1399.5, 3454.8), "b": (-1722.2, 1145.0, -5764.9),
              "boxes": (((-1794.0, 985.0, 3527.0), (287.5, 174.5, 300.5)),        # cable_b01
                        ((-1815.0, 734.0, -5845.0), (282.0, 174.5, 256.5))),      # cable_b02
              "half": 330.0, "stops": ((-1794.0, 810.5, 3527.0), (-1815.0, 559.5, -5845.0)),
              "buttons": ("input_f_cable_b01", "input_f_cable_b02"), "lead": 0.02}],
}
CAR_BOX_DY = 100.0             # cm past a box's top or bottom a point still counts as in it
CAR_DROP = 400.0               # cm: a track point is one with no floor of the map's grid this far under it (40 cm across)
_car_cache: dict = {}


def car_position(map_id, car: dict, now: float | None = None):
    """Where the car's object is now ([x, y, z], a straight line at even speed from where its last move started) and
    whether it is moving; at end A until a press moves it. (Dec 18: Cloud 9's official riders, 2408 player
    states in 20 runs of 9 recordings, were within 77 cm of that line at the median, 190 cm for 90%: the car is 4.5 m
    long; each run left at its mov_obj event, the first from A, with flag 0, as ours sends it.)"""
    from . import map_triggers
    now = time.monotonic() if now is None else now
    a, b = car["a"], car["b"]
    got = map_triggers.object_move(str(map_id), car["object"])
    if got is None or not got[0]:
        return list(a), False
    moves, start = got
    to, frm = (b, a) if moves % 2 == 1 else (a, b)     # (each move from where the last left it: A, B, A, ...)
    t = (now - start) / float(car["seconds"])
    if t <= 0.0:
        return list(frm), False
    if t >= 1.0:
        return list(to), False
    return [frm[k] + (to[k] - frm[k]) * t for k in range(3)], True


def _in_box(p, box) -> bool:
    (cx, cy, cz), (hx, hy, hz) = box
    return abs(p[0] - cx) <= hx and abs(p[2] - cz) <= hz and cy - hy - CAR_BOX_DY <= p[1] <= cy + hy + CAR_BOX_DY


def car_track_points(map_id, nodes, grid) -> list:
    """Per car of the map: {"track": the path points along its track (within its half width of the line between its
    two boxes) with no floor of the map's grid within CAR_DROP under them, "a" / "b": those in each end's box}."""
    cars = CARS.get(str(map_id))
    if not cars or grid is None or not nodes:
        return []
    key = (str(map_id), id(nodes), len(nodes), id(grid))
    hit = _car_cache.get(key)
    if hit is not None:
        return hit
    out = []
    for car in cars:
        (ax, _ay, az), _ = car["boxes"][0]
        (bx, _by, bz), _ = car["boxes"][1]
        dx, dz = bx - ax, bz - az
        ln = dx * dx + dz * dz
        track = set()
        for i, n in enumerate(nodes):
            t = max(0.0, min(1.0, ((n[0] - ax) * dx + (n[2] - az) * dz) / ln))
            if math.hypot(ax + t * dx - n[0], az + t * dz - n[2]) > car["half"]:
                continue
            if any(grid.floor_below(n[0] + ox, n[1] + BAR_FLOOR_UP, n[2] + oz, BAR_FLOOR_UP + CAR_DROP) is not None
                   for ox in (-40.0, 0.0, 40.0) for oz in (-40.0, 0.0, 40.0)):
                continue                     # over the map's own floor (a station's platform, the roofs under a cable)
            track.add(i)
        out.append({"name": car["name"], "track": track,
                    "a": {i for i in track if _in_box(nodes[i], car["boxes"][0])},
                    "b": {i for i in track if _in_box(nodes[i], car["boxes"][1])}})
    _car_cache.clear()
    _car_cache[key] = out
    return out


def car_floor_links(map_id, nodes, edges, grid, now: float | None = None, keep=()) -> set:
    """Every link of a car's track point that has no car under it now, both ways: while the car stands at an end only
    the points in that end's box stand (on the car), while it moves none (nobody steps on or off, as on Dam's lifts;
    a bot left on one steps off: bots._unstrand). match_settings "bot_car_ride" (off). keep: points left alone (the
    ride's own stops, car_elevators)."""
    cars = CARS.get(str(map_id))
    if not cars or not edges:
        return set()
    pts = car_track_points(map_id, nodes, grid)
    out = set()
    for car, p in zip(cars, pts):
        pos, moving = car_position(map_id, car, now)
        if moving:
            stand = set()
        else:
            stand = p["b"] if math.dist(pos, car["b"]) < math.dist(pos, car["a"]) else p["a"]
        for i in p["track"] - stand - set(keep):
            for v in (edges[i] if i < len(edges) else ()):
                if 0 <= v < len(nodes) and v not in keep:
                    out.add((i, v))
                    out.add((v, i))
    return out


# Riding them (Dec 18, "bot_car_ride"): each car is one of the bots' elevators (bots.add_elevators: a stop in
# each station's box at the car's floor, linked to the nearest path point on that platform and to the other stop:
# the ride). A station's F box sends the car to the other end from wherever it is, so its button is both the car's own
# (pressed in it) and the call (pressed waiting on the platform): "up" is A to B. The ride moves the bot with the car,
# across as well as up (bots._elevator_step, cfg "car"); its state is the car's own (car_state: by its moves, not by
# which button went, as for a lift).
CAR_EXIT_XZ = 600.0            # cm: a stop's way out is the nearest path point standing on the map's floor this close
CAR_EXIT_DY = 150.0
CAR_OPEN_AFTER = 0.3           # s after the car stops that its riders walk out


# (Dec 21) an earlier change's runs: on Discovery the bots queued at the stations (up to four, 45 s for a car
# with a 50 s round trip: 39 still windows against 1, a fifth fewer kills), as a route took a car whichever end it
# stood at and called it over. "bot_car_ride_near" (default off, with bot_car_ride): a route takes a car only from the
# station it stands at (car_ride_links' far_end), and a bot waits at most CAR_NEAR_WAIT_S before it goes another way.
CAR_NEAR_WAIT_S = 10.0


def car_elevators(map_id, nodes, grid, near: bool = False) -> list:
    """The map's cars as bots' elevator entries (see above); a car with no way out at either end is left out."""
    cars = CARS.get(str(map_id))
    if not cars or not nodes or grid is None:
        return []
    track = set()
    for p in car_track_points(map_id, nodes, grid):
        track |= p["track"]
    out = []
    for car in cars:
        exits = []
        for stop in car["stops"]:
            best = None
            for i, n in enumerate(nodes):
                if i in track or abs(n[1] - stop[1]) > CAR_EXIT_DY:
                    continue
                d = math.hypot(n[0] - stop[0], n[2] - stop[2])
                if d <= 130.0 and abs(n[1] - stop[1]) <= 80.0:
                    continue                 # (that point becomes the stop itself: bots.add_elevators)
                if d <= CAR_EXIT_XZ and (best is None or d < best[0]) and _bar_stands(grid, n[0], n[1], n[2]):
                    best = (d, i)
            exits.append(None if best is None else [float(v) for v in nodes[best[1]][:3]])
        if None in exits:
            continue
        lead, run = float(car.get("lead", 0.0)), float(car["seconds"])
        ride = (lead, lead + run)
        btn_a, btn_b = car["buttons"]
        out.append({"name": car["name"], "car": True, "object": car["object"], "seconds": run,
                    "path": (list(car["a"]), list(car["b"])),
                    "bottom": list(car["stops"][0]), "top": list(car["stops"][1]),
                    "bottom_exit": exits[0], "top_exit": exits[1],
                    "up": (btn_a, btn_b), "down": (btn_b, btn_a),
                    "up_ride": ride, "down_ride": ride,
                    "up_open": ride[1] + CAR_OPEN_AFTER, "down_open": ride[1] + CAR_OPEN_AFTER,
                    "wait": CAR_NEAR_WAIT_S if near else 2.0 * run + 6.0})   # (it may be leaving the other way: there and back)
    return out


def car_state(map_id, cfg: dict, now: float | None = None) -> dict:
    """bots' elevator state for a car entry: {"level": "bottom" (A) / "top" (B), where it is or is going, "moving",
    "t0": when the press that sent it went, "dir": "up" / "down" / None}."""
    from . import map_triggers
    now = time.monotonic() if now is None else now
    got = map_triggers.object_move(str(map_id), cfg["object"])
    if got is None or not got[0]:
        return {"level": "bottom", "moving": False, "t0": None, "dir": None}
    moves, start = got
    way = "up" if moves % 2 == 1 else "down"
    t0 = start - cfg[way + "_ride"][0]
    return {"level": "top" if way == "up" else "bottom", "moving": now < t0 + float(cfg[way + "_open"]),
            "t0": t0, "dir": way}


def car_ride_links(map_id, cfgs, now: float | None = None, far_end: bool = False) -> set:
    """The rides (stop to stop) of the cars that are moving now, both ways: a route takes a car only while it stands
    at a station (a bot already riding goes on: bots' "elev"). far_end ("bot_car_ride_near"): the ride from the
    station a standing car isn't at too."""
    out = set()
    for cfg in cfgs or ():
        if not (cfg.get("car") and "b" in cfg and "t" in cfg):
            continue
        st = car_state(map_id, cfg, now)
        if st["moving"]:
            out.add((cfg["b"], cfg["t"]))
            out.add((cfg["t"], cfg["b"]))
        elif far_end:
            out.add((cfg["b"], cfg["t"]) if st["level"] == "top" else (cfg["t"], cfg["b"]))
    return out


def press_walls(map_id, now: float | None = None) -> list:
    got = press_state(map_id, now)
    if got is None:
        return []
    from . import sight3d
    g = sight3d.part_for(PRESSES[map_id]["grids"][got[0]])
    return [g] if g is not None else []


_PRESS_NODES: dict = {}


def press_node_heights(map_id, nodes, now: float | None = None) -> dict:
    """{node index: y} for the bots' nodes on the map's press, by its state
    (up: the floor under it; down or moving: the plate's top). {} without."""
    pr = PRESSES.get(map_id)
    if not pr or not nodes:
        return {}
    key = (map_id, id(nodes), len(nodes))
    found = _PRESS_NODES.get(key)
    if found is None:
        found = {}
        for x, z, y_down, y_up in pr["nodes"]:
            for i, n in enumerate(nodes):
                if (math.hypot(n[0] - x, n[2] - z) <= NODE_RADIUS
                        and (abs(n[1] - y_down) <= 30.0 or abs(n[1] - y_up) <= 30.0)):
                    found[i] = (float(y_down), float(y_up))
        _PRESS_NODES.clear()
        _PRESS_NODES[key] = found
    state = press_state(map_id, now)[1]
    return {i: (yu if state == "up" else yd) for i, (yd, yu) in found.items()}


# Every bot in the press's bed, not only those by its points (Nov 17, a player, Team Sniper). The points follow the press, and a bot within 1.5 m of one
# went with it as it changed; a bot further from them (fighting, strafing or
# between two points: they are 3-5 m apart) stayed at the plate's top, 1.5 m
# over the bed, for as long as it stood there. Now every tick: a bot inside
# the bed's box at the plate's top while the press is up goes down to the bed
# (the height of the nearest of its points, up), and one down in the bed
# while it is down goes up onto the plate. While it moves, nothing changes.
# The box: the kill volume's (centre (-486, -193), 21.3 x 6.7 m), 8 cm short
# at -z where the walkway beside it starts (its point at z -530 is the
# walkway's, at 325). "press_bed_heights": false = as before.
PRESS_BEDS = {1008: {"box": (-1560.0, -520.0, 590.0, 142.0), "top": 321.0, "near": 60.0}}


def press_floor_at(map_id, pos, now: float | None = None):
    """The height a bot at pos (feet) should be at for the press now, or None
    to leave it."""
    bed = PRESS_BEDS.get(map_id)
    pr = PRESSES.get(map_id)
    if not bed or not pr or pos is None:
        return None
    x, y, z = pos[0], pos[1], pos[2]
    x0, z0, x1, z1 = bed["box"]
    if not (x0 <= x <= x1 and z0 <= z <= z1):
        return None
    state = press_state(map_id, now)[1]
    nx, nz, _yd, y_up = min(pr["nodes"], key=lambda n: (n[0] - x) ** 2 + (n[1] - z) ** 2)
    if state == "up" and abs(y - bed["top"]) <= bed["near"]:
        return float(y_up)
    if state == "down" and y < bed["top"] - bed["near"] and y > y_up - bed["near"]:
        return bed["top"]
    return None


# Dam's lifts (lift_nodes.json; Oct 31, players). The bots' path points on the lifts and their
# ramps came from players walking there while the lifts were up; the bots
# walked them whatever the state. Each lift starts down; its first button
# sends it up, its second down (98 run_ani_t_gate<g>_anma1, byte 21 after
# the name 0 / 1). Up: the points as they are. Down, or moving: each goes to
# the floor the official players stood on under it, or is closed (its links
# go) where there was none; links from a lowered point to a fixed one more
# than LIFT_STEP_MAX above or below it go too.
try:
    with open(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "lift_nodes.json"),
              encoding="utf-8") as _fh:
        GATE_LIFTS = {int(k): v for k, v in _json.load(_fh).get("maps", {}).items()}
except (OSError, ValueError):
    GATE_LIFTS = {}
LIFT_STEP_MAX = 150.0
LIFT_NODE_RADIUS = 40.0


def _gates_sent(map_id, msgs, now: float) -> None:
    lf = GATE_LIFTS.get(map_id)
    if not lf:
        return
    for m in msgs:
        if m[:1] != b"\x98" or len(m) < 2:
            continue
        name = m[2:2 + m[1]].decode("latin1", "replace")
        for g, cfg in lf["gates"].items():
            if name != cfg["event"]:
                continue
            body = m[2 + m[1]:]
            if len(body) <= 21:
                continue
            if _S.get("map") != map_id:
                reset(map_id)
            _S.setdefault("gates", {})[g] = {"up": body[21] == 0, "until": now + float(cfg["seconds"])}


def new_round() -> None:
    """A mode's next round (Search and Destroy, Secure Point): the game puts
    the lifts back down with the map, as map_triggers.reset does their
    buttons. The gates' state stayed, so bots kept a lift raised in round 1
    up in round 2 and walked into the air (Nov 1 review of 05db81a3)."""
    _S["gates"] = {}


def gate_up(map_id, gate: str, now: float | None = None) -> bool:
    """The lift is up and has stopped (a lift starts down)."""
    st = (_S.get("gates") or {}).get(gate) if _S.get("map") == map_id else None
    if not st or not st["up"]:
        return False
    now = time.monotonic() if now is None else now
    return now >= st["until"]


# kept across a reload of this module: the bots' points (bots._NAV) are, and
# once lowered they no longer matched the lifts' raised heights, so after a
# hot reload mid-match 89 of Dam's 111 lift points were lost until the next
# match (Nov 1 review of 05db81a3)
_LIFT_NODES: dict = _matchstate.__dict__.setdefault("HAZARDS_LIFT_NODES", {})


def _lift_node_index(map_id, nodes) -> dict:
    """{node index: (y up, y down or None, gate)} for the map's lift points."""
    lf = GATE_LIFTS.get(map_id)
    if not lf or not nodes:
        return {}
    key = (map_id, id(nodes), len(nodes))
    found = _LIFT_NODES.get(key)
    if found is None:
        found = {}
        for x, z, y_up, y_down, gate in lf["nodes"]:
            for i, n in enumerate(nodes):
                if (abs(n[1] - y_up) <= 30.0 and math.hypot(n[0] - x, n[2] - z) <= LIFT_NODE_RADIUS
                        and i not in found):
                    found[i] = (float(y_up), None if y_down is None else float(y_down), str(gate))
        _LIFT_NODES.clear()
        _LIFT_NODES[key] = found
    return found


# Riding a lift (Dec 17). A lift point was at the floor under it until the lift had stopped at the top (gate_up: its
# 9.3 s after the button), then jumped up 2-6.5 m at once, and went back to the floor the moment the lift was sent down:
# a bot riding it stood at the floor while the lift rose through it, then popped up on top; going down it dropped
# through the lift at once. Official riders (5 Dam recordings, 335 player states on a lift point while it rose, 144 while
# it went down) moved with it: going up from about 1 s after the button to 7 s, going down from 2 s to 8 s, close to a
# straight line. With ride (login_flow: match setting "bot_lift_ride") a moving lift's points are at that share of the
# way (gate_ride), and while a lift moves nobody steps on or off it (lift_blocked_links). False = as before.
GATE_RIDE_S = {True: (1.0, 7.0), False: (2.0, 8.0)}      # (start, end) s after the button: up, down


def gate_ride(map_id, gate: str, now: float | None = None):
    """How far up (0 floor .. 1 raised) a lift is while it moves (GATE_RIDE_S), or None when it isn't moving."""
    st = (_S.get("gates") or {}).get(gate) if _S.get("map") == map_id else None
    cfg = ((GATE_LIFTS.get(map_id) or {}).get("gates") or {}).get(gate)
    if not st or not cfg:
        return None
    now = time.monotonic() if now is None else now
    if now >= st["until"]:
        return None
    t = now - (st["until"] - float(cfg.get("seconds") or 0.0))
    a, b = GATE_RIDE_S[bool(st["up"])]
    f = min(1.0, max(0.0, (t - a) / (b - a)))
    return f if st["up"] else 1.0 - f


def lift_node_heights(map_id, nodes, now: float | None = None, ride: bool = False) -> dict:
    """{node index: y} for the lift points (up: as recorded; down or moving:
    the floor under them; with ride, a moving lift's: on the way, gate_ride).
    Closed points keep their height."""
    found = _lift_node_index(map_id, nodes)
    now = time.monotonic() if now is None else now
    out = {}
    for i, (yu, yd, g) in found.items():
        if gate_up(map_id, g, now) or yd is None:
            out[i] = yu
            continue
        f = gate_ride(map_id, g, now) if ride else None
        out[i] = yd if f is None else yd + (yu - yd) * f
    return out


def lift_blocked_links(map_id, nodes, edges, now: float | None = None, ride: bool = False) -> set:
    """Links the bots can't take now: those of a closed lift point, and
    those from a lowered lift point to a fixed point more than LIFT_STEP_MAX
    away in height, both ways; with ride, every link between a moving lift's
    points and any other point."""
    found = _lift_node_index(map_id, nodes)
    if not found or not edges:
        return set()
    now = time.monotonic() if now is None else now
    out = set()
    for i, (yu, yd, g) in found.items():
        if gate_up(map_id, g, now) or i >= len(edges):
            continue
        if ride and yd is not None and gate_ride(map_id, g, now) is not None:
            for v in edges[i]:
                if 0 <= v < len(nodes) and (found.get(v) or (0, 0, None))[2] != g:
                    out.add((i, v)); out.add((v, i))
            continue
        for v in edges[i]:
            if not 0 <= v < len(nodes):
                continue
            if yd is None:
                out.add((i, v)); out.add((v, i))
                continue
            other = found.get(v)
            vy = (other[0] if gate_up(map_id, other[2], now) or other[1] is None else other[1]) if other else nodes[v][1]
            if other is not None and other[1] is None and not gate_up(map_id, other[2], now):
                out.add((i, v)); out.add((v, i))
            elif abs(vy - yd) > LIFT_STEP_MAX:
                out.add((i, v)); out.add((v, i))
    return out


# Oceanfront's ship (Oct 26: bots shoot through the barge;
# tools/oceanfront_ship.py): it comes up the canal at the round start (98
# run_ani_start_ani2ma1), docks after 70 s, and from 70 s to 185 s the
# dockside crane lifts four of its twelve containers onto the quays. The
# containers are props the sight grid never had. Their grids: all twelve as
# at the start (moved along x with the ship while it sails), the eight that
# stay on board (moved the same, docked), the four on the quays (after 185 s;
# nothing for them while the crane carries them). The run is
# hazard_anims.json "oceanfront_ship" (cm along -x, every 0.5 s). Nov 9
# a player: bots see and shoot through the ship: the first two have the
# ship itself in them too, its hull, bridge and the deck's cargo
# (vehicle\bigship, tools/oceanfront_ship.py --hull), so it hides what's
# behind it while it comes in and once it has docked.
SHIPS = {
    1007: {"start": b"run_ani_start_ani2ma1", "run": "oceanfront_ship", "dock": 70.0, "unloaded": 185.0,
           "sailing": "oceanfront_ship", "on_board": "oceanfront_ship_fixed",
           "quays": "oceanfront_ship_unloaded"},
}


class Shifted:
    """A sight grid moved along x by dx cm (the ship's grids are laid out
    where it starts)."""
    def __init__(self, grid, dx: float):
        self.grid, self.dx = grid, float(dx)

    def clear(self, a, b, skip_a: float = 30.0, skip_b: float = 30.0) -> bool:
        d = self.dx
        return self.grid.clear((a[0] + d, a[1], a[2]), (b[0] + d, b[1], b[2]), skip_a, skip_b)

    def floor_below(self, x: float, y: float, z: float, depth: float):
        return self.grid.floor_below(x + self.dx, y, z, depth)


def _ship_sent(map_id, names, now: float) -> None:
    s = SHIPS.get(map_id)
    if not s or s["start"] not in names:
        return
    if _S.get("map") != map_id:
        _S.update({"map": map_id, "on": {}, "lift": None, "centre": None, "ship": None})
    prev = _S.get("ship")
    if prev and now - prev["start"] < 5.0:
        return                    # the same start seen again (broadcast and ambient tick)
    _S["ship"] = {"start": now}


def ship_walls(map_id, now: float | None = None) -> list:
    """The ship's containers right now ([] before it sets off, or on a map
    without one)."""
    s = SHIPS.get(map_id)
    st = _S.get("ship") if s and _S.get("map") == map_id else None
    if not st:
        return []
    from . import sight3d
    now = time.monotonic() if now is None else now
    t = now - st["start"]
    if t < 0:
        return []
    run = anim_z(s["run"], t)
    if run is None:
        z = ANIMS.get(s["run"], {}).get("z") or [0.0]
        run = float(z[-1])                         # docked
    out = []
    if t < s["dock"]:
        g = sight3d.part_for(s["sailing"])
        if g is not None:
            out.append(Shifted(g, run))
        return out
    g = sight3d.part_for(s["on_board"])
    if g is not None:
        out.append(Shifted(g, run))
    if t >= s["unloaded"]:
        q = sight3d.part_for(s["quays"])
        if q is not None:
            out.append(q)
    return out


def ship_time(map_id, now: float | None = None):
    """Seconds since the map's ship set off this round, or None (no ship
    on this map, or it hasn't set off)."""
    st = _S.get("ship") if SHIPS.get(map_id) and _S.get("map") == map_id else None
    if not st:
        return None
    now = time.monotonic() if now is None else now
    return now - st["start"]


# Oceanfront's lock gates (Nov 30; tools/oceanfront_gates.py): props the map's triggers move by
# name, so no sight grid had them. Each pose a small grid (map_sight/oceanfront_gate_<n>_<pose>.bin) standing in
# its own windows of the round (seconds from the ship's start, the same clock: every official round's gate events
# come at the same times after it); none while a gate moves. Official hit lines blocked in their windows: 2 of
# 652 (gate_1 closed), none for the rest. match_settings "bot_gate_walls": false goes back.
GATES = {
    1007: {
        "oceanfront_gate_1_closed": ((0.0, 27.0), (75.0, 1e9)), "oceanfront_gate_1_open": ((32.0, 70.0),),
        "oceanfront_gate_2_closed": ((0.0, 27.0), (75.0, 1e9)), "oceanfront_gate_2_open": ((32.0, 70.0),),
        "oceanfront_gate_3_up": ((0.0, 27.0), (77.0, 1e9)),
        "oceanfront_gate_4_closed": ((0.0, 60.0),), "oceanfront_gate_4_open": ((65.0, 1e9),),
        "oceanfront_gate_5_closed": ((0.0, 60.0),), "oceanfront_gate_5_open": ((65.0, 1e9),),
    },
}


def gate_walls(map_id, now: float | None = None) -> list:
    """The map's gates standing right now (grids), from the round's ship start; [] before it or off the map."""
    parts = GATES.get(map_id)
    if not parts:
        return []
    t = ship_time(map_id, now)
    if t is None or t < 0:
        return []
    from . import sight3d
    out = []
    for name, wins in parts.items():
        if any(a <= t < b for a, b in wins):
            g = sight3d.part_for(name)
            if g is not None:
                out.append(g)
    return out


# The gates as walls on the bots' paths too (Dec 5, a player on Oceanfront). gate_walls stood in the bots' sight
# only; their paths ran through a closed gate. A link crossing a standing gate (the same box + line test as the ship's
# containers, at SHIP_LINK_HEIGHTS) is closed while it stands; worked out again only when the set of gates standing
# changes (a few times a round). match_settings "bot_gate_paths": false goes back.
_gate_links_cache: dict = {}


def gate_blocked_links(map_id, nodes, edges, now: float | None = None) -> set:
    walls = gate_walls(map_id, now)
    if not walls or not nodes or not edges:
        return set()
    key = (str(map_id), id(nodes), len(nodes), id(edges), tuple(sorted(id(w) for w in walls)))
    if _gate_links_cache.get("key") == key:
        return _gate_links_cache["links"]
    boxes = [_wall_box(w) for w in walls]
    out = set()
    for u, es in enumerate(edges):
        if u >= len(nodes):
            break
        a = nodes[u]
        for v in es:
            if v <= u or v >= len(nodes):
                continue
            b = nodes[v]
            lo_x, hi_x, lo_z, hi_z = min(a[0], b[0]), max(a[0], b[0]), min(a[2], b[2]), max(a[2], b[2])
            for w, (x0, x1, z0, z1) in zip(walls, boxes):
                if hi_x < x0 or lo_x > x1 or hi_z < z0 or lo_z > z1:
                    continue
                if any(not w.clear((a[0], a[1] + h, a[2]), (b[0], b[1] + h, b[2]), 0.0, 0.0)
                       for h in SHIP_LINK_HEIGHTS):
                    out.add((u, v))
                    out.add((v, u))
                    break
    _gate_links_cache.update(key=key, links=out)
    return out


# The bots' paths and the ship (Nov 7, on Oceanfront). The
# paths are the official players' steps, laid over the docked ship: across
# its deck (level with the quays, so nothing told them apart) and through
# where its containers stand once it docks (players crossed those spots
# before the ship came in). So the bots walked on the water before it docked,
# the hull and its containers came through them, and they walked through the
# eight containers left on board. Now, until the ship docks, the deck's path
# points (ship_decks.json, tools/ship_deck_from_replays.py: the cells players
# stood in only once it was there) are closed, and at any time a link whose
# line (SHIP_LINK_HEIGHTS up) passes through a container where it is right
# then (ship_walls: sailing, on board, on the quays) is closed, both ways.
# match_settings "bot_ship": false turns it off.
SHIP_LINK_HEIGHTS = (60.0, 120.0)
# (Dec 15: bots snapped onto Oceanfront's little boxes and back down.) The deck's level path links ran over its low cargo (44 cm boxes): 60 cm up they passed clear, the
# bot kept the deck's height and the game drew it on the boxes. A level link (rise under SHIP_LOW_RISE) is also
# checked SHIP_LOW_HEIGHT up. login_flow sets SHIP_LOW_CARGO from match_settings "bot_ship_low_cargo".
SHIP_LOW_CARGO = True
SHIP_LOW_HEIGHT = 25.0
SHIP_LOW_RISE = 20.0
SHIP_LINK_BUCKET = 0.5        # s: the closed links are worked out again this often
try:
    with open(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "ship_decks.json"),
              encoding="utf-8") as _fh:
        SHIP_DECKS = _json.load(_fh).get("maps") or {}
except (OSError, ValueError, AttributeError):
    SHIP_DECKS = {}
_ship_links_cache: dict = {}


def deck_nodes(map_id, nodes) -> set:
    """The path points on the ship's deck (ship_decks.json)."""
    key = (str(map_id), id(nodes), len(nodes))
    if _ship_links_cache.get("deck_key") == key:
        return _ship_links_cache["deck"]
    d = SHIP_DECKS.get(str(map_id)) or {}
    cell = float(d.get("cell") or 200.0)
    lo, hi = (d.get("y") or (300.0, 700.0))[:2]
    cells = {tuple(int(v) for v in c) for c in d.get("cells") or ()}
    out = {i for i, n in enumerate(nodes)
           if lo <= n[1] <= hi and (int(n[0] // cell), int(n[2] // cell)) in cells}
    _ship_links_cache.update(deck_key=key, deck=out)
    return out


# The docked ship's bow joined to the rest of its deck (Dec 17, the 100% list "Oceanfront: bots before and after the
# ship docks"). The bow's 23 path points (x 1,226-1,676, where official players stood, heat 13-60) had
# no link to the deck's other points: their only links ran east to the quay through where lock gate 3 stands from
# 77 s, and the 3-4 m of open deck between them and the deck's points at x 850-950 has no path point. So after
# docking the bots never went there. Each link below passes the tests the server already puts every path link
# through: bots.prune_nav's (no wall at NAV_CHECK_HEIGHTS; level, so clear at one of NAV_LOW_HEIGHTS), the docked
# ship's grids both before and after the crane unloads (25, 60 and 120 cm up), the standing gates, and a floor (the
# ship's or the map's) under every 20 cm. The bow's two halves need one each (its level links between them run over
# low cargo); every other line from the south half to a reachable point within 4.5 m fails one of those tests.
# By position (the paths are renumbered at load), within SHIP_JOIN_RADIUS. login_flow.map_nav adds them to the bots'
# graph at load; ship_blocked_links keeps them closed until the ship docks, like every deck link. match_settings
# "bot_deck_joins" (default on, both versions: official players stood on the bow after it docked): off goes back.
SHIP_DECK_JOINS = {
    1007: (((1226.0, 525.0, -65.0), (858.0, 522.0, 44.0)),        # the bow's south half, 3.8 m
           ((1273.0, 525.0, -650.0), (952.0, 538.0, -700.0)),     # its north half, 3.2 m
           # (Dec 17) the open container on bone con_01 (ocean_con01, x -211..39 once docked; the ship's
           # grids had a closed one there until tools/oceanfront_ship.py hung each container on its own bone):
           # in at both open ends
           ((-136.0, 524.0, -556.0), (-138.0, 524.0, -655.0)),    # its west end, 1.0 m
           ((-33.0, 524.0, -152.0), (25.0, 516.0, -10.0)),        # its east end, 1.5 m
           # the stern's points by con_07 (no closed box there either, once the containers stand where the game
           # puts them): to the deck east of them
           ((-2651.0, 516.0, -251.0), (-2563.0, 516.0, -248.0)),  # 0.9 m
           ((-2659.0, 516.0, -443.0), (-2548.0, 516.0, -448.0)),  # 1.1 m
           ((-2726.0, 516.0, -246.0), (-2563.0, 516.0, -248.0))),  # its sixth point, 1.6 m
}
SHIP_JOIN_RADIUS = 15.0        # cm: the nearest other path point to any of these ends is 56 cm or more away


def _nearest_node(nodes, p, radius: float):
    best, best_d = None, radius * radius
    for i, n in enumerate(nodes):
        d = (n[0] - p[0]) ** 2 + (n[1] - p[1]) ** 2 + (n[2] - p[2]) ** 2
        if d <= best_d:
            best, best_d = i, d
    return best


def deck_join_pairs(map_id, nodes) -> list:
    """SHIP_DECK_JOINS as (u, v) point numbers in this graph (a pair whose end isn't found is left out)."""
    out = []
    for a, b in SHIP_DECK_JOINS.get(int(map_id) if str(map_id).isdigit() else map_id, ()):
        u, v = _nearest_node(nodes, a, SHIP_JOIN_RADIUS), _nearest_node(nodes, b, SHIP_JOIN_RADIUS)
        if u is not None and v is not None and u != v:
            out.append((u, v))
    return out


def deck_join_links(map_id, nodes) -> set:
    """The joins' links, both ways (worked out once per path set)."""
    key = (str(map_id), id(nodes), len(nodes))
    hit = _ship_links_cache.get("joins")
    if hit is not None and hit[0] == key:
        return hit[1]
    out = set()
    for u, v in deck_join_pairs(map_id, nodes):
        out.update(((u, v), (v, u)))
    _ship_links_cache["joins"] = (key, out)
    return out


# Oceanfront's gangways across the canal (Nov 10). Official
# players walked them until the ship docked and never after (last steps
# 29-71 s and 10-66 s after it set off); their path points
# (ship_decks.json "walkways", tools/ocean_walkways_from_replays.py) are open
# until "enter_close" s after the ship sets off, then only the links off
# them, and from "gone" s none.
#
# The bridge in the middle (Nov 10): official players stood on it (feet ~460) from the round
# start until 38 s after the ship set off, never later (32 of 62 recordings;
# its events main_br_ani1 at 36.0 s, moved away by 41 s). Its path points
# were on the bots' paths but one of them is in the docked deck's cells, so
# it was closed with the deck and the bridge led nowhere. ship_decks.json
# "bridges": each with its own points and times, open (deck or not) until
# "enter_close" (34 s: a bot on it is across before it moves), then the
# links off it only, none from "gone" (41 s, when it has moved away).
#
# Each gangway at its own time (Nov 21, their clip: 63 s after the ship set off a bot stood in
# the air beside the lock pillar at the canal's east mouth). The gangways'
# 58 s / 68 s were the last official steps in their areas, but those were
# taken on the ship as it sailed through (its hull passes x 3,200-2,600 from
# 32 s to 60 s): the east gates swing open at 27 s (main_gate_ani1, 27-32 s,
# official recordings) and the west bridge goes at 48 s (main_br_ani2, 48-53
# s, its blockers off at 53 s; the ship's bow is there at 54 s). ship_decks
# .json "walkway_groups" splits the walkways' points by area, each with its
# times: east gates 22 s / 27 s, the east points at the water's height (only
# ever stood on from the passing ship: 39-42 s and 53-54 s) from the start,
# west bridge 43 s / 48 s. match_settings "bot_gangway_times" (off: one time for all, as before).
WALKWAY_GROUP_KEYS = ("x_min", "x_max", "y_min", "y_max")


def _in_group(p, gr) -> bool:
    lo_x, hi_x, lo_y, hi_y = (gr.get(k) for k in WALKWAY_GROUP_KEYS)
    return ((lo_x is None or p[0] >= lo_x) and (hi_x is None or p[0] < hi_x)
            and (lo_y is None or p[1] >= lo_y) and (hi_y is None or p[1] < hi_y))


def _walkway_groups(map_id, d) -> list:
    key = str(map_id)
    cached = _ship_links_cache.setdefault("walkway_groups", {}).get(key)
    if cached is not None:
        return cached
    pts = (d.get("walkways") or {}).get("points") or ()
    out = []
    for gr in d.get("walkway_groups") or ():
        mine = [p for p in pts if _in_group(p, gr)]
        if mine:
            out.append((f"walkways:{gr.get('name', len(out))}",
                        {"points": mine, "enter_close": gr.get("enter_close", 58.0), "gone": gr.get("gone", 68.0)}))
    _ship_links_cache["walkway_groups"][key] = out
    return out


def _gangways(map_id, timed: bool = False) -> list:
    d = SHIP_DECKS.get(str(map_id)) or {}
    out = []
    if d.get("walkways"):
        groups = _walkway_groups(map_id, d) if timed else []
        out = groups or [("walkways", d["walkways"])]
    out += [(f"bridge{i}", b) for i, b in enumerate(d.get("bridges") or ()) if b]
    return out


def _gangway_nodes(map_id, nodes, name, g) -> set:
    key = (str(map_id), id(nodes), len(nodes))
    cached = _ship_links_cache.setdefault("gangways", {}).get(name)
    if cached and cached[0] == key:
        return cached[1]
    pts = {tuple(int(round(v)) for v in p) for p in g.get("points") or ()}
    out = {i for i, n in enumerate(nodes) if tuple(int(round(v)) for v in n[:3]) in pts} if pts else set()
    _ship_links_cache["gangways"][name] = (key, out)
    return out


def walkway_nodes(map_id, nodes) -> set:
    """The gangways' path points (by position: the paths are renumbered when
    pruned at load)."""
    d = (SHIP_DECKS.get(str(map_id)) or {}).get("walkways") or {}
    return _gangway_nodes(map_id, nodes, "walkways", d) if d else set()


def bridge_nodes(map_id, nodes) -> set:
    """The middle bridge's path points (ship_decks.json "bridges")."""
    out = set()
    for name, g in _gangways(map_id):
        if not name.startswith("walkways"):
            out |= _gangway_nodes(map_id, nodes, name, g)
    return out


def _walkways_open(map_id, nodes, t, timed: bool = False) -> set:
    """The gangways' and bridges' points while they are still out (t:
    seconds since the ship set off, None before)."""
    out = set()
    for name, g in _gangways(map_id, timed):
        if t is None or t < float(g.get("enter_close", 58.0)):
            out |= _gangway_nodes(map_id, nodes, name, g)
    return out


def _walkway_links(map_id, nodes, edges, t, timed: bool = False) -> set:
    out = set()
    if t is None:
        return out
    for name, g in _gangways(map_id, timed):
        ids = _gangway_nodes(map_id, nodes, name, g)
        if not ids or t < float(g.get("enter_close", 58.0)):
            continue
        onto, touching = _gangway_link_sets(map_id, nodes, edges, name, ids)
        out |= touching if t >= float(g.get("gone", 68.0)) else onto   # onto it (gone: along and off it too)
    return out


def _gangway_link_sets(map_id, nodes, edges, name, ids) -> tuple:
    """(links onto this gangway from off it, every link that touches it), worked out once per path set. Nov 26
    (lock_held): the walk over every link for each gangway, every 0.5 s while the ship
    came in, was the bots' lock's biggest holder in Europe's day."""
    key = (str(map_id), id(nodes), len(nodes), id(edges), len(edges), id(ids))
    cache = _ship_links_cache.setdefault("gangway_links", {})
    hit = cache.get(name)
    if hit is not None and hit[0] == key:
        return hit[1]
    onto, touching = set(), set()
    for u, es in enumerate(edges):
        u_in = u in ids
        for v in es:
            if v in ids or u_in:
                touching.add((u, v))
                if not u_in:
                    onto.add((u, v))
    cache[name] = (key, (onto, touching))
    return onto, touching


def _wall_box(w):
    """A container grid's (x0, x1, z0, z1) in the world (Shifted: moved by dx)."""
    g = getattr(w, "grid", w)
    dx = getattr(w, "dx", 0.0)
    size = g.v * g.k
    return (g.ox - dx, g.ox + g.bx * size - dx, g.oz, g.oz + g.bz * size)


# Dec 6 (the owner): the gangways' points stay open while the hull
# sails by (official players used them until it came), and a bot on one as the hull reached it was carried along.
# While the ship sails, no link leads INTO a path point the hull will cover in the next SHIP_LANE_AHEAD_S seconds
# (its box, the sailing grid moved along x, between its keel and its top); links out of such a point stay, so a bot
# standing there walks off before it comes. Until it has docked (+ SHIP_LANE_AFTER_S). match_settings "bot_ship_lane"
# default on: off goes back.
SHIP_LANE_AHEAD_S = 8.0
SHIP_LANE_AFTER_S = 2.0
SHIP_LANE_STEP_S = 1.0
SHIP_LANE_MARGIN_CM = 150.0


def ship_lane_nodes(map_id, nodes, now: float | None = None) -> set:
    """Path points the sailing ship's hull covers now or within SHIP_LANE_AHEAD_S (none before it sets off or once
    it has docked): where its grid (moved along x as it sails) has something between 40 and 160 cm over the point,
    or SHIP_LANE_MARGIN_CM beside it."""
    s = SHIPS.get(map_id)
    if not s or not nodes:
        return set()
    now = time.monotonic() if now is None else now
    t = ship_time(map_id, now)
    if t is None or t < 0 or t >= s["dock"] + SHIP_LANE_AFTER_S:
        return set()
    from . import sight3d
    g = sight3d.part_for(s["sailing"])
    if g is None:
        return set()
    key = (str(map_id), id(nodes), len(nodes), int(t / SHIP_LINK_BUCKET))
    if _ship_links_cache.get("lane_key") == key:
        return _ship_links_cache["lane"]
    size = g.v * g.k
    y0, y1 = g.oy - 200.0, g.oy + g.by * size
    z0, z1 = g.oz - SHIP_LANE_MARGIN_CM, g.oz + g.bz * size + SHIP_LANE_MARGIN_CM
    shifts = []
    k = 0
    while k * SHIP_LANE_STEP_S <= SHIP_LANE_AHEAD_S:
        run = anim_z(s["run"], t + k * SHIP_LANE_STEP_S)
        if run is None:
            zz = ANIMS.get(s["run"], {}).get("z") or [0.0]
            run = float(zz[-1])
        shifts.append(Shifted(g, run))
        k += 1
    m = SHIP_LANE_MARGIN_CM
    boxes = [(w.dx, _wall_box(w)[0] - m, _wall_box(w)[1] + m) for w in shifts]
    # what stands over a point only depends on the grid's column there, and the hull's look ahead asks for the same columns
    # again and again while it sails: each is looked at once
    known = _ship_links_cache.get("lane_columns")
    if known is None or known[0] is not g or known[1] is not nodes:
        known = _ship_links_cache["lane_columns"] = (g, nodes, {})
    columns, ox, vox, wide = known[2], g.ox, g.v, g.sx
    around = ((0.0, 0, 0.0), (m, 0, 0.0), (-m, 0, 0.0), (0.0, 1, m), (0.0, 2, -m))
    out = set()
    for i, n in enumerate(nodes):
        x, y, z = float(n[0]), float(n[1]), float(n[2])
        if not (z0 <= z <= z1 and y0 <= y <= y1):
            continue
        cols = columns.get((i, y, z))
        if cols is None:
            cols = columns[(i, y, z)] = {}
        for run, x0, x1 in boxes:
            if x < x0 or x > x1:
                continue
            for dx, side, dz in around:
                f = (x + dx + run - ox) / vox
                if f < 0 or f >= wide:
                    continue
                at = int(f) * 3 + side
                empty = cols.get(at)
                if empty is None:
                    empty = cols[at] = g.column_clear(x + dx + run, z + dz, y + 40.0, y + 160.0)
                if not empty:
                    out.add(i)
                    break
            else:
                continue
            break
    _ship_links_cache.update(lane_key=key, lane=out)
    return out


def ship_lane_links(map_id, nodes, edges, now: float | None = None) -> set:
    """The links into ship_lane_nodes (one way: out of them stays open)."""
    lane = ship_lane_nodes(map_id, nodes, now)
    if not lane or not edges:
        return set()
    # (asked for on every tick while it sails, the answer the same for SHIP_LINK_BUCKET: don't change what it returns)
    hit = _ship_links_cache.get("lane_links")
    if hit is not None and hit[0] is lane and hit[1] is edges and hit[2] == len(edges):
        return hit[3]
    out = {(u, v) for u, es in enumerate(edges) if u not in lane for v in es if v in lane}
    _ship_links_cache["lane_links"] = (lane, edges, len(edges), out)
    return out


def ship_blocked_links(map_id, nodes, edges, now: float | None = None, keep_off: bool = False,
                       gangway_times: bool = False) -> set:
    """Links the bots can't take now because of the ship (see above).
    keep_off (match_settings "bot_ship_deck_closed"): once it has
    docked no link leads onto the deck either (asked before the hull was in
    the grids, Nov 9); the links on it and off it stay, so a bot
    already there walks off. gangway_times ("bot_gangway_times"): each
    gangway closes at its own time (walkway_groups)."""
    s = SHIPS.get(map_id)
    if not s or not nodes or not edges:
        return set()
    now = time.monotonic() if now is None else now
    t = ship_time(map_id, now)
    docked = t is not None and t >= s["dock"]
    # docked, its walls stand still: worked out once (and once more when the
    # crane is done), not every SHIP_LINK_BUCKET
    bucket = None if t is None or docked else int(t / SHIP_LINK_BUCKET)
    timed = bool(gangway_times)       # (every gangway time is before it docks: the 0.5 s buckets cover them)
    key = (str(map_id), id(nodes), len(nodes), id(edges), bucket, docked, t is not None and t >= s["unloaded"],
           bool(keep_off), timed, bool(SHIP_LOW_CARGO))
    if _ship_links_cache.get("key") == key:
        return _ship_links_cache["links"]
    out = set()
    # the gangways while they are out: official players walked them then,
    # whatever the ship's grids say about the water under them (and the
    # middle bridge's point in the deck's cells is the bridge until then)
    open_walk = _walkways_open(map_id, nodes, t, timed)
    if not docked:
        for i in deck_nodes(map_id, nodes) - open_walk:
            for v in (edges[i] if i < len(edges) else ()):
                out.add((i, v))
                out.add((v, i))
        out |= deck_join_links(map_id, nodes)        # the bow's joins open only once it has docked
    elif keep_off:
        deck = deck_nodes(map_id, nodes)
        for u, es in enumerate(edges):
            if u not in deck:
                out.update((u, v) for v in es if v in deck)   # onto the deck: closed; off it: open
    out |= _walkway_links(map_id, nodes, edges, t, timed)
    walls = ship_walls(map_id, now)
    if docked and t < s["unloaded"]:
        # until the crane is done, the four it lifts off count where they
        # stood on deck (the deck's path points from Nov 9 run where they
        # stood: tools/ship_deck_nav.py)
        from . import sight3d
        g = sight3d.part_for(s["sailing"])
        if g is not None:
            z = ANIMS.get(s["run"], {}).get("z") or [0.0]
            walls = [Shifted(g, float(z[-1]))]
    boxes = [_wall_box(w) for w in walls]
    for u, es in enumerate(edges):
        if u >= len(nodes):
            break
        a = nodes[u]
        for v in es:
            if v <= u or v >= len(nodes) or ((u, v) in out and (v, u) in out):
                continue
            if u in open_walk or v in open_walk:
                continue
            b = nodes[v]
            lo_x, hi_x, lo_z, hi_z = min(a[0], b[0]), max(a[0], b[0]), min(a[2], b[2]), max(a[2], b[2])
            for w, (x0, x1, z0, z1) in zip(walls, boxes):
                if hi_x < x0 or lo_x > x1 or hi_z < z0 or lo_z > z1:
                    continue
                hs = SHIP_LINK_HEIGHTS
                if SHIP_LOW_CARGO and abs(b[1] - a[1]) <= SHIP_LOW_RISE:
                    hs = (SHIP_LOW_HEIGHT,) + tuple(hs)
                if any(not w.clear((a[0], a[1] + h, a[2]), (b[0], b[1] + h, b[2]), 0.0, 0.0)
                       for h in hs):
                    out.add((u, v))
                    out.add((v, u))
                    break
    _ship_links_cache.update(key=key, links=out)
    return out


# Dam's crane platforms (Nov 5: when the crane has swung its
# platform away, bots still walk across where it parks). Both cranes swing every ~22 s (run_ani_sw_crane1ama1 /
# crane2ama2 together, the u8 at body+21 the direction, 0 and 1 in turn).
# crane_cells.json (tools/crane_cells_from_replays.py): the path cells
# official players stood in only at some points of the cycle, with the bins
# (2 s of the 44 s cycle: time since the last run, + 22 s after a direction
# 1 run) in which nobody ever did. A path point in such a cell is closed in
# those bins; before the round's first run the cycle is in its last bin (the
# first run is a direction 0 one); with no run heard for longer than a
# cycle, all of them are closed. Titan's launch tower the same way (a player): its cycle is run_ani_t_m01ma1, every
# 73.35 s, one way only, and around it the rocket's blast, which official
# players kept clear of while it was due. match_settings "bot_cranes": false
# turns it off.
try:
    with open(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "crane_cells.json"),
              encoding="utf-8") as _fh:
        CRANE_CELLS = _json.load(_fh).get("maps") or {}
except (OSError, ValueError, AttributeError):
    CRANE_CELLS = {}
CRANE_REPEAT = 5.0            # s: the same run heard again (broadcast and ambient tick)
_crane_cache: dict = {}


def _crane_sent(map_id, msgs, now: float) -> None:
    d = CRANE_CELLS.get(str(map_id))
    if not d:
        return
    run = d["run"].encode()
    at = d.get("dir_at")
    for m in msgs:
        if m[:1] != b"\x98" or len(m) < 2 or m[2:2 + m[1]] != run:
            continue
        body = m[2 + m[1]:]
        if at is not None and len(body) <= int(at):
            continue
        direction = int(body[int(at)]) if at is not None else 0
        if _S.get("map") != map_id:
            _S.update({"map": map_id, "on": {}, "lift": None, "centre": None, "ship": None})
        prev = _S.get("crane")
        if prev and now - prev["t"] < CRANE_REPEAT and prev["dir"] == direction:
            continue
        _S["crane"] = {"t": now, "dir": direction}


def _cycle(d: dict):
    """(seconds one run lasts, bin seconds, bins) of a map's cycle."""
    size = float(d.get("bin", 2.0))
    period = float(d.get("period") or 2 * float(d.get("half", 22.0)))
    span = period / 2 if d.get("dir_at") is not None else period
    return span, size, int(math.ceil(period / size - 1e-9))


def crane_bin(map_id, now: float | None = None):
    """The bin of the map's moving-part cycle now (Dam's cranes, Titan's
    launch tower: see above), or None when no run has been heard for longer
    than one (or the map has none)."""
    d = CRANE_CELLS.get(str(map_id))
    if not d:
        return None
    span, size, nbins = _cycle(d)
    st = _S.get("crane") if _S.get("map") == map_id else None
    if not st:
        return nbins - 1
    now = time.monotonic() if now is None else now
    dt = now - st["t"]
    if dt < 0 or dt > span + 2 * size:
        return None
    phase = min(dt, span - 1e-3) + (span if st["dir"] else 0.0)
    return int(phase // size) % nbins


def crane_nodes(map_id, nodes) -> dict:
    """Path point -> the bins it's closed in (crane_cells.json)."""
    key = (str(map_id), id(nodes), len(nodes))
    if _crane_cache.get("nodes_key") == key:
        return _crane_cache["nodes"]
    d = CRANE_CELLS.get(str(map_id)) or {}
    cell = float(d.get("cell") or 100.0)
    cells = {tuple(int(v) for v in c[:3]): frozenset(int(b) for b in c[3]) for c in d.get("cells") or ()}
    out = {}
    for i, n in enumerate(nodes):
        shut = cells.get((int(n[0] // cell), int(n[1] // cell), int(n[2] // cell)))
        if shut:
            out[i] = shut
    _crane_cache.update(nodes_key=key, nodes=out)
    return out


CRANE_LINK_STEP = 50.0       # cm: a link's line is looked at this often


def crane_link_bins(map_id, nodes, edges) -> dict:
    """(u, v), u < v -> the bins it's closed in: those of every cycle cell its
    line passes (its ends included; feet height going from one end's to the
    other's), so a link across where the tower or a platform stands is
    closed as well as the points on it."""
    key = (str(map_id), id(nodes), len(nodes), id(edges))
    if _crane_cache.get("link_bins_key") == key:
        return _crane_cache["link_bins"]
    d = CRANE_CELLS.get(str(map_id)) or {}
    cell = float(d.get("cell") or 100.0)
    cells = {tuple(int(v) for v in c[:3]): frozenset(int(b) for b in c[3]) for c in d.get("cells") or ()}
    out = {}
    done: set = set()
    if cells:
        xs = {c[0] for c in cells}
        zs = {c[2] for c in cells}
        x0, x1, z0, z1 = (min(xs) - 1) * cell, (max(xs) + 2) * cell, (min(zs) - 1) * cell, (max(zs) + 2) * cell
        for u, es in enumerate(edges):
            if u >= len(nodes):
                break
            a = nodes[u]
            for v in es:
                if v == u or v >= len(nodes) or (min(u, v), max(u, v)) in done:
                    continue                  # (the links needn't be listed both ways)
                done.add((min(u, v), max(u, v)))
                b = nodes[v]
                if max(a[0], b[0]) < x0 or min(a[0], b[0]) > x1 or max(a[2], b[2]) < z0 or min(a[2], b[2]) > z1:
                    continue
                n = max(1, int(math.dist(a, b) // CRANE_LINK_STEP))
                bins: set = set()
                for k in range(n + 1):
                    f = k / n
                    p = (a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f, a[2] + (b[2] - a[2]) * f)
                    shut = cells.get((int(p[0] // cell), int(p[1] // cell), int(p[2] // cell)))
                    if shut:
                        bins |= shut
                if bins:
                    out[(min(u, v), max(u, v))] = frozenset(bins)
    _crane_cache.update(link_bins_key=key, link_bins=out)
    return out


def crane_blocked_links(map_id, nodes, edges, now: float | None = None, always: bool = False) -> set:
    """Links closed right now by the map's moving-part cycle, both ways.
    always: every cycle cell's links, whatever the cycle (Nov 9, a player on
    Dam: bots still walked where a platform had swung away;
    match_settings "crane_closed_maps")."""
    if str(map_id) not in CRANE_CELLS or not nodes or not edges:
        return set()
    b = None if always else crane_bin(map_id, now)
    key = (str(map_id), id(nodes), len(nodes), id(edges), b)
    if _crane_cache.get("links_key") == key:
        return _crane_cache["links"]
    out = set()
    for (u, v), shut in crane_link_bins(map_id, nodes, edges).items():
        if b is None or b in shut:
            out.add((u, v))
            out.add((v, u))
    _crane_cache.update(links_key=key, links=out)
    return out


class Box:
    """A box turned by yaw (degrees; the .bsn's convention: world = pos +
    rotate(-yaw)(local)), as a wall for the bots' eyes and paths."""
    def __init__(self, pos, yaw: float, lo, hi, grow: float = 0.0):
        self.pos = tuple(float(v) for v in pos)
        a = math.radians(-float(yaw))
        self.c, self.s = math.cos(a), math.sin(a)
        self.lo = (lo[0] - grow, lo[1], lo[2] - grow)
        self.hi = (hi[0] + grow, hi[1], hi[2] + grow)

    def local(self, p):
        x, y, z = p[0] - self.pos[0], p[1] - self.pos[1], p[2] - self.pos[2]
        return (x * self.c - z * self.s, y, x * self.s + z * self.c)

    def world(self, q):
        return (self.pos[0] + q[0] * self.c + q[2] * self.s, self.pos[1] + q[1],
                self.pos[2] - q[0] * self.s + q[2] * self.c)

    def inside(self, p) -> bool:
        q = self.local(p)
        return all(self.lo[k] <= q[k] <= self.hi[k] for k in range(3))

    def clear(self, a, b, skip_a: float = 30.0, skip_b: float = 30.0) -> bool:
        la, lb = self.local(a), self.local(b)
        length = math.dist(a, b)
        if length < 1e-6:
            return not self.inside(a)
        t0, t1 = skip_a / length, 1.0 - skip_b / length
        for k in range(3):
            d = lb[k] - la[k]
            if abs(d) < 1e-9:
                if la[k] < self.lo[k] or la[k] > self.hi[k]:
                    return True
                continue
            u, v = (self.lo[k] - la[k]) / d, (self.hi[k] - la[k]) / d
            if u > v:
                u, v = v, u
            t0, t1 = max(t0, u), min(t1, v)
            if t0 > t1:
                return True
        return False

    def push_out(self, p, gap: float = 35.0):
        """p, or the nearest spot at least gap cm outside the box (same height)."""
        q = list(self.local(p))
        if not (self.lo[0] - gap < q[0] < self.hi[0] + gap and self.lo[2] - gap < q[2] < self.hi[2] + gap):
            return list(p)
        moves = [(q[0] - (self.lo[0] - gap), 0, self.lo[0] - gap), ((self.hi[0] + gap) - q[0], 0, self.hi[0] + gap),
                 (q[2] - (self.lo[2] - gap), 2, self.lo[2] - gap), ((self.hi[2] + gap) - q[2], 2, self.hi[2] + gap)]
        _d, k, v = min(moves)
        q[k] = v
        w = self.world(q)
        return [w[0], float(p[1]), w[2]]


# Search and Destroy's bomb-site desks (Oct 30). They stand only while
# the mode's layers are on, so they're no part of the sight grids; in a
# Search and Destroy match they are walls for the bots' eyes and paths
# (snd_desks.json, from each map's .bsn and the desk's mesh).
try:
    with open(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "snd_desks.json"),
              encoding="utf-8") as _fh:
        _DESKS = _json.load(_fh)
except (OSError, ValueError):
    _DESKS = {}


def desks(map_id, grow: float = 0.0) -> list:
    loc = _DESKS.get("local") or {}
    rows = (_DESKS.get("maps") or {}).get(str(map_id)) or []
    if not loc:
        return []
    return [Box(r[:3], r[3], loc["lo"], loc["hi"], grow) for r in rows]


def blocks(src, dst, mover, skip: float = 30.0) -> bool:
    """Does a mover (a box, or a small sight grid) stand between src and dst?
    skip: cm of the line left out next to each end (a grid's clear())."""
    if hasattr(mover, "clear"):
        return not mover.clear(src, dst, skip, skip)
    return segment_hits_box(src, dst, mover)


# Ironwork's walk-up doors (Nov 4). They open while anyone (players and bots) stands in their
# trigger box (map_triggers.zones_tick: 98 <door>_enter / _leave) and are
# props that move, so the bots' sight grid has open doorways there
# (tools/prop_walls.py leaves out whatever moves). The panels as placed
# (ironwork.bsn, closed): metaldoor_02.b3d (dr_01-04: 7.4 m wide, 4.4 m
# tall, 25 cm thick; the -90 yaw pair at scale 0.76 x 0.83: 3.7 m tall) and
# two engine primitive boxes (dr_05/06: 5 x 500 x 375 cm, scale 0.05 x 5 x
# 3.75 from their corner, which matches their trigger boxes). A door shuts its
# doorway for the bots' eyes once nobody is in its box and DOOR_CLOSE_SECONDS
# have passed since the last one left.
DOOR_PANELS = {
    1008: {"iw_dr_01": (-718.0, 18.0, 6.0, 446.0, 1639.0, 1664.0),
           "iw_dr_02": (-718.0, 18.0, 4.0, 444.0, -2061.0, -2036.0),
           "iw_dr_03": (-1646.0, -1627.0, 154.0, 519.0, 342.0, 1078.0),
           "iw_dr_04": (-1646.0, -1627.0, 154.0, 519.0, -1658.0, -922.0),
           "iw_dr_05": (620.0, 625.0, 0.0, 500.0, 714.0, 1089.0),
           "iw_dr_06": (625.0, 630.0, 0.0, 500.0, -1488.0, -1113.0)},
    # Bio Lab (farm.bsn): metaldoor_02.b3d at scale 0.42 x 0.56 x 0.24 / 0.55
    1015: {"t_d1": (-1534.0, -1224.0, 24.0, 271.0, 482.0, 489.0),
           "t_d3": (-1451.0, -1141.0, 21.0, 268.0, -1577.0, -1563.0)},
}
# Checked against the official hit lines (C 90) that cross a panel: Ironwork
# 61 of 65 had the shooter or the spot hit in the door's trigger box (open
# for them; the other 4 long shots past iw_dr_02 / 04), Bio Lab 15 of 15.
DOOR_CLOSE_SECONDS = 1.0


def door_walls(map_id, now: float | None = None) -> list:
    """The walk-up doors that are shut right now (boxes, as blockers)."""
    panels = DOOR_PANELS.get(map_id)
    if not panels:
        return []
    from . import map_triggers
    ms = map_triggers._S
    zones = (ms.get("zones") or {}) if ms.get("map") == map_id else {}
    now = time.monotonic() if now is None else now
    out = []
    for door, box in panels.items():
        st = zones.get(door) or {}
        if st.get("in"):
            continue                      # someone at it: open
        last = st.get("last")
        if last is not None and now - last[0] < DOOR_CLOSE_SECONDS:
            continue                      # still closing
        out.append(box)
    return out


# Titan's rocket and its launch tower (Dec 23). A placed prop that moves: its stages come up out of the pit one by one on a carousel, are stacked in the tower,
# launched 41 s after the run began, and all of it starts again after 73.35 s. The sight grid had none of it, so the bots
# saw and shot through it. The original's bullets stop at it (6 Titan recordings: 230 ended on these parts as they stood
# at that moment, none went through a stage). titan_rocket.json and map_sight/titan_rocket_*.bin:
# tools/titan_rocket.py. The run's start is _crane_sent's; before the first one it stands as placed. match_settings
# "bot_rocket_walls" (off unless set).
try:
    with open(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "titan_rocket.json"), encoding="utf-8") as _fh:
        ROCKET = _json.load(_fh)
except (OSError, ValueError):
    ROCKET = {}
ROCKET_MAP = 1001
ROCKET_GONE_Y = 4000.0        # cm up: a launched stage, far over everybody
ROCKET_STEP = 0.1             # s: the parts are placed anew this often
_rocket_cache: dict = {}


class TurnedGrid:
    """A small sight grid of a part that turns round the vertical and moves: a line is looked at from the part's side."""
    __slots__ = ("g", "c", "s", "x", "y", "z", "mx", "mz", "r2", "y0", "y1")

    def __init__(self, g, yaw: float, x: float, y: float, z: float):
        a = math.radians(yaw)
        self.g, self.c, self.s, self.x, self.y, self.z = g, math.cos(a), math.sin(a), x, y, z
        cx, cz = g.ox + g.sx * g.v / 2.0, g.oz + g.sz * g.v / 2.0
        self.mx, self.mz = x + cx * self.c - cz * self.s, z + cx * self.s + cz * self.c
        self.r2 = (g.sx * g.v / 2.0) ** 2 + (g.sz * g.v / 2.0) ** 2
        self.y0, self.y1 = y + g.oy, y + g.oy + g.sy * g.v

    def _in(self, p) -> tuple:
        dx, dz = p[0] - self.x, p[2] - self.z
        return dx * self.c + dz * self.s, p[1] - self.y, dz * self.c - dx * self.s

    def clear(self, a, b, skip_a: float = 30.0, skip_b: float = 30.0) -> bool:
        if max(a[1], b[1]) < self.y0 or min(a[1], b[1]) > self.y1:
            return True
        dx, dz = b[0] - a[0], b[2] - a[2]
        n = dx * dx + dz * dz
        f = 0.0 if n < 1e-6 else min(1.0, max(0.0, ((self.mx - a[0]) * dx + (self.mz - a[2]) * dz) / n))
        if (a[0] + dx * f - self.mx) ** 2 + (a[2] + dz * f - self.mz) ** 2 > self.r2:
            return True                          # passes it by
        return self.g.clear(self._in(a), self._in(b), skip_a, skip_b)

    def solid_at(self, p) -> bool:
        return self.g.solid_at(self._in(p))

    def floor_below(self, x: float, y: float, z: float, depth: float):
        lx, ly, lz = self._in((x, y, z))
        got = self.g.floor_below(lx, ly, lz, depth)
        return None if got is None else got + self.y


def _rocket_at(rows: list, frame: float) -> tuple:
    i = max(1, min(len(rows) - 1, bisect.bisect_right(rows, frame, key=lambda r: r[0])))
    a, b = rows[i - 1], rows[i]
    f = min(1.0, max(0.0, (frame - a[0]) / max(1, b[0] - a[0])))
    return tuple(a[n] + (b[n] - a[n]) * f for n in range(1, 5))


def rocket_parts(since: float) -> list:
    """The rocket's and the tower's parts `since` seconds after the run began."""
    from . import sight3d
    out = []
    frame = min(max(0.0, since) * float(ROCKET.get("fps") or 30.0), float(ROCKET.get("frames") or 1) - 1.0)
    for name, rows in (ROCKET.get("parts") or {}).items():
        g = sight3d.part_for("titan_rocket_" + name)
        yaw, x, y, z = _rocket_at(rows, frame)
        if g is not None and y < ROCKET_GONE_Y:
            out.append(TurnedGrid(g, yaw, x, y, z))
    return out


def rocket_walls(map_id, now: float | None = None) -> list:
    if map_id != ROCKET_MAP or not ROCKET:
        return []
    now = time.monotonic() if now is None else now
    st = _S.get("crane") if _S.get("map") == map_id else None
    since = 0.0
    if st:
        since = now - st["t"]
        if since < 0 or since > float(ROCKET["frames"]) / float(ROCKET["fps"]) + 4.0:
            return []                            # no run heard for longer than one takes: nobody knows where it is
    key = int(since / ROCKET_STEP)
    if _rocket_cache.get("key") != key:
        _rocket_cache.update(key=key, parts=rocket_parts(key * ROCKET_STEP))
    return list(_rocket_cache["parts"])


def blockers(map_id, now: float | None = None, train_walls: bool = True, gate_walls_on: bool = True,
             rocket_walls_on: bool = False) -> list:
    """(xmin, xmax, ymin, ymax, zmin, zmax) of each train running now (Bio
    Lab's while it is on the map, unless train_walls is off), and the
    elevator doorways that are shut; Tower's turning centre as a small sight
    grid (blocks() tells either kind)."""
    now = time.monotonic() if now is None else now
    walls = (centre_walls(map_id, now) + ship_walls(map_id, now) + press_walls(map_id, now)
             + bar_walls(map_id, now) + door_walls(map_id, now)
             + (gate_walls(map_id, now) if gate_walls_on else [])
             + (rocket_walls(map_id, now) if rocket_walls_on else []))
    hz = HAZARDS.get(map_id)
    if not hz or _S.get("map") != map_id:
        return walls
    out = walls + lift_walls(map_id, now)
    for i, st in list(_S["on"].items()):
        h = hz[i] if i < len(hz) else None
        if h is None or "box" not in h or now >= st["until"]:
            continue
        b = h["box"]
        sign = 1.0 if b["speed"] > 0 else -1.0
        front = b["z0"] + b["speed"] * (now - st["start"]) + sign * b["z_half"]
        rear = front - sign * 2.0 * b["z_half"]
        out.append((b["x"][0] - b["x"][1], b["x"][0] + b["x"][1], TRAIN_FLOOR_Y, TRAIN_ROOF_Y,
                    min(front, rear), max(front, rear)))
    if train_walls:
        out.extend(train_boxes(map_id, now))
    return out


# Bio Lab's train as a wall (Nov 10, and bots shot them through them). Its
# kill volumes above are only where it kills while it moves; its body is
# farm's prop train.msh placed in farm.bsn at (-2414.4, -86.1, -4000.0)
# turned 180 degrees and moved along z by train_ani.bea (hazard_anims.json
# biolab_train: world z = placed z - its run): two locomotives with two cars
# between, 3.24 m wide (x -162.2 to 162.2), with 2 m gaps between them from
# the rails up to the roof's connectors (no triangle there from y 0.7 to 364:
# the official players stood and shot through those gaps, at z -287..-88 and
# -1281..-1070, while it stood there). Each one, as it stands at the
# platform, from the rails to its roof (y 405; above it only the pantographs).
# While it is on the map, moving or standing, the bots' eyes don't go through
# them (blockers) and their paths don't cross them (train_blocked_links: a
# link that passes through one at a walker's knees, chest or head).
# match_settings "bot_train_walls": false goes back.
TRAIN_BODY = {1015: {"hazard": 0, "x": (-2576.6, -2252.2), "y": (-85.4, 319.1),
                     "cars": ((-4000.0, -2264.0), (-2065.0, -1281.0), (-1070.0, -287.0), (-88.0, 1647.0))}}
TRAIN_LINK_HEIGHTS = (40.0, 100.0, 160.0)


def train_offset(map_id, now: float | None = None):
    """How far Bio Lab's train is from where it stands at the platform (its
    run, cm along z), or None while it isn't on the map."""
    tb = TRAIN_BODY.get(map_id)
    hz = HAZARDS.get(map_id)
    if tb is None or not hz or _S.get("map") != map_id:
        return None
    st = (_S.get("on") or {}).get(tb["hazard"])
    now = time.monotonic() if now is None else now
    if st is None or now >= st["until"]:
        return None
    return anim_z(hz[tb["hazard"]]["anim"], now - st["start"])


def train_boxes(map_id, now: float | None = None) -> list:
    """(xmin, xmax, ymin, ymax, zmin, zmax) of each locomotive and car of
    Bio Lab's train where it is now ([] while it isn't on the map)."""
    z = train_offset(map_id, now)
    if z is None:
        return []
    tb = TRAIN_BODY[map_id]
    return [(tb["x"][0], tb["x"][1], tb["y"][0], tb["y"][1], z0 - z, z1 - z) for z0, z1 in tb["cars"]]


def _slab(a, b, k: int, lo: float, hi: float):
    """The part (t0, t1) of the segment a-b with lo <= coordinate k <= hi, or None."""
    d = b[k] - a[k]
    if abs(d) < 1e-9:
        return (0.0, 1.0) if lo <= a[k] <= hi else None
    u, v = (lo - a[k]) / d, (hi - a[k]) / d
    if u > v:
        u, v = v, u
    u, v = max(u, 0.0), min(v, 1.0)
    return (u, v) if u <= v else None


_train_span_cache: dict = {}


def train_link_spans(map_id, nodes, edges) -> dict:
    """{(u, v): (zlo, zhi)}: the stretch along the track (z) where link u-v
    passes through the train's track at body height (both ways)."""
    tb = TRAIN_BODY.get(map_id)
    if tb is None or not nodes:
        return {}
    key = (map_id, id(nodes), len(nodes), id(edges))
    if _train_span_cache.get("key") == key:
        return _train_span_cache["spans"]
    (x0, x1), (y0, y1) = tb["x"], tb["y"]
    spans: dict = {}
    for u, es in enumerate(edges):
        if u >= len(nodes):
            break
        a = nodes[u]
        for v in es:
            if v >= len(nodes):
                continue
            b = nodes[v]
            if max(a[0], b[0]) < x0 or min(a[0], b[0]) > x1:
                continue
            lo_z = hi_z = None
            for h in TRAIN_LINK_HEIGHTS:
                p, q = (a[0], a[1] + h, a[2]), (b[0], b[1] + h, b[2])
                sx, sy = _slab(p, q, 0, x0, x1), _slab(p, q, 1, y0, y1)
                if sx is None or sy is None:
                    continue
                t0, t1 = max(sx[0], sy[0]), min(sx[1], sy[1])
                if t0 > t1:
                    continue
                za, zb = p[2] + (q[2] - p[2]) * t0, p[2] + (q[2] - p[2]) * t1
                lo_z = min(za, zb) if lo_z is None else min(lo_z, za, zb)
                hi_z = max(za, zb) if hi_z is None else max(hi_z, za, zb)
            if lo_z is not None:
                for link in ((u, v), (v, u)):
                    old = spans.get(link)
                    spans[link] = (lo_z, hi_z) if old is None else (min(old[0], lo_z), max(old[1], hi_z))
    _train_span_cache.update(key=key, spans=spans)
    return spans


def train_blocked_links(map_id, nodes, edges, now: float | None = None) -> set:
    """The links Bio Lab's train stands across now (both ways)."""
    cars = [(b[4], b[5]) for b in train_boxes(map_id, now)]
    if not cars:
        return set()
    return {link for link, (lo, hi) in train_link_spans(map_id, nodes, edges).items()
            if any(hi >= z0 and lo <= z1 for z0, z1 in cars)}


# Riding a Station train (Oct 31: a CTF flag dropped on the moving
# train rides it out of the station and comes back with it, in every game):
# on its roof (the official riders stood at y 351; a carrier who drops it
# mid-jump is higher) along its whole body.
RIDE_Y = (250.0, 600.0)


def train_under(map_id, pos, now: float | None = None):
    """(hazard index, run start, offset from the train's centre in z) of the
    running train whose roof pos is on, else None."""
    hz = HAZARDS.get(map_id)
    if not hz or pos is None or _S.get("map") != map_id:
        return None
    now = time.monotonic() if now is None else now
    for i, st in list(_S["on"].items()):
        h = hz[i] if i < len(hz) else None
        if h is None or "box" not in h or now >= st["until"]:
            continue
        b = h["box"]
        centre = b["z0"] + b["speed"] * (now - st["start"])
        if (abs(pos[0] - b["x"][0]) <= b["x"][1] + 50.0 and RIDE_Y[0] <= pos[1] <= RIDE_Y[1]
                and abs(pos[2] - centre) <= b["z_half"]):
            return i, st["start"], pos[2] - centre
    return None


def train_run(map_id, i: int, now: float | None = None):
    """The start of train i's run now under way, or None while it's off the map."""
    if _S.get("map") != map_id:
        return None
    st = _S["on"].get(i)
    now = time.monotonic() if now is None else now
    if st is None or now >= st["until"]:
        return None
    return st["start"]


def riding_pos(map_id, i: int, dz: float, x: float, y: float, now: float | None = None):
    """Where something riding train i, dz from its centre, is now; None while
    that train is off the map."""
    start = train_run(map_id, i, now)
    if start is None:
        return None
    now = time.monotonic() if now is None else now
    b = HAZARDS[map_id][i]["box"]
    return [x, y, b["z0"] + b["speed"] * (now - start) + dz]


def segment_hits_box(a, b, box) -> bool:
    """Does the segment a-b pass through the box (slab test)?"""
    t0, t1 = 0.0, 1.0
    for k in range(3):
        lo, hi = box[2 * k], box[2 * k + 1]
        d = b[k] - a[k]
        if abs(d) < 1e-9:
            if a[k] < lo or a[k] > hi:
                return False
            continue
        u, v = (lo - a[k]) / d, (hi - a[k]) / d
        if u > v:
            u, v = v, u
        t0, t1 = max(t0, u), min(t1, v)
        if t0 > t1:
            return False
    return True


def attack(target: int, hp: float) -> bytes:
    """Attack bf from the target itself (the official 62-byte form)."""
    return (b"\xbf" + struct.pack("<IBf", target, 2, max(hp, 0.0))
            + struct.pack("<IH", target, WEAPON) + bytes(4) + b"\x08" + bytes(41))


def event(map_id, pid: int, i: int = 0) -> bytes:
    """98 death<n> naming the victim on the hazard's trigger object (None for a hazard with no trigger of its own:
    Riverside's river)."""
    h = HAZARDS[map_id][i]
    if "event" not in h:
        return None
    body = struct.pack("<I", pid & 0xFFFFFFFF) + h["object"] + bytes(21) + b"\x01" + bytes(4)
    return h["event"] + body
