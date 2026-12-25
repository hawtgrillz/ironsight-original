# SPDX-License-Identifier: AGPL-3.0-only
"""Battle Royale (Solo), mode 45 (gamemode_brm.lua): everyone for themselves,
one life, a knife to start (player_role.lua royal_player: slots 0-3 empty,
the melee held), guns lying about the map, and a barrier that closes in;
the last one standing wins.

The barrier is the game's own: BattleRoyaleBarrierInfo fd (the client's
opcode name table, 0x14012e9f0; parser 0x1401526b0):
  fd 00 <u32 radius> <3 x i16 centre>                  a barrier standing still
  fd 01 <u32 radius> <u32 next radius> <u32 speed cm/s> <u32 wait ms>
        <3 x i16 centre> <3 x i16 next centre>         after the wait it closes
                                                       to the next circle at
                                                       that speed, the centre
                                                       moving along with it
The radius is a radius (the per-frame update 0x140151be0 puts the edge at
centre + radius x the direction). The schedule is the script's: the map's
barrier_max_size (map lua: Downtown 25,000, Outpost and Rust 20,000), five
steps (barrier_step_count), each after a 30 s wait (barrier_wait_time), the
first to 60 % (barrier_first_next_range_rate) then 50 % each
(barrier_next_range_rate), at 450 cm/s slowing x0.8 a step to no less than
150 (barrier_max_speed / speed_reduce_rate / min_speed). Outside it costs 5
hp a second (barrier_damage, every barrier_update_second), x1.2 a step
(barrier_next_damage_rate). The centre: the map's barrier1 object
(Downtown, Outpost); the next centre a random spot keeping the next circle
inside the current one.

The script's loot (lua_call_create_drop_item_list, the Bomber_random_box
NPCs at sz_box_a / sz_box_b) has no recording to go by: here guns lie at
random path points from the start (one magazine each,
weapon_one_magazine) with magazine supplies among them, and the bots find
a gun of their own a while in. Not built: the downed state and revive.
match_settings "brm_royale" (off unless set).
"""
from __future__ import annotations

import json
import math
import os
import random

MODE = 45
STEPS = 5
WAIT_S = 30.0
FIRST_RATE = 0.6
NEXT_RATE = 0.5
MAX_SPEED, MIN_SPEED, SPEED_RATE = 450.0, 150.0, 0.8
DAMAGE, DAMAGE_RATE = 5.0, 1.2
TICK_S = 1.0
DEFAULT_SIZE = 11000.0
# (Nov 15, a player's report:
# the Mk18 14 and the K1A 74 have no item in item_list, out)
LOOT_GUNS = (1, 2, 3, 5, 6, 7, 9, 12, 16, 18, 21, 29, 34,           # rifles
             60, 61, 62, 69, 71, 78,                                 # SMGs
             189, 191, 192,                                          # shotguns
             112, 116, 119, 124,                                     # snipers
             150, 154, 155)                                          # machine guns
PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "brm_data.json")

try:
    with open(PATH, encoding="utf-8") as _fh:
        DATA = json.load(_fh)
except (OSError, ValueError):
    DATA = {}


def reset(on: bool = False, map_id=None) -> None:
    S.clear()
    S.update(on=bool(on), map=map_id, start=None, plan=[], tick_at=None, winner=None, sent=0,
             armed=set())


try:
    S   # a hot reload keeps the running match's state
except NameError:
    S: dict = {}
    reset()


def active() -> bool:
    return bool(S.get("on"))


def map_info(map_id) -> dict:
    return (DATA.get("maps") or {}).get(str(map_id)) or {}


