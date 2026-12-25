# SPDX-License-Identifier: AGPL-3.0-only
"""Gun Game's weekly ladder (Oct 30): 18 levels drawn
fresh every week, the same on every server and on every player's PC.

The week starts Monday 00:00 UTC. The draw orders the pool
(gungame_pool.json: the guns of the game's six official ladders, one entry
per gun, plus five melee weapons) by the SHA-256 of the week's date and
each entry, then takes 13 primaries, 4 sidearms and one melee weapon, in
that order (the official ladders end on sidearms too). Nothing random that
could differ between machines or Python versions.

The game's Gun Game screen draws the ladder from its own lists
(script\\mode\\gamemode_gg.lua, gungame_mode_weapons_0-5); the server only
says which (ExtGamePacket f9 06). So the server plays the week's ladder and
says list 0 (gungame.start(weekly=True), match setting "gungame_weekly"),
and the launcher writes the same 18 guns into list 0 at each start. Since
Nov 21 the launcher writes six draws (lists 0-5, LISTS) and a server with
"gungame_draw_each_match" plays one of the six, at random, each match:

    python gungame_week.py --show [YYYY-MM-DD] [gungame_pool.json]

Standard library only.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import re
import sys

PRIMARIES, SIDEARMS, MELEE = 13, 4, 1
LEVELS = PRIMARIES + SIDEARMS + MELEE          # 18
# Six ladders a week (the owner's pick, Nov 21): the game
# reads exactly lists 0-5 (FUN_140343a90 builds "gungame_mode_weapons_" + 0..5, and its loop stops after 5), so the
# launcher writes six draws, one per list, and a server playing "gungame_draw_each_match" picks one of the six at
# random for each match (gungame.start). List 0 is the week's draw as before, so a launcher that writes only list 0
# still matches a server that only plays list 0.
LISTS = 6
ENTRY = "script\\mode\\gamemode_gg.lua"
POOL_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "gungame_pool.json")


def week_of(when: _dt.datetime | _dt.date | None = None) -> str:
    """The Monday (UTC) that starts the week of `when` (default now), as
    YYYY-MM-DD."""
    if when is None:
        when = _dt.datetime.now(_dt.timezone.utc)
    if isinstance(when, _dt.datetime):
        if when.tzinfo is not None:
            when = when.astimezone(_dt.timezone.utc)
        when = when.date()
    return (when - _dt.timedelta(days=when.weekday())).isoformat()


def load_pool(path: str = POOL_PATH) -> dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _order(entries: list, week: str) -> list:
    return sorted(entries, key=lambda e: hashlib.sha256(
        f"{week}|{int(e['item'])}|{int(e['base'])}".encode("ascii")).digest())


def _drawn_in(entry: dict, week: str) -> bool:
    """An entry with "until" (a week's Monday, YYYY-MM-DD) is in the draw up to
    and including that week. The EMP MSGL (the owner's pick, Nov 9: a player)
    leaves it after the week of Nov 9, so that week's ladder stays as drawn."""
    until = entry.get("until")
    return not until or week <= str(until)


# One of the lists can be drawn from another pool (Dec 23, a tester): gungame_pool.json's
# "cyborg" (the guns of Cyborg's loot; the melee weapons are the week's) for the list "cyborg_list" names. The launcher writes
# that list like any other, the server plays it with "gungame_cyborg_pool" and passes over it without. No "cyborg_list" in the
# file: six weekly draws, as before.
def cyborg_list(pool: dict):
    k = pool.get("cyborg_list")
    return k if isinstance(k, int) and not isinstance(k, bool) and 0 < k < LISTS and pool.get("cyborg") else None


def draw(pool: dict, week: str, n: int = 0) -> list[dict]:
    """The week's 18 levels of list n (0-5): entries {item, base, slot, mag, reserve, att, name}. List 0 orders by
    the week alone (the weekly ladder since Oct 30), list n > 0 by "<week>#<n>"."""
    key = week if not n else f"{week}#{int(n)}"
    if n and n == cyborg_list(pool):
        pool = {**pool["cyborg"], "melee": pool["melee"]}

    def pick(kind: str, count: int) -> list:
        return _order([e for e in pool[kind] if _drawn_in(e, week)], key)[:count]
    out = pick("primary", PRIMARIES) + pick("sidearm", SIDEARMS) + pick("melee", MELEE)
    if len(out) != LEVELS:
        raise ValueError("the pool is too small for a ladder")
    return out


def ladders(pool: dict, week: str, lists: int = LISTS) -> list[list[dict]]:
    """The week's draws for lists 0 .. lists-1."""
    return [draw(pool, week, n) for n in range(int(lists))]


def lua_lists(ladder: list[dict]) -> tuple[str, str]:
    """The two Lua tables of list 0: weapon items and attachment items (0: none)."""
    weapons = ",".join(str(int(e["item"])) for e in ladder)
    attaches = ",".join(str(int(e["att"][1])) if e.get("att") else "0" for e in ladder)
    return "{" + weapons + "}", "{" + attaches + "}"


def rewrite(lua: bytes, ladder: list) -> bytes:
    """gamemode_gg.lua with list 0 replaced by this ladder, or with lists 0, 1, ... replaced by a list of ladders."""
    many = bool(ladder) and isinstance(ladder[0], list)
    out = lua
    for k, one in enumerate(ladder if many else [ladder]):
        weapons, attaches = lua_lists(one)
        for key, value in ((f"gungame_mode_weapons_{k}", weapons), (f"gungame_mode_attaches_{k}", attaches)):
            pattern = re.compile(rb"(" + key.encode() + rb"\s*=\s*)\{[0-9,\s]*\}")
            if len(pattern.findall(out)) != 1:
                raise ValueError(f"{key} isn't in the script once")
            out = pattern.sub(lambda m, v=value: m.group(1) + v.encode("ascii"), out, count=1)
    return out


OUR_WEEKS_BACK = 104


def _our_ladders(lua: bytes, pool: dict) -> bool:
    """Does list 0 of this gamemode_gg.lua hold the ladder of one of the last OUR_WEEKS_BACK weeks (written here)?"""
    m = re.search(rb"gungame_mode_weapons_0\s*=\s*\{([0-9,\s]*)\}", lua)
    if m is None:
        return False
    try:
        got = [int(v) for v in m.group(1).split(b",") if v.strip()]
    except ValueError:
        return False
    monday = _dt.date.fromisoformat(week_of())
    for back in range(OUR_WEEKS_BACK):
        wk = (monday - _dt.timedelta(days=7 * back)).isoformat()
        try:
            if [int(e["item"]) for e in draw(pool, wk, 0)] == got:
                return True
        except ValueError:
            continue
    return False


def main(argv: list[str]) -> int:
    if argv and argv[0] == "--show":
        week = week_of(_dt.date.fromisoformat(argv[1])) if len(argv) > 1 else week_of()
        pool = load_pool(argv[2]) if len(argv) > 2 else load_pool()
        for k, ladder in enumerate(ladders(pool, week)):
            for n, e in enumerate(ladder, 1):
                print(f"{week} list {k} level {n:2d}: {e['name']} (item {e['item']})")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
