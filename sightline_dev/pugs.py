# SPDX-License-Identifier: AGPL-3.0-only
"""Organised 5 against 5 matches (pick-up games): not part of this server, so there never is one."""
from __future__ import annotations

TEAM_NAMES = ("Team 1", "Team 2")
MODE_WORDS = {1: "Team Deathmatch", 5: "Search and Destroy"}


def set_name_hook(fn) -> None:
    pass


def set_level_hook(fn) -> None:
    pass


def set_server_hook(fn) -> None:
    pass


def ready_for(region: str) -> list:
    return []


def ready_limit(pug: dict) -> int:
    return 0


def note(pid: int, what: str, now: float | None = None) -> bool:
    return False


def report(pid: int, doc: dict) -> bool:
    return False


def result(aid, won: bool, now: float | None = None, stats: dict | None = None, pug: int | None = None) -> bool:
    return False


def track(pid: int, map_name: str, roster: dict, frames: list, now: float | None = None) -> bool:
    return False
