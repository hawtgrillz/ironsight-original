# SPDX-License-Identifier: AGPL-3.0-only
"""Boost clocks paused for matches that give no XP or GP (Nov 10,
decided by the owner; a player).

A boost runs on real time, as on the official servers (progress.
activate_boost: st["boosts"][kind] = the unix time it ends). A custom room's
match and every test server match (a sandbox server: no progress of
its own) give no XP, GP or battle pass points for a boost to add to, so the
time they took is given back afterwards to each boost that ran during them.

The accounts live on the main server, so pause is a shared call
(shared.py): a regional or the test server sends it there over the
signed region API; on the main server it runs here.
"""
from __future__ import annotations

import time

from . import progress
from .shared import shared

MIN_SECONDS = 30          # shorter stays are not worth a write


@shared("boosts")
def pause(account_id: int, seconds: int) -> dict:
    """Give the account's boosts back the part of them that ran during a
    match of `seconds` that has just ended without XP or GP.
    {kind: seconds given back}."""
    try:
        aid, secs = int(account_id), int(seconds)
    except (TypeError, ValueError):
        return {}
    secs = min(max(0, secs), progress.MAX_MATCH_SECONDS)
    if aid <= 0 or secs < MIN_SECONDS:
        return {}
    now = int(time.time())
    if not any(u and float(u) > now - secs for u in (progress.peek(aid).get("boosts") or {}).values()):
        return {}                     # nothing ran during it: no write
    return progress.update(aid, lambda st: progress.give_back_boosts(st, secs, now))
