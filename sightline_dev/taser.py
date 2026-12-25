# SPDX-License-Identifier: AGPL-3.0-only
"""The Taser Gun (gun 206), finished (Nov 10, the owner).

The game never released it: gun_info.xml has its numbers (damage_type
"shock", one shot a cartridge, 4 m max_range) and gun 206 the KARD's
animations; the model is ours (the launcher's revival package). Its shot
is an ordinary HitInfo 90 with weapon 206. Here a hit becomes a shock: the
dart stays in (the hit is kept) and the target takes TICKS hits of
TICK_DAMAGE, one every TICK_EVERY seconds, the first at once - with the
default numbers 100 HP in 1.6 s, so a shocked player goes down unless the
shooter dies first. Each tick is the same hit again through the usual path
(login_flow.pvp_hit / bots.on_hit): Attack bf (hit kind 17, the game's
"shock"), ChangeHP, and the kill with the taser in the kill feed. A bot that
is shocked stands and doesn't shoot (bots.on_hit: stunned_until).

Match settings: "taser_shock" (default on), "taser_ticks", "taser_tick_every"."""
from __future__ import annotations

import struct
import threading
import time

TASER_GUN = 206
TICKS = 5
TICK_EVERY = 0.4                # s
TICK_DAMAGE = 20.0              # bots.gun_damage for a "shock" weapon

_SHOCKS: dict = {}              # target entity -> {"session", "hit", "attacker", "next", "left"}
_LOCK = threading.Lock()


def is_taser(hit: bytes) -> bool:
    return len(hit) >= 11 and struct.unpack_from("<H", hit, 9)[0] == TASER_GUN


def start(session, hit: bytes, ticks: int = TICKS, every: float = TICK_EVERY, now: float | None = None) -> bool:
    """A taser hit: the target is shocked for the ticks after this one (the
    hit itself is the first; the caller applies it as usual). A target
    already being shocked keeps its shock (a second dart adds nothing).
    Returns True when a shock started."""
    if not is_taser(hit):
        return False
    target, attacker = struct.unpack_from("<II", hit, 1)
    if target == attacker:
        return False
    t = time.monotonic() if now is None else now
    with _LOCK:
        if target in _SHOCKS:
            return False
        _SHOCKS[target] = {"session": session, "hit": bytes(hit), "attacker": attacker,
                           "next": t + every, "left": max(0, int(ticks) - 1), "every": float(every)}
    return True


def due(now: float | None = None) -> list:
    """The shocks' ticks to apply now: [(session, hit)], each taken off its count."""
    t = time.monotonic() if now is None else now
    out = []
    with _LOCK:
        for target, s in list(_SHOCKS.items()):
            if s["left"] <= 0:
                _SHOCKS.pop(target, None)
                continue
            if t >= s["next"] - 1e-6:
                s["left"] -= 1
                s["next"] += s["every"]
                out.append((s["session"], s["hit"]))
                if s["left"] <= 0:
                    _SHOCKS.pop(target, None)
    return out


def stop(entity: int) -> None:
    """The target died, left or respawned, or the shooter did: the shock ends."""
    with _LOCK:
        _SHOCKS.pop(entity, None)
        for target, s in list(_SHOCKS.items()):
            if s["attacker"] == entity:
                _SHOCKS.pop(target, None)


def shocked(entity: int) -> bool:
    with _LOCK:
        return entity in _SHOCKS


def clear() -> None:
    with _LOCK:
        _SHOCKS.clear()
