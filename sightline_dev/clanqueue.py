# SPDX-License-Identifier: AGPL-3.0-only
"""The Clan Match queue (mode 35; Dec 17). Off unless match_settings
"clan_match_queue" (login_flow.clan_queue_on).

The game's own data (gamemode_info.xml, mode 35 "Clan Match"): playermin / playermax 10, partymin / partymax 5,
party_option_max 5, unlock level 30, matching_startcount 0, random_mode 59 (Search and Destroy Classic's rules),
return_room 1 (back to the room after the match), random_map 1001, 1005, 1006, 1014, 1017, 1011, 1020, 1025, 1028.
gamemode_clan's own script isn't in the game's files. So: a party of exactly 5 from one clan, every member level 30
or more, queues; two such parties of different clans make one match of 10 real players (the data allows no fewer,
so no bots and no start countdown); it is played as a private custom room of mode 59 on one of the nine maps, and
login_flow's clan battle path (_clan_battle_setup at Start, clans.add_result, clan_match_awards) does the rest.

One clan party alone waits (WAIT_S, match_settings "clan_match_queue_wait_s"), then its search ends and it is told.
This module is the queue alone (no network, no messages): login_flow does the rest.
"""
from __future__ import annotations

import random as _random
import threading
import time

from . import matchstate

MODE = 35                 # Clan Match
PLAY_MODE = 59            # gamemode_info.xml random_mode: Search and Destroy Classic
PARTY = 5                 # partymin = partymax = 5
LEVEL = 30                # unlock_type 1, unlock_value 30
WAIT_S = 300.0
MAPS = (1001, 1005, 1006, 1014, 1017, 1011, 1020, 1025, 1028)

_KEPT = matchstate.__dict__.setdefault("CLAN_QUEUE", {"lock": threading.RLock(), "queue": []})
_lock = _KEPT["lock"]
_QUEUE: list = _KEPT["queue"]       # [{"leader", "members", "clan", "name", "at"}], oldest first


def check(leader: int, members: list, clan_of, level_of, min_level: int = LEVEL, size: int = PARTY) -> tuple:
    """(clan dict, "") when this party may queue, else (None, why): "leader", "size", "no_clan", "clans", "level"."""
    members = [int(a) for a in members or ()]
    if int(leader) not in members:
        return None, "leader"
    if len(members) != int(size):
        return None, "size"
    clan_ids, first = set(), None
    for a in members:
        c = clan_of(a)
        if not c:
            return None, "no_clan"
        clan_ids.add(c.get("id"))
        first = first or c
    if len(clan_ids) != 1:
        return None, "clans"
    if any(int(level_of(a) or 0) < min_level for a in members):
        return None, "level"
    return first, ""


def enqueue(entry: dict, now: float | None = None):
    """Queue a party; returns (first, second) when another clan's party was waiting (both leave the queue), else
    None. A party already queued (by its leader) is queued again with the new entry."""
    now = time.monotonic() if now is None else now
    entry = dict(entry, at=float(entry.get("at", now)))
    with _lock:
        _drop(lambda e: e["leader"] == entry["leader"] or set(e["members"]) & set(entry["members"]))
        other = next((e for e in _QUEUE if e["clan"] != entry["clan"]), None)
        if other is not None:
            _QUEUE.remove(other)
            return other, entry
        _QUEUE.append(entry)
        return None


def _drop(pred) -> list:
    gone = [e for e in _QUEUE if pred(e)]
    for e in gone:
        _QUEUE.remove(e)
    return gone


def leave(aid: int) -> dict | None:
    """Take the party aid is in out of the queue; returns its entry or None."""
    with _lock:
        gone = _drop(lambda e: int(aid) in e["members"])
        return gone[0] if gone else None


def expire(leader: int, at: float) -> dict | None:
    """The party queued at `at` by leader, if it is still waiting: out of the queue and returned."""
    with _lock:
        gone = _drop(lambda e: e["leader"] == leader and e["at"] == at)
        return gone[0] if gone else None


def queued(aid: int) -> dict | None:
    with _lock:
        return next((dict(e) for e in _QUEUE if int(aid) in e["members"]), None)


def waiting() -> list:
    with _lock:
        return [dict(e) for e in _QUEUE]


def pick_map(fits=lambda m: True, rng=None) -> int | None:
    """One of the Clan Match's nine maps that the server can play Search and Destroy Classic on."""
    ok = [m for m in MAPS if fits(m)]
    return (rng or _random).choice(ok) if ok else None


def reset() -> None:
    with _lock:
        _QUEUE.clear()
