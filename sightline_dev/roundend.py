# SPDX-License-Identifier: AGPL-3.0-only
"""Every round, grenade and thrown thing the server told the games about (S 9b) gets its end (S 8f), also when its
shooter dies before it goes off (Dec 22; a report).

The shooter's own game says where a round went off (8f) and the server passes that on. When that never comes, the other
games keep the round: ours dropped launcher rounds and drone shells silently after 15 s, let an M320 or EMP MSGL round
wait for its 10 s fuse, and took a knife or bolt nobody had seen land away with 99 01 alone, which doesn't remove it.

Official (118 recordings): the shooter's death changes nothing. All 134 frags, 33 Semtex, 17 flashes, 23 smokes and 3
launcher rounds (2 M320, 1 EMP Launcher) in the air when their shooter died went off as ever, at their own time, with
99 01 <round> 1 and 8f. So here: what has no 8f by its time is ended by the server, a launcher round of a
dead shooter where it would have hit (the map's 3D grid), a grenade where it was last seen, with its blast; a round
whose place isn't known is only taken away, it hurts nobody.
"""
from __future__ import annotations

import math
import struct
import threading

PLACED = frozenset({223, 224, 225})              # remote bomb, S-mine, claymore: they wait; b8 at the owner's respawn
KNIVES = frozenset({226, 227, 194, 201, 252})    # knife, tomahawk, bolts, snowball: 99 01 1 has to come with an 8f
SNOWBALL = 252
QUIET = KNIVES | {230, 217, 233, 236}            # and smoke, decoy, health, incendiary: no blast when they end here
LAUNCHED = {193: (3500.0, 290.0), 205: (3500.0, 290.0),          # M320, EMP MSGL: cm/s, cm/s2 down (official flights)
            198: (3800.0, 0.0), 249: (3800.0, 0.0),              # EMP Launcher, Rocket Battle's
            9100: (2000.0, 0.0), 9106: (15000.0, 0.0), 9115: (25000.0, 0.0)}      # DART, Zeus, the walkers' cannon
FLIGHT_MAX_S = 4.0
LAUNCHED_WAIT_S = 6.0         # the shooter alive: their game says so within 4.9 s (official); then we do
DEAD_WAIT_S = 0.6             # the shooter dead: this long after it would have hit
FUSE_WAIT_S = 1.5             # grenades: after their fuse (bots.on_throw's own fallback comes at 0.6)
FIRE_WAIT_S = 5.0             # an incendiary burns on past its fuse
STATE_WAIT_S = 0.5            # a knife told gone (99 01 1) and no 8f with it
STEP_S = 0.05
MAX_ROUNDS = 1500
OPS = frozenset((0x9B, 0x8F, 0x99, 0xB8, 0xB4))

_LOCK = threading.Lock()


def _finite(v) -> bool:
    return all(math.isfinite(x) and abs(x) < 1e6 for x in v)


def note_sent(rounds: dict, msgs, now: float, owner_of=None) -> None:
    """The server's own messages to everyone: a new round (9b), or one that has ended (8f, b8, picked up b4)."""
    for m in msgs:
        op = m[0] if m else 0
        if op not in OPS:
            continue
        if op == 0x9B:
            if len(m) < 68:
                continue
            gun, obj = struct.unpack_from("<HI", m, 1)
            at, way = struct.unpack_from("<3f", m, 7), struct.unpack_from("<3f", m, 31)
            fuse, firer = struct.unpack_from("<II", m, 60)
            if gun in PLACED or not _finite(at + way):
                continue
            owner = owner_of(obj, firer) if owner_of is not None else (firer, False)
            with _LOCK:
                if len(rounds) >= MAX_ROUNDS:
                    rounds.clear()
                rounds[obj] = {"gun": gun, "t": now, "fuse": min(fuse, 60000) / 1000.0, "owner": owner[0],
                               "timed": owner[1], "at": at, "way": way, "seen": None, "died": None, "due": None}
                _set_due(rounds[obj])
        elif op == 0x99:
            if len(m) >= 10 and m[1] == 1 and struct.unpack_from("<I", m, 6)[0] == 1:
                r = rounds.get(struct.unpack_from("<I", m, 2)[0])
                if r is not None and r["gun"] in KNIVES:
                    r["due"] = min(r["due"], now + STATE_WAIT_S)
        elif len(m) >= 9 or (op != 0xB4 and len(m) >= 5):
            with _LOCK:
                rounds.pop(struct.unpack_from("<I", m, 5 if op == 0xB4 else 1)[0], None)


