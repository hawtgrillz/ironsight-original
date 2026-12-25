# SPDX-License-Identifier: AGPL-3.0-only
"""Links between game accounts and an outside chat service: not part of this server, so nobody is linked.

The rest of the server asks here before a match, a gift or a ban; these are the answers of a server without links."""
from __future__ import annotations

import threading

LINK_CHANNEL = ""
LINK_TTL = 600
ROLES_STALE_SECONDS = 1800

_lock = threading.RLock()


def _doc() -> dict:
    return {"links": {}, "codes": {}}


def _roles_doc() -> dict:
    return {}


def shown(code: str) -> str:
    return code


def issue_code(aid: int, now: float | None = None, reuse: bool = False) -> str:
    return ""


def discord_of(aid: int):
    return None


def link_info(aid: int):
    return None


def accounts_of(discord_id: str) -> list[int]:
    return []


def has_role(aid: int, role: str, now: float | None = None) -> bool:
    return False


def creator_mode(aid: int, now: float | None = None) -> bool:
    return False


def creator_map(aid: int, now: float | None = None):
    return None


def creator_map_bots(code: str):
    return None


def unlink(aid: int) -> bool:
    return False


def link_signed_in(aid: int, discord_id: str, name: str | None = None, now: float | None = None) -> bool:
    return False


def on_linked(fn) -> None:
    pass
