# SPDX-License-Identifier: AGPL-3.0-only
"""Ranked ratings (Oct 25 vote: "a ranked mode", last). Off until
match_settings.json "ranked": true. Kept in data/ratings.json.

The official server's Elo settings are in the game's script
(elo_system_config.lua): placement rating 1200, K 32, and a K correction of
0.05 per consecutive win or loss (0.025 during placement matches). This
module uses those. Who is rated: real players in a team match (Team
Deathmatch and its variants, Secure Point, Capture the Flag) with at least
one real player on each side; bots do not count. Each player's rating moves
against the other side's average.

Tiers, the game's own (Dec 17, game_config.lua "ranking"): six grades 500 apart, Bronze 0, Silver 500, Gold 1000,
Platinum 1500, Diamond 2000, Master 2500 (rank_match_grade_max_cnt 6), each split in five tiers 100 apart (5 the
lowest, 1 the highest; rank_match_tier_max_cnt 5, rank_match_tier_gap_point 100); the first five rated matches are
placement (rank_match_placement_game_count 5). The start, 1200, is Gold 3. Until Dec 17 the bands were our own
(Bronze < 1100 ... Master 1700).
"""
from __future__ import annotations

import json
import os
import threading
import time

from . import datadir
from . import matchstate
from .shared import shared

START = 1200
K = 32
STREAK_K = 0.05            # consencutive_k_value_c_match
PLACEMENT_STREAK_K = 0.025  # consencutive_k_value_p_Match
PLACEMENT_GAMES = 5         # game_config.lua rank_match_placement_game_count
STREAK_CAP = 5
TIERS = ((2500, "Master"), (2000, "Diamond"), (1500, "Platinum"), (1000, "Gold"),
         (500, "Silver"), (0, "Bronze"))
TIER_COUNT, TIER_GAP = 5, 100      # rank_match_tier_max_cnt, rank_match_tier_gap_point

PATH = datadir.path("ratings.json")

_KEPT = matchstate.__dict__.setdefault("RATING_STATE", {"lock": threading.RLock(), "doc": None,
                                                         "path": None, "rated": {}})
_lock = _KEPT["lock"]


def use_path(path: str | None) -> None:
    with _lock:
        _KEPT["doc"], _KEPT["path"] = None, path
        _KEPT["rated"].clear()


def _doc() -> dict:
    path = _KEPT["path"] or PATH
    with _lock:
        if _KEPT["doc"] is None:
            try:
                with open(path, encoding="utf-8") as fh:
                    doc = json.load(fh)
            except (OSError, ValueError):
                doc = {}
            doc.setdefault("v", 1)
            doc.setdefault("players", {})
            _KEPT["doc"] = doc
        return _KEPT["doc"]


def _save() -> None:
    path = _KEPT["path"] or PATH
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(_KEPT["doc"], fh, indent=1, sort_keys=True)
    os.replace(tmp, path)


def tier(rating: float) -> str:
    for floor, name in TIERS:
        if rating >= floor:
            return name
    return "Bronze"


