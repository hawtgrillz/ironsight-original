# SPDX-License-Identifier: AGPL-3.0-only
"""Clans and ratings shared by every region (Oct 25, the owner: a clan made on the
server didn't exist on the other one, and each server kept its own ratings).

The main server keeps them (clans.py's data/clans.json, ratings.py's
data/ratings.json). On a regional server the functions marked @shared in
those modules are calls to the main server over the signed region API
(regionlink.SharedRemote -> RegionAPI "POST /shared" -> serve()). What stays
on each server: who is online there, and the messages to its own players.

Calls cross as JSON, so the main server turns team and account keys back
into numbers, and a regional match's rating key gets the region in front
(two servers count their matches from the same numbers).
"""
from __future__ import annotations

import functools
import json
import threading
import time

from . import matchstate

# [callable(module, fn, args, kwargs) -> result] on a regional server, else [None]
_REMOTE: list = matchstate.__dict__.setdefault("SHARED_REMOTE", [None])

ALLOWED = {
    "clans": {"clan_of", "get", "by_name", "create", "invite", "accept", "join", "decline", "leave",
              "expel", "set_grade", "update", "note_member", "add_result", "search",
              "tags_of",          # a friends list's clan names in one call (Nov 19)
              "fix_leader"},      # a clan handed back, once (match setting clan_leader_fixes, Nov 20)
    "ratings": {"get", "rate_match", "rate_ffa", "rate_leaver", "board", "place_of"},     # rate_leaver: Dec 23
    "progress": {"player_board"},     # the Ranking screen's Ranking tab, from the main server's store (Dec 17)
    "links": {"issue_code", "discord_of", "link_info", "unlink", "has_role", "creator_mode", "creator_map", "creator_map_bots"},   # account_links.py: game account <-> Discord (and its roles)
    "friends": {"note", "view", "friends_of", "person", "request", "answer", "remove",   # friends.py (Oct 29)
                "post", "collect",        # messages for a friend on another server (Nov 5)
                "online_named",           # a whisper to a player on another server (Nov 11)
                "named",                  # View Info on a player of another server (Nov 22)
                "block", "unblock", "blocks"},   # BlockUser 74
    "boosts": {"pause"},          # boostclock.py: boost time back for a match without XP / GP (Nov 10)
    "reports": {"file"},          # ingame_reports.py: !report, filed on the main server (Nov 18)
    "pugs": {"ready_for", "note",   # pugs.py: Discord PUGs, kept on the main server (Nov 26)
             "track"},              # a PUG match's track for the launcher's Watch view (Dec 4)
}


# the calls that change nothing: a regional server keeps their answers for a
# few seconds (a room list asks for every member's clan) and, while the main
# server can't be reached, keeps using the last one
READS = {"clans": {"clan_of", "get", "by_name", "search", "tags_of"},
         "ratings": {"get", "board", "place_of"},
         "progress": {"player_board"},
         "links": {"discord_of", "link_info", "has_role", "creator_mode", "creator_map", "creator_map_bots"},
         "friends": {"friends_of", "person", "online_named", "named"}}
# calls that change nothing the reads keep (the friend messages kept for
# another server): the reads' answers stay
KEEPS_CACHE = {"friends": {"post", "collect"}, "pugs": {"track"}}
CACHE_SECONDS = 5.0
CACHE_MAX = 2000
_CACHE: dict = matchstate.__dict__.setdefault("SHARED_CACHE", {})   # (module, fn, args) -> (time, result)
_CACHE_LOCK = threading.Lock()


if "SHARED_UNREACHABLE" not in matchstate.__dict__:
    class Unreachable(RuntimeError):
        """The main server didn't answer a shared call."""
    matchstate.__dict__["SHARED_UNREACHABLE"] = Unreachable
# one class through hot reloads (regionlink raises it, login_flow catches it)
Unreachable = matchstate.__dict__["SHARED_UNREACHABLE"]


def set_remote(fn) -> None:
    _REMOTE[0] = fn
    clear_cache()


def clear_cache(module: str | None = None) -> None:
    with _CACHE_LOCK:
        for k in [k for k in _CACHE if module is None or k[0] == module]:
            del _CACHE[k]


def remote():
    return _REMOTE[0]


def _jsonable(x):
    if isinstance(x, tuple):
        return [_jsonable(v) for v in x]
    if isinstance(x, list):
        return [_jsonable(v) for v in x]
    if isinstance(x, dict):
        return {str(k): _jsonable(v) for k, v in x.items()}
    return x


def _int_keys(d):
    return {int(k): v for k, v in (d or {}).items()}


def _tupled(x):
    return tuple(_tupled(v) for v in x) if isinstance(x, list) else x