def plan(map_id, centre=None, rng=None, points=None, wait_s: float | None = None) -> list[dict]:
    """The barrier's steps: [{"at": wait start (s from the round start),
    "r0", "r1", "speed", "c0", "c1", "close_at", "end_at", "damage"}].
    wait_s: the wait before each step closes (barrier_wait_time; WAIT_S, Battle Royale Solo's, when None)."""
    wait = WAIT_S if wait_s is None else float(wait_s)
    rng = rng or random
    info = map_info(map_id)
    r = float(info.get("size") or DEFAULT_SIZE)
    c = list(centre or info.get("centre") or [0.0, 0.0, 0.0])
    t = 0.0
    speed = MAX_SPEED
    out = []
    for step in range(STEPS):
        nr = r * (FIRST_RATE if step == 0 else NEXT_RATE)
        room = r - nr
        cands = [p for p in (points or []) if math.hypot(p[0] - c[0], p[2] - c[2]) <= room]
        if cands:
            p = rng.choice(cands)
            nc = [float(p[0]), float(c[1]), float(p[2])]
        else:
            a = rng.uniform(0.0, 2.0 * math.pi)
            d = rng.uniform(0.0, room)
            nc = [c[0] + d * math.cos(a), c[1], c[2] + d * math.sin(a)]
        close_at = t + wait
        end_at = close_at + (r - nr) / speed
        out.append({"at": t, "r0": r, "r1": nr, "speed": speed, "c0": c, "c1": nc,
                    "close_at": close_at, "end_at": end_at, "damage": DAMAGE * DAMAGE_RATE ** step})
        r, c, t = nr, nc, end_at
        speed = max(MIN_SPEED, speed * SPEED_RATE)
    return out


def start(now: float, map_id, points=None, rng=None) -> None:
    S["start"] = now
    S["plan"] = plan(map_id, rng=rng, points=points)
    S["tick_at"] = now + TICK_S
    S["sent"] = 0


def circle(now: float):
    """(centre, radius, damage a second) of the barrier now, or None."""
    if S.get("start") is None or not S.get("plan"):
        return None
    t = now - S["start"]
    for st in S["plan"]:
        if t < st["close_at"]:
            return st["c0"], st["r0"], st["damage"]
        if t < st["end_at"]:
            k = (t - st["close_at"]) / max(1e-6, st["end_at"] - st["close_at"])
            c = [a + (b - a) * k for a, b in zip(st["c0"], st["c1"])]
            return c, st["r0"] + (st["r1"] - st["r0"]) * k, st["damage"]
    last = S["plan"][-1]
    return last["c1"], last["r1"], last["damage"] * DAMAGE_RATE


def outside(pos, now: float) -> float:
    """The barrier's damage for someone at pos, 0 inside it."""
    c = circle(now)
    if c is None or pos is None:
        return 0.0
    centre, r, dmg = c
    return dmg if math.hypot(pos[0] - centre[0], pos[2] - centre[2]) > r else 0.0


def _i16(v: float) -> int:
    return max(-32768, min(32767, int(round(v))))


def standing_msg(radius: float, centre) -> bytes:
    import struct
    return b"\xfd\x00" + struct.pack("<I3h", int(radius), *(_i16(v) for v in centre))


def step_msg(st: dict, now: float) -> bytes:
    """fd 01 for a step, sent as its wait starts (the wait left in ms)."""
    import struct
    wait_ms = max(0, int((S["start"] + st["close_at"] - now) * 1000))
    return (b"\xfd\x01" + struct.pack("<IIII", int(st["r0"]), int(st["r1"]), int(st["speed"]), wait_ms)
            + struct.pack("<3h3h", *(_i16(v) for v in st["c0"]), *(_i16(v) for v in st["c1"])))


def due_msgs(now: float) -> list[bytes]:
    """The barrier messages whose time has come: each step's fd 01 at the
    start of its wait (the first with the round)."""
    out = []
    if S.get("start") is None:
        return out
    t = now - S["start"]
    while S["sent"] < len(S["plan"]) and t >= S["plan"][S["sent"]]["at"]:
        out.append(step_msg(S["plan"][S["sent"]], now))
        S["sent"] += 1
    return out + sync_msgs(now)


# (Dec 24, a tester) While it closes, the game pulls
# its own circle back towards the last radius the server named (0x140151e95: each frame its circle goes on at the step's
# speed, then a frame's share of the way to +0x5C, which an fd 00 or fd 01 writes). With the step's fd 01 alone that is
# the old radius, so it came in by some 4.5 m (one second of the speed) and stood there while the server's went on. So
# the server names the radius all the while: fd 00 with the circle as it is now, every SYNC_S, and once more at the end.
SYNC_S = 0.5


def sync_msgs(now: float) -> list[bytes]:
    t = now - S["start"]
    st = next((x for x in S.get("plan") or () if x["close_at"] <= t < x["end_at"]), None)
    if st is None:
        if S.pop("sync_at", None) is None:
            return []
    elif now < (S.get("sync_at") or 0.0):
        return []
    else:
        S["sync_at"] = now + SYNC_S
    c, r, _damage = circle(now)
    return [standing_msg(r, c)]