def _set_due(r: dict) -> None:
    fuse = r["t"] + r["fuse"]
    if r["timed"]:
        r["due"] = r["t"] + LAUNCHED_WAIT_S          # a bot's launcher round: the server's own timer ends it
    elif r["gun"] in LAUNCHED:
        r["due"] = min(fuse + FUSE_WAIT_S, r["t"] + LAUNCHED_WAIT_S)
    else:
        r["due"] = fuse + (FIRE_WAIT_S if r["gun"] == 236 else FUSE_WAIT_S)


def note_pos(rounds: dict, obj: int, pos) -> None:
    """Where the shooter's game has it now (its 84 object entries)."""
    r = rounds.get(obj)
    if r is not None:
        r["seen"] = tuple(float(v) for v in pos)


def flight(r: dict, clear) -> tuple:
    """(seconds, spot, hit) of a launcher round along its way: where the map first stops it. clear(a, b): nothing
    solid between; None without the map's grid."""
    speed, down = LAUNCHED[r["gun"]]
    n = math.sqrt(sum(v * v for v in r["way"])) or 1.0
    vx, vy, vz = (v / n * speed for v in r["way"])
    p, t = r["at"], 0.0
    while clear is not None and t < FLIGHT_MAX_S:
        q = (p[0] + vx * STEP_S, p[1] + vy * STEP_S - 0.5 * down * STEP_S * STEP_S, p[2] + vz * STEP_S)
        vy -= down * STEP_S
        if not clear(p, q):
            lo, hi = 0.0, 1.0
            for _ in range(5):
                mid = (lo + hi) / 2
                if clear(p, tuple(a + (b - a) * mid for a, b in zip(p, q))):
                    lo = mid
                else:
                    hi = mid
            return t + STEP_S * lo, tuple(a + (b - a) * lo for a, b in zip(p, q)), True
        p, t = q, t + STEP_S
    return t, p, False


def died(rounds: dict, entity: int, now: float, clear=None, same=None) -> int:
    """This one's launcher rounds in the air end where they would have hit. Returns how many are out."""
    n = 0
    for r in list(rounds.values()):
        if r["died"] is not None or not (r["owner"] == entity or (same is not None and same(r["owner"], entity))):
            continue
        n += 1
        r["died"] = now
        if r["gun"] in LAUNCHED and not r["timed"]:
            s, spot, hit = flight(r, clear)
            r["end"] = (spot, hit)
            r["due"] = min(r["due"], max(now, r["t"] + (s if hit else 0.0)) + DEAD_WAIT_S)
    return n


def due(rounds: dict, now: float, clear=None) -> list:
    """[(object, record, spot, hurts)] of the rounds whose time is over, taken out."""
    if not rounds:
        return []
    with _LOCK:
        over = [(o, rounds.pop(o)) for o in [o for o, r in rounds.items() if now >= r["due"]]]
    out = []
    for obj, r in over:
        if r.get("end") is not None:
            spot, sure = r["end"]
        elif r["gun"] in LAUNCHED:
            _s, spot, sure = flight(r, clear)
        else:
            spot, sure = r["seen"] or r["at"], r["seen"] is not None
        out.append((obj, r, spot, bool(sure and r["gun"] not in QUIET)))
    return out


def end_msgs(obj: int, spot, ms: int, r: dict | None = None) -> list:
    """99 01 <round> 1 and 8f <round> <spot>, as the official server ended every one; a snowball with b4, as
    login_flow._snowball_gone takes one away."""
    gone = b"\x99\x01" + struct.pack("<IIII", obj, 1, 0, ms & 0xFFFFFFFF)
    if r is not None and r["gun"] == SNOWBALL:
        return [gone, b"\xb4" + struct.pack("<II", r["owner"], obj)]
    return [gone,
            b"\x8f" + struct.pack("<I3f3ffB", obj, *(float(v) for v in spot), 0.0, 0.0, 0.0, 10.0, 0)]