def tier_name(rating: float) -> str:
    """The grade and its tier, as the game shows them: "Gold 4" (5 the lowest of a grade, 1 the highest); Master
    has none."""
    name = tier(rating)
    if name == "Master":
        return name
    floor = next(f for f, n in TIERS if n == name)
    step = min(TIER_COUNT - 1, max(0, int((float(rating) - floor) // TIER_GAP)))
    return f"{name} {TIER_COUNT - step}"


# Dec 17 (our sweep): the game ranked Duel on its own (rank_season.xml duelmatch seasons, the Ranking
# screen's Duel tab). table "duel" keeps those ratings apart from the Ranked Match's ("players").
TABLES = ("players", "duel")
# Dec 18: the leaderboard modes' own boards, "mode<the board's mode>" (login_flow.LEADERBOARD_BOARDS:
# Team Sniper 61, Rocketman 62, Crossbow 65, Shotgun 70, Sniper Solo 71, the pistol modes together under 66).


def table_name(table) -> str:
    t = str(table)
    return t if t in TABLES or (t.startswith("mode") and t[4:].isdigit()) else "players"


def _table(table: str) -> dict:
    return _doc().setdefault(table_name(table), {})


@shared("ratings")
def get(aid: int, table: str = "players") -> dict:
    with _lock:
        row = _table(table).get(str(aid))
        return dict(row) if row else {"rating": START, "games": 0, "wins": 0, "streak": 0, "peak": START}


def expected(mine: float, theirs: float) -> float:
    return 1.0 / (1.0 + 10 ** ((theirs - mine) / 400.0))


def k_for(row: dict, won: bool) -> float:
    """K with the streak correction: a run of the same result moves the
    rating faster (the official consecutive-result K correction)."""
    streak = int(row.get("streak", 0))
    same = streak if (streak > 0) == won and streak != 0 else 0
    run = min(abs(same) + 1, STREAK_CAP)
    per = PLACEMENT_STREAK_K if int(row.get("games", 0)) < PLACEMENT_GAMES else STREAK_K
    return K * (1.0 + per * (run - 1))


def placed_bits(row: dict) -> int:
    """The placement matches won, bit n for match n (the end screen's green checks). A row from before they were kept: its
    wins first."""
    games = min(int(row.get("games", 0) or 0), PLACEMENT_GAMES)
    if games <= 0:
        return 0
    bits = row.get("placed")
    if bits is None:
        return (1 << min(int(row.get("wins", 0) or 0), games)) - 1
    return int(bits) & ((1 << PLACEMENT_GAMES) - 1)


def _placed_after(row: dict, won: bool) -> int:
    games = int(row.get("games", 0) or 0)
    bits = placed_bits(row)
    return bits | (1 << games) if won and games < PLACEMENT_GAMES else bits


@shared("ratings")
def rate_leaver(key, aid: int, others: list, name: str | None = None, table: str = "players"):
    """A lost match for one who left a rated match before its end (once per match): against the other side's average, as
    rate_match. Returns (old, new), None when it doesn't count."""
    mark = ("left", str(key), int(aid))
    with _lock:
        if mark in _KEPT["rated"] or not others:
            return None
        _KEPT["rated"][mark] = time.monotonic()
        row = get.local(aid, table)
        old = float(row["rating"])
        new = old - k_for(row, False) * expected(old, sum(get.local(a, table)["rating"] for a in others) / len(others))
        row.update(placed=_placed_after(row, False), rating=round(new, 1), games=int(row.get("games", 0)) + 1,
                   streak=min(int(row.get("streak", 0)), 0) - 1, last=int(time.time()))
        if name:
            row["name"] = name
        _table(table)[str(aid)] = row
        _save()
        return old, round(new, 1)


@shared("ratings")
def rate_match(key, teams: dict, winner: int, names: dict | None = None, table: str = "players") -> dict:
    """Rate one finished match once. teams: {team: [account, ...]} (two
    teams), winner: the winning team (None = a draw, nothing changes).
    Returns {account: (old, new)}; {} when it was rated before or does not
    count."""
    names = names or {}
    with _lock:
        if key in _KEPT["rated"]:
            return {}
        _KEPT["rated"][key] = time.monotonic()
        if len(_KEPT["rated"]) > 200:
            for old in sorted(_KEPT["rated"], key=_KEPT["rated"].get)[:100]:
                _KEPT["rated"].pop(old, None)
        sides = [t for t, members in teams.items() if members]
        if len(sides) != 2 or winner is None or winner not in sides:
            return {}
        rows = {a: get.local(a, table) for t in sides for a in teams[t]}
        avg = {t: sum(rows[a]["rating"] for a in teams[t]) / len(teams[t]) for t in sides}
        out = {}
        for t in sides:
            other = sides[1] if t == sides[0] else sides[0]
            won = t == winner
            for a in teams[t]:
                row = rows[a]
                old = float(row["rating"])
                new = old + k_for(row, won) * ((1.0 if won else 0.0) - expected(old, avg[other]))
                streak = int(row.get("streak", 0))
                row.update(placed=_placed_after(row, won))
                row.update(rating=round(new, 1), games=int(row.get("games", 0)) + 1,
                           wins=int(row.get("wins", 0)) + (1 if won else 0),
                           streak=(max(streak, 0) + 1) if won else (min(streak, 0) - 1),
                           peak=round(max(float(row.get("peak", START)), new), 1),
                           last=int(time.time()))
                if names.get(a):
                    row["name"] = names[a]
                _table(table)[str(a)] = row
                out[a] = (old, round(new, 1))
        _save()
        return out


@shared("ratings")
def rate_ffa(key, groups: list, names: dict | None = None, table: str = "players") -> dict:
    """Rate one finished free-for-all match once (Sniper Match Solo). groups: the real players best first,
    [[account, ...], ...] (a group shares its place). Each pair of players is a game of its own (the better place
    wins it, the same place draws), averaged over the others: new = old + K x sum(result - expected) / (n - 1), K as
    rate_match's; the first group won the match. Returns {account: (old, new)}; {} when it was rated before or fewer
    than two players count."""
    names = names or {}
    with _lock:
        if key in _KEPT["rated"]:
            return {}
        _KEPT["rated"][key] = time.monotonic()
        if len(_KEPT["rated"]) > 200:
            for old in sorted(_KEPT["rated"], key=_KEPT["rated"].get)[:100]:
                _KEPT["rated"].pop(old, None)
        place = {}
        for i, group in enumerate(groups or []):
            for a in group or []:
                place.setdefault(int(a), i)
        if len(place) < 2:
            return {}
        rows = {a: get.local(a, table) for a in place}
        before = {a: float(rows[a]["rating"]) for a in place}
        out = {}
        for a in place:
            row, old, won = rows[a], before[a], place[a] == 0
            score = sum((1.0 if place[a] < place[b] else 0.5 if place[a] == place[b] else 0.0)
                        - expected(old, before[b]) for b in place if b != a)
            new = old + k_for(row, won) * score / (len(place) - 1)
            streak = int(row.get("streak", 0))
            row.update(rating=round(new, 1), games=int(row.get("games", 0)) + 1,
                       wins=int(row.get("wins", 0)) + (1 if won else 0),
                       streak=(max(streak, 0) + 1) if won else (min(streak, 0) - 1),
                       peak=round(max(float(row.get("peak", START)), new), 1), last=int(time.time()))
            if names.get(a):
                row["name"] = names[a]
            _table(table)[str(a)] = row
            out[a] = (old, round(new, 1))
        _save()
        return out


# A table cleared once (Dec 18, the owner;
# until rated_modes went on that morning every team match rated its players into "players"). The stamps applied are
# kept in the same file ("resets": {table: [stamp, ...]}), written with the clear, so a restart doesn't clear again.
# Local only (not @shared): the main process, which owns this file, calls it (login_flow.ranked_reset_check).
def reset_table(table: str, stamp: str):
    """Clear one table (every account back to the start) unless this stamp was applied to it before. Returns how
    many rows it cleared, or None when the stamp was already applied."""
    name, stamp = table_name(table), str(stamp)
    with _lock:
        doc = _doc()
        done = doc.setdefault("resets", {})
        if stamp in done.get(name, []):
            return None
        cleared = len(doc.get(name) or {})
        doc[name] = {}
        done[name] = list(done.get(name, [])) + [stamp]
        _save()
        return cleared


@shared("ratings")
def board(limit: int = 10, table: str = "players") -> list:
    """[(place, account, row)] by rating, players with a rated match."""
    with _lock:
        rows = [(int(a), dict(r)) for a, r in _table(table).items() if int(r.get("games", 0)) > 0]
    rows.sort(key=lambda ar: (-float(ar[1]["rating"]), -int(ar[1].get("wins", 0))))
    return [(i + 1, a, r) for i, (a, r) in enumerate(rows[:limit])]


@shared("ratings")
def place_of(aid: int, table: str = "players"):
    """(place, out of) or None."""
    with _lock:
        rows = [(int(a), float(r["rating"])) for a, r in _table(table).items() if int(r.get("games", 0)) > 0]
    rows.sort(key=lambda ar: -ar[1])
    for i, (a, _r) in enumerate(rows):
        if a == aid:
            return i + 1, len(rows)
    return None
