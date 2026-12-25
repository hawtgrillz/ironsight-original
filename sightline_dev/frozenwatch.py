# SPDX-License-Identifier: AGPL-3.0-only
"""Notes a player who stands still for everyone else while they shoot and run on their own screen, and which side lost
their movement (Dec 22; a report).

Logging only: nothing a game gets changes. login_flow's udp_handler (and its TCP handler, for shots) tells it what came
in and what went on to the others; the last WINDOW_S seconds are kept per player. One "player_frozen" line per spell,
one "player_moves_again" when it is over. why / side:
  no_movement_packets, line    their shots come, no movement packet (84) does
  few_movement_packets, line   four or fewer movement packets in the window
  no_position, game            movement packets without a position in them
  other_entity, server         their game moves a character that isn't the one the server has for them
  dropped_as_old, server       our packet count took their movement for old and left it out
  same_spot, game              positions come, all the same, with their game's own "running" flags and speed in them
  others_see_behind, server    positions come and change; what went on to the others stays BEHIND_CM or more behind

Running: in the official recordings a state with a direction or sprint bit and a speed of 0.2 or more went with a
standing character in 0.2 % of 191,000 states (against a wall the game itself puts the speed at 0).
"""
from __future__ import annotations

import collections
import math

WINDOW_S = 2.2           # what is looked at
STILL_S = 2.0            # and this long at least has to be known before anything is said
STILL_CM = 30.0
BEHIND_CM = 300.0
CHECK_EVERY_S = 0.5
QUIET_S = 10.0           # between two lines about the same player
MOVE_BITS = 0xBC00       # forward / back / left / right (0x0400-0x2000) and sprint (0x8000)
MOVE_SPEED = 0.2
SHOT_OPS = frozenset((0x90, 0x91, 0x9D, 0xF5, 0xBB, 0xF8, 0xFA, 0xFB, 0xA0))    # shots, hits, weapon in hand, throws
MAX_PLAYERS = 400

_W: dict = {}            # launch id -> the player's last seconds (gone after a reload: it starts again)


def wants_to_move(flags: int, speed: float) -> bool:
    return bool(flags & MOVE_BITS) and speed == speed and speed >= MOVE_SPEED


def _of(launch, now: float) -> dict:
    w = _W.get(launch)
    if w is None:
        if len(_W) >= MAX_PLAYERS:
            _W.clear()
        w = _W[launch] = {"since": now, "ev": collections.deque(maxlen=600), "out": None, "behind": None,
                          "check": now, "said": None, "quiet": 0.0}
    return w


def reset(launch) -> None:
    """Dead, joining, in a drone, between matches: nothing to compare."""
    _W.pop(launch, None)


def note(launch, kind: str, now: float, pos=None, moving: bool = False) -> None:
    """kind: "move" a movement packet, "pos" a position in one, "nopos" none in it, "other" somebody else's, "old" left
    out as old, "act" a shot, a hit or a weapon switch."""
    w = _of(launch, now)
    w["ev"].append((now, kind, pos, moving))


def passed_on(launch, pos, now: float) -> None:
    """The position that went on to the others."""
    w = _of(launch, now)
    w["out"] = pos
    w["ev"].append((now, "out", None, False))


def check(launch, now: float):
    """None, or ("player_frozen" | "player_moves_again", fields) to log."""
    w = _W.get(launch)
    if w is None or now - w["check"] < CHECK_EVERY_S:
        return None
    w["check"] = now
    ev = w["ev"]
    while ev and now - ev[0][0] > WINDOW_S:
        ev.popleft()
    if now - w["since"] < STILL_S:
        return None
    n = collections.Counter(k for _t, k, _p, _m in ev)
    at = [p for _t, k, p, _m in ev if k == "pos"]
    wants = sum(1 for _t, k, _p, m in ev if k == "pos" and m)
    still = bool(at) and all(math.dist(p, at[0]) <= STILL_CM for p in at)
    behind = round(math.dist(at[-1], w["out"])) if at and w["out"] is not None else None
    if behind is None or behind < BEHIND_CM:
        w["behind"] = None
    elif w["behind"] is None:
        w["behind"] = now
    why = side = None
    if w["behind"] is not None and now - w["behind"] >= STILL_S:
        why, side = "others_see_behind", "server"
    elif not at and n["act"] >= 2:
        if n["old"] and n["old"] * 2 >= n["move"]:
            why, side = "dropped_as_old", "server"
        elif n["other"] and n["other"] * 2 >= n["move"]:
            why, side = "other_entity", "server"
        elif n["move"] > 4:
            why, side = "no_position", "game"
        elif n["move"]:
            why, side = "few_movement_packets", "line"
        else:
            why, side = "no_movement_packets", "line"
    elif at and n["act"] >= 2 and n["old"] > len(at) * 4:
        why, side = "dropped_as_old", "server"
    elif at and n["act"] >= 2 and n["move"] <= 4:
        why, side = "few_movement_packets", "line"
    elif still and n["act"] and len(at) >= 5 and wants * 10 >= len(at) * 6:
        why, side = "same_spot", "game"
    if why is None:
        said = w["said"]
        moved = at and not still and n["move"] > 4
        if said is None or not moved:
            return None
        w["said"] = None
        w["quiet"] = now + QUIET_S
        return "player_moves_again", {"why": said[1], "seconds": round(now - said[0], 1)}
    if w["said"] is not None or now < w["quiet"]:
        return None
    w["said"] = (now, why)
    return "player_frozen", {"why": why, "side": side, "window": WINDOW_S, "moves": n["move"], "positions": len(at),
                             "running": wants, "no_position": n["nopos"], "other": n["other"],
                             "old": n["old"], "passed_on": n["out"], "shots": n["act"], "behind_cm": behind,
                             "at": [round(v) for v in at[-1]] if at else None}