KEEP_RATE, KEEP_AHEAD_S = 0.9, 12.0


def keep_in(now: float):
    """(x, z, radius) of where a bot does well to be: well inside the barrier, the next circle from shortly before it closes."""
    if S.get("start") is None or not S.get("plan"):
        return None
    t = now - S["start"]
    st = next((x for x in S["plan"] if t < x["end_at"]), S["plan"][-1])
    c, r = (st["c1"], st["r1"]) if t >= st["close_at"] - KEEP_AHEAD_S else (st["c0"], st["r0"])
    return float(c[0]), float(c[2]), r * KEEP_RATE


def current_msg(now: float) -> bytes | None:
    """For someone joining under way: the step in progress, or the last circle."""
    if S.get("start") is None or not S.get("plan"):
        return None
    t = now - S["start"]
    for st in S["plan"]:
        if t < st["end_at"]:
            if t < st["close_at"]:
                return step_msg(st, now)
            c, r, _d = circle(now)
            import struct
            # (a wait of 1 ms: with 0 the game reads the message and keeps nothing of it, 0x1401527c1)
            return (b"\xfd\x01" + struct.pack("<IIII", int(r), int(st["r1"]), int(st["speed"]), 1)
                    + struct.pack("<3h3h", *(_i16(v) for v in c), *(_i16(v) for v in st["c1"])))
    last = S["plan"][-1]
    return standing_msg(last["r1"], last["c1"])


def damage_due(now: float) -> bool:
    if S.get("tick_at") is None or now < S["tick_at"]:
        return False
    S["tick_at"] = now + TICK_S
    return True


def loot_plan(points, n_guns: int, n_mags: int, rng=None) -> tuple[list, list]:
    """Where the guns and magazines lie: ([(gun, pos)], [pos]) on distinct
    path points (as many as there are)."""
    rng = rng or random
    pts = [list(p) for p in points or []]
    rng.shuffle(pts)
    guns = [(rng.choice(LOOT_GUNS), pts[i]) for i in range(min(n_guns, len(pts)))]
    mags = [pts[n_guns + i] for i in range(min(n_mags, max(0, len(pts) - n_guns)))]
    return guns, mags


# Places (Dec 17, a tester's PC test, BR Solo on Downtown). The
# results screen of a Battle Royale shows "#<n>" (the game, 0x1402A4900, when the results' mode byte is 45: "  #%d")
# from the u8 after the stats block of the player's own record in FinishGameResult e1 (0x1402DA810 files it at
# +0x7AB0); ours sent 0 there. track() keeps who went out in which order (from the living list each look);
# place_of() gives 1 to the winner, then those alive at the end by kills and health, then the rest in the reverse
# order they went out.
def track(alive: list) -> None:
    """Note who is alive now: alive = [(key, kills, hp)]."""
    seen = S.setdefault("seen", [])
    out = S.setdefault("out", [])
    keys = [a[0] for a in alive]
    for k in keys:
        if k not in seen:
            seen.append(k)
    now_alive = set(keys)
    for k in seen:
        if k not in now_alive and k not in out:
            out.append(k)
    for k in keys:
        if k in out:
            out.remove(k)                     # (a revive) back in
    S["alive_last"] = [tuple(a) for a in alive]


def place_of(key) -> int:
    """The place of a stat key in this match: 1 the winner; 0 when it never took part."""
    seen = S.get("seen") or []
    if key not in seen:
        return 0
    winner = S.get("winner")
    if key == winner:
        return 1
    out = S.get("out") or []
    if key in out:
        return len(seen) - out.index(key)
    alive = sorted((a for a in (S.get("alive_last") or []) if a[0] != winner), key=lambda a: (-a[1], -a[2]))
    first = 2 if winner is not None else 1
    for i, a in enumerate(alive):
        if a[0] == key:
            return first + i
    return 0


def decide(alive: list) -> object:
    """The last one standing: alive = [(key, kills, hp)]; returns its key
    when one is left (None for none, or more than one)."""
    track(alive)
    if len(alive) == 1 and S.get("winner") is None:
        S["winner"] = alive[0][0]
    return S.get("winner")


def at_time(alive: list):
    """The clock ran out with several alive: the most kills, then hp."""
    track(alive)
    if S.get("winner") is None and alive:
        S["winner"] = max(alive, key=lambda a: (a[1], a[2]))[0]
    return S.get("winner")