def _back(module: str, fn: str, result):
    """A JSON result back into what the callers expect."""
    if module == "clans" and fn == "set_grade" and isinstance(result, list) and len(result) == 2 \
            and isinstance(result[1], dict):
        return result[0], _int_keys(result[1])
    if module == "ratings" and fn in ("rate_match", "rate_ffa") and isinstance(result, dict):
        return {int(k): tuple(v) for k, v in result.items()}
    if module in ("ratings", "progress") and fn in ("board", "player_board") and isinstance(result, list):
        return [tuple(r) for r in result]
    if isinstance(result, list) and module == "clans" and fn != "search":
        return tuple(result)
    if isinstance(result, list) and module == "ratings" and fn == "place_of":
        return tuple(result)
    return result


def shared(module: str):
    """Decorator: on a regional server the call goes to the main server."""
    def wrap(fn):
        name = fn.__name__

        @functools.wraps(fn)
        def call(*args, **kwargs):
            r = _REMOTE[0]
            if r is None:
                return fn(*args, **kwargs)
            a, k = _jsonable(list(args)), _jsonable(kwargs)
            if name not in READS.get(module, ()):
                try:
                    return _back(module, name, r(module, name, a, k))
                finally:
                    if name not in KEEPS_CACHE.get(module, ()):
                        clear_cache(module)    # what the reads kept may have changed
            key = (module, name, json.dumps([a, k], sort_keys=True))
            now = time.monotonic()
            with _CACHE_LOCK:
                hit = _CACHE.get(key)
            if hit is None or now - hit[0] >= CACHE_SECONDS:
                try:
                    res = r(module, name, a, k)
                except Unreachable:
                    if hit is None:
                        raise
                    res = hit[1]               # the last answer, while the main server is away
                else:
                    with _CACHE_LOCK:
                        if len(_CACHE) >= CACHE_MAX:
                            for old in sorted(_CACHE, key=lambda x: _CACHE[x][0])[:CACHE_MAX // 2]:
                                _CACHE.pop(old, None)
                        _CACHE[key] = (now, res)
            else:
                res = hit[1]
            return _back(module, name, json.loads(json.dumps(res)))   # a copy: callers may change it
        call.local = fn
        return call
    return wrap


def serve(region: str, module: str, fn: str, args: list, kwargs: dict):
    """On the main server: run one shared call from a region; the result as JSON."""
    from . import account_links, boostclock, clans, friends, ingame_reports, progress, pugs, ratings
    mod = {"clans": clans, "ratings": ratings, "links": account_links, "friends": friends,
           "boosts": boostclock, "reports": ingame_reports, "pugs": pugs, "progress": progress}.get(module)
    if mod is None or fn not in ALLOWED.get(module, ()) or not isinstance(args, list) \
            or not isinstance(kwargs, dict):
        raise ValueError("not a shared call")
    target = getattr(mod, fn)
    target = getattr(target, "local", target)
    args = list(args)
    if module == "reports":
        # (account, handle, text, context): filed here, under the calling region
        a = (args + [None] * 4)[:4]
        return _jsonable(target(a[0] if a[0] is not None else kwargs.get("account"),
                                a[1] if a[1] is not None else kwargs.get("handle", ""),
                                a[2] if a[2] is not None else kwargs.get("text", ""),
                                a[3] if a[3] is not None else kwargs.get("context"), region=str(region)))
    if module == "ratings" and fn == "rate_match":
        # (key, teams, winner, names): the key gets the region in front
        key = args[0] if args else kwargs.pop("key", None)
        key = (str(region),) + (_tupled(key) if isinstance(key, list) else (key,))
        teams = _int_keys(args[1] if len(args) > 1 else kwargs.pop("teams", {}))
        teams = {t: [int(a) for a in members] for t, members in teams.items()}
        winner = args[2] if len(args) > 2 else kwargs.pop("winner", None)
        names = _int_keys(args[3] if len(args) > 3 else kwargs.pop("names", None))
        # (Dec 18) the table too: a regional server's rated Duel went to the Ranked table
        table = args[4] if len(args) > 4 else kwargs.pop("table", "players")
        return _jsonable(target(key, teams, None if winner is None else int(winner), names, table=str(table)))
    if module == "ratings" and fn == "rate_ffa":
        # (key, groups, names, table), as rate_match: the key gets the region in front
        key = args[0] if args else kwargs.pop("key", None)
        key = (str(region),) + (_tupled(key) if isinstance(key, list) else (key,))
        groups = args[1] if len(args) > 1 else kwargs.pop("groups", [])
        groups = [[int(a) for a in g] for g in (groups or [])]
        names = _int_keys(args[2] if len(args) > 2 else kwargs.pop("names", None))
        table = args[3] if len(args) > 3 else kwargs.pop("table", "players")
        return _jsonable(target(key, groups, names, table=str(table)))
    if module == "ratings" and fn == "rate_leaver":
        # (key, account, others, name): the key gets the region in front, as rate_match's
        a = (args + [None] * 4)[:4]
        key = (str(region),) + (_tupled(a[0]) if isinstance(a[0], list) else (a[0],))
        return _jsonable(target(key, int(a[1]), [int(x) for x in (a[2] or [])], None if a[3] is None else str(a[3])))
    return _jsonable(target(*args, **kwargs))
