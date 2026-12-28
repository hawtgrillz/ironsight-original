# SPDX-License-Identifier: AGPL-3.0-only
"""Clans (Oct 25 vote). Off until match_settings.json
"clans": true, so it can be tried with two accounts first (docs/clans.md has
the client research). Kept in data/clans.json.

ClanInfo 6a <u8 sub-op> ... What the game sends (ironsight.exe):
  6a 00 <wstr8 name> <wstr8 summary> <u32 join condition> <u32 mark>
                                   Create Clan (0x14015D4E0)
  6a 01                            Leave Clan / Disband Clan, after Yes
                                   (0x1401E6640)
  6a 04 <wstr8 text> <u16> <u16>   Search Clan (0x14015B7D0)
  6a 05 <wstr8 name> <u32 condition> <wstr8 summary> <u32 mark>
                                   Manage Clan (0x14015D6C0)
  6a 06 <wstr8 text>               Clan notice (0x1401E59B0)
  6a 0c <u32 member> <u32 grade>   member menu: Appoint officer (grade 1) /
                                   back to member (grade 0) (0x14015BB60
                                   cases 2 and 3)
  6a 0e <u32 clan> <wstr8 clan name>
                                   Join a Clan: the Search Clan list's Join
                                   (0x14015DAB0; the name and id come from the
                                   search records, 0x1400EAFA0). Read as an
                                   expel until Oct 27: a report (a player)
  6a 0f <wstr8 name>               Invite to Clan (user menus, chat name menu)
  6a 10 <u32 clan> <wstr8 clan name> <u8 1|0>
                                   the invitation popup's Accept / Decline
  6a 11 <u32 member> <wstr8 name>  member menu: Kick (0x14015BB60 case 4; an
                                   officer's menu reaches it as its 3rd item).
                                   Read as "make leader" until Nov 20: a report (a player)
  6a 2c <u32 member>               member menu: hand the clan over, after Yes
                                   on "Would you like to [transfer] clan
                                   leadership?" (case 6: the popup's handler
                                   0x1409be048 sends it)

What it reads (lobby 0x1402DB620, Clan screen 0x14015CF40; wstr8 = u8
byte length + UTF-16LE; the limits below are bytes with the terminator):
  6a 00 / 6a 02  my clan: u32 clan, wstr8 name (66), u32, wstr8 leader (34),
                 u32 exp, u16 level, u16, u32, u32 rank points, u32 losses,
                 u32 wins, u32 join condition, wstr8 summary (258), u32 mark,
                 u64 created (unix). The Clan screen shows the clan (not the
                 "Why not join a Clan?" page) once the clan id is non-zero.
  6a 01  u32 clan, u32 account: that account is out of the clan (yours:
         the clan data is cleared; another: taken off the member list)
  6a 03  u32 clan (must be yours), u16 count, then per member:
         u32 account, wstr8 name (34), u32 grade (2 = leader), u16 level,
         u32, u64 last seen (unix), u32 state (0 offline, 1 lobby,
         2 matching, 3 playing), u64, u32, u32, u32
  6a 05  u32 clan, wstr8 name, u32 condition, wstr8 summary, u32 mark
  6a 0a / 0b / 0c  u32 clan, u32 account, then u32 state / u16 level /
         u32 grade (grade 2 makes them the leader)
  6a 0e  u32 clan, then a member record without its last three u32:
         "<name> has joined the Clan."
  6a 0f  u32 clan, wstr8 clan name: "%s Clan sent you an invitation."
  6a 07  the clan news list: u32 clan, u8 (0 = a new list, 1 = add
         to the list), then records to the end of the message: u32 kind,
         u32 value, wstr8 text (258), u64 time (unix). See NEWS_* below.
  6a 1c  u32 clan, u32 place, u32 rank points, u32 losses, u32 wins: the
         clan's Clan Match numbers (0x1402dbdbe), no redraw.
  6a 26  u32 mark: the Clan screen (0x14015cf40) sets the clan's mark and
         shows "Clan Mark has been changed." (msg0010212). The lobby's
         6a 05 reader takes name, condition and summary only, not the mark.
Refusals are GameMessage 1f codes (0x1402B7850): 0x01 + wstr8 name "Agent
%s doesn't exist.", 0x64 + wstr8 "This name is already in use.", 0x66 "You
are currently not part of any Clan.", 0x69 "Cannot join - Already in a
Clan.", 0x72 "Not enough authority.", 0x7d + wstr8 "[%s] has reached max.
capacity.", 0x7e "User is already invited to the Clan.", 0x7f "You did not
receive an invitation."
"""
from __future__ import annotations

import json
import os
import struct
import threading
import time

from . import datadir
from . import matchstate
from . import awardbox
from .shared import shared

GRADE_MEMBER, GRADE_OFFICER, GRADE_LEADER = 0, 1, 2
STATE_OFFLINE, STATE_LOBBY, STATE_MATCHING, STATE_PLAYING = 0, 1, 2, 3
MAX_MEMBERS = 50
NAME_MIN, NAME_MAX = 4, 16
LIST_MOST = 7600                  # Search Clan: a message holds 8,192 bytes, and one over it reached nobody
SUMMARY_MAX = 127                 # (the length before it is one byte, of two for each letter)
INVITE_SECONDS = 300.0
FIRST_CLAN_ID = 1001

MSG_NO_AGENT, MSG_NAME_TAKEN, MSG_NOT_IN_CLAN = 0x01, 0x64, 0x66
MSG_ALREADY_IN_CLAN, MSG_NO_AUTHORITY, MSG_FULL = 0x69, 0x72, 0x7D
MSG_ALREADY_INVITED, MSG_NO_INVITE, MSG_NAME_RULES = 0x7E, 0x7F, 0x6E
# (Dec 18, read from the GameMessage handler 0x1402b7850's jump table) 0x73 "Failed to join the
# Clan: level requirement not met." (gfx0000967, no text), 0x74 + wstr8 clan name "[%s] is private." (gfx0000968).
MSG_LEVEL_TOO_LOW, MSG_PRIVATE = 0x73, 0x74
# The clan's "who may join" (6a 00 / 6a 05 u32 condition; the news line's [Open | Level 10 | Level 30 | Level 50 |
# Invitation Only], localization gfx0001096 kind 12): the player level a Join from Search Clan needs, None = only by
# invitation. An invitation (6a 10) joins whatever the condition.
JOIN_LEVEL = {0: 0, 1: 10, 2: 30, 3: 50, 4: None}

PATH = datadir.path("clans.json")

_KEPT = matchstate.__dict__.setdefault("CLAN_STATE", {"lock": threading.RLock(), "doc": None,
                                                       "path": None, "invites": {}})
_lock = _KEPT["lock"]
_INVITES: dict = _KEPT["invites"]       # (clan id, account) -> time


def wstr8(text: str, chars: int = NAME_MAX) -> bytes:
    # (Dec 24, security audit) 128 letters are 256 bytes, one too many for the length: a clan saved with such a summary broke
    # Search Clan for everybody, after a restart too
    data = (text or "")[:chars].encode("utf-16-le", "ignore")[:254]
    return bytes([len(data)]) + data


def read_wstr8(p: bytes, o: int) -> tuple[str, int]:
    n = p[o] if o < len(p) else 0
    return p[o + 1:o + 1 + n].decode("utf-16-le", "replace"), o + 1 + n


# ---------------------------------------------------------------- storage
def _doc(path: str | None = None) -> dict:
    path = path or _KEPT["path"] or PATH
    with _lock:
        if _KEPT["doc"] is None or _KEPT["path"] != path:
            try:
                with open(path, encoding="utf-8") as fh:
                    doc = json.load(fh)
            except (OSError, ValueError):
                doc = {}
            doc.setdefault("v", 1)
            doc.setdefault("next", FIRST_CLAN_ID)
            doc.setdefault("clans", {})
            if doc.get("points_rule") != "game":
                # Dec 17: rank points moved by an Elo of ours for a few hours (from 1200) before the game's own clan
                # rules (from 0) replaced it; those points start again at 0, wins and losses stay
                for c in doc["clans"].values():
                    c["points"] = 0
                doc["points_rule"] = "game"
            _KEPT["doc"], _KEPT["path"] = doc, path
        return _KEPT["doc"]


def _save() -> None:
    doc, path = _KEPT["doc"], _KEPT["path"] or PATH
    if doc is None:
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=1, sort_keys=True)
    os.replace(tmp, path)


def use_path(path: str | None) -> None:
    """Point the store at another file (tests); None = data/clans.json."""
    with _lock:
        _KEPT["doc"], _KEPT["path"] = None, path
        _INVITES.clear()


def _copy(clan: dict | None) -> dict | None:
    return None if clan is None else json.loads(json.dumps(clan))


@shared("clans")
def clan_of(aid: int) -> dict | None:
    with _lock:
        for clan in _doc()["clans"].values():
            if str(aid) in clan["members"]:
                return _copy(clan)
        return None


@shared("clans")
def tags_of(aids) -> dict:
    """{str(account id): clan name} for the ones in a clan, in one call (Nov
    19: a Europe lobby asked the main server clan_of once per friend, ~150 ms each,
    and the friends list held the lobby up 2.2-2.4 s for 15 friends)."""
    want = {str(int(a)) for a in list(aids or [])[:500]}
    out = {}
    with _lock:
        for clan in _doc()["clans"].values():
            for m in clan["members"]:
                if m in want:
                    out[m] = clan["name"]
    return out


@shared("clans")
def get(cid: int) -> dict | None:
    with _lock:
        return _copy(_doc()["clans"].get(str(cid)))


@shared("clans")
def by_name(name: str) -> dict | None:
    want = (name or "").strip().lower()
    with _lock:
        for clan in _doc()["clans"].values():
            if clan["name"].lower() == want:
                return _copy(clan)
        return None


def name_ok(name: str) -> bool:
    return NAME_MIN <= len(name) <= NAME_MAX and name.isalnum() and len(name.encode("utf-16-le")) <= 2 * NAME_MAX


@shared("clans")
def create(aid: int, handle: str, name: str, summary: str = "", condition: int = 0,
           mark: int = 0, now: float | None = None):
    """Returns (clan, 0) or (None, GameMessage code)."""
    now = time.time() if now is None else now
    name = (name or "").strip()
    if not name_ok(name):
        return None, MSG_NAME_RULES
    with _lock:
        if clan_of(aid) is not None:
            return None, MSG_ALREADY_IN_CLAN
        if by_name(name) is not None:
            return None, MSG_NAME_TAKEN
        doc = _doc()
        cid = doc["next"]
        doc["next"] = cid + 1
        clan = {"id": cid, "name": name, "summary": (summary or "")[:SUMMARY_MAX],
                "condition": int(condition) if condition in JOIN_LEVEL else 0, "mark": int(mark), "created": int(now),
                "leader": aid, "exp": 0, "level": 1, "wins": 0, "losses": 0, "points": 0,
                "members": {str(aid): {"name": handle, "grade": GRADE_LEADER, "joined": int(now),
                                       "seen": int(now), "level": 1}}}
        doc["clans"][str(cid)] = clan
        _save()
        return _copy(clan), 0


@shared("clans")
def invite(cid: int, target: int, now: float | None = None) -> int:
    """Note an invitation. Returns 0 or a GameMessage code."""
    now = time.monotonic() if now is None else now
    with _lock:
        clan = _doc()["clans"].get(str(cid))
        if clan is None:
            return MSG_NOT_IN_CLAN
        if clan_of(target) is not None:
            return MSG_ALREADY_IN_CLAN
        if len(clan["members"]) >= MAX_MEMBERS:
            return MSG_FULL
        t = _INVITES.get((cid, target))
        if t is not None and now - t < INVITE_SECONDS:
            return MSG_ALREADY_INVITED
        _INVITES[(cid, target)] = now
        return 0


@shared("clans")
def accept(cid: int, aid: int, handle: str, level: int = 1, now: float | None = None):
    """Returns (clan, 0) or (None, GameMessage code)."""
    mono = time.monotonic() if now is None else now
    with _lock:
        t = _INVITES.pop((cid, aid), None)
        if t is None or mono - t > INVITE_SECONDS:
            return None, MSG_NO_INVITE
        clan = _doc()["clans"].get(str(cid))
        if clan is None:
            return None, MSG_NO_INVITE
        if clan_of(aid) is not None:
            return None, MSG_ALREADY_IN_CLAN
        if len(clan["members"]) >= MAX_MEMBERS:
            return None, MSG_FULL
        wall = int(time.time())
        clan["members"][str(aid)] = {"name": handle, "grade": GRADE_MEMBER, "joined": wall,
                                     "seen": wall, "level": int(level)}
        _news(clan, NEWS_JOINED, 0, handle)
        _save()
        return _copy(clan), 0


@shared("clans")
def join(cid: int, aid: int, handle: str, level: int = 1, name: str = "", conditions: bool = True,
         known_level: int | None = None):
    """Join a Clan from the Search Clan list (6a 0e <clan> <clan name>).
    Returns (clan, 0), (None, GameMessage code), or (None, 0) when the clan
    is gone. The game's own refusals: "Cannot join - Already in a Clan."
    (0x69), "[%s] has reached max. capacity." (0x7d), and the clan's "who
    may join" (JOIN_LEVEL, Dec 18): "[%s] is private." (0x74) for an
    invitation-only clan, "Failed to join the Clan: level requirement not
    met." (0x73) below Level 10 / 30 / 50, judged on known_level (None: the
    level isn't known on this server yet, so only "Invitation Only" stops
    the join). conditions=False (match_settings "clan_join_conditions"
    false) = as before: anyone joins."""
    with _lock:
        clan = _doc()["clans"].get(str(cid))
        want = (name or "").strip().lower()
        if clan is not None and want and clan["name"].lower() != want:
            clan = None                   # the id was reused: go by the name
        if clan is None and want:
            clan = next((c for c in _doc()["clans"].values() if c["name"].lower() == want), None)
        if clan is None:
            return None, 0
        if clan_of(aid) is not None:
            return None, MSG_ALREADY_IN_CLAN
        if len(clan["members"]) >= MAX_MEMBERS:
            return None, MSG_FULL
        if conditions:
            try:
                need = JOIN_LEVEL.get(int(clan.get("condition", 0) or 0), 0)
            except (TypeError, ValueError):
                need = 0
            if need is None:
                return None, MSG_PRIVATE
            if known_level is not None and int(known_level) < need:
                return None, MSG_LEVEL_TOO_LOW
        _INVITES.pop((clan["id"], aid), None)
        wall = int(time.time())
        clan["members"][str(aid)] = {"name": handle, "grade": GRADE_MEMBER, "joined": wall,
                                     "seen": wall, "level": int(level)}
        _news(clan, NEWS_JOINED, 0, handle)
        _save()
        return _copy(clan), 0


@shared("clans")
def decline(cid: int, aid: int) -> None:
    with _lock:
        _INVITES.pop((cid, aid), None)


@shared("clans")
def leave(aid: int):
    """aid leaves their clan; the leader leaving disbands it. Returns
    (clan as it was, the members still in it, disbanded)."""
    with _lock:
        clan = clan_of(aid)
        if clan is None:
            return None, [], False
        live = _doc()["clans"][str(clan["id"])]
        if clan["leader"] == aid:
            _doc()["clans"].pop(str(clan["id"]), None)
            _save()
            return clan, [int(a) for a in clan["members"] if int(a) != aid], True
        gone = live["members"].pop(str(aid), None)
        _news(live, NEWS_LEFT, 0, (gone or {}).get("name", ""))
        _save()
        return _copy(live), [int(a) for a in live["members"]], False


@shared("clans")
def expel(by: int, target: int):
    """Returns (clan after, 0) or (None, code). Leaders and officers may
    expel ordinary members; nobody expels the leader."""
    with _lock:
        clan = clan_of(by)
        if clan is None:
            return None, MSG_NOT_IN_CLAN
        me = clan["members"][str(by)]
        them = clan["members"].get(str(target))
        if them is None or target == by:
            return None, MSG_NO_AGENT
        if me["grade"] < GRADE_OFFICER or them["grade"] >= me["grade"]:
            return None, MSG_NO_AUTHORITY
        live = _doc()["clans"][str(clan["id"])]
        live["members"].pop(str(target), None)
        _news(live, NEWS_EXPELLED, 0, them.get("name", ""))
        _save()
        return _copy(live), 0


@shared("clans")
def set_grade(by: int, target: int, grade: int):
    """The leader sets a member's grade; GRADE_LEADER hands the clan over
    (the old leader becomes an officer). Returns (clan, changed {account:
    grade}) or (None, code)."""
    with _lock:
        clan = clan_of(by)
        if clan is None:
            return None, MSG_NOT_IN_CLAN
        if clan["leader"] != by:
            return None, MSG_NO_AUTHORITY
        if str(target) not in clan["members"] or target == by or grade not in (
                GRADE_MEMBER, GRADE_OFFICER, GRADE_LEADER):
            return None, MSG_NO_AGENT
        live = _doc()["clans"][str(clan["id"])]
        live["members"][str(target)]["grade"] = grade
        changed = {target: grade}
        if grade == GRADE_LEADER:
            live["members"][str(by)]["grade"] = GRADE_OFFICER
            live["leader"] = target
            changed[by] = GRADE_OFFICER
            _news(live, NEWS_LEADER, 0, live["members"][str(target)].get("name", ""))
        else:
            _news(live, NEWS_GRADE, grade, live["members"][str(target)].get("name", ""))
        _save()
        return _copy(live), changed


@shared("clans")
def fix_leader(clan_name: str, handle: str, fix_id: str):
    """A data fix, once per fix_id: hand the clan back to the member called
    handle; the leader they replace becomes an ordinary member (Nov 20: our
    server read the Kick button as "make leader", so a leader who kicked
    someone handed them the clan). Returns (clan, changed {account: grade})
    or (None, why) - why is "done", "no clan" or "no member"."""
    with _lock:
        doc = _doc()
        done = doc.setdefault("fixes_done", [])
        if fix_id in done:
            return None, "done"
        want = (clan_name or "").strip().lower()
        live = next((c for c in doc["clans"].values() if c["name"].lower() == want), None)
        if live is None:
            return None, "no clan"
        who = (handle or "").strip().lower()
        aid = next((int(a) for a, m in live["members"].items() if (m.get("name") or "").lower() == who), None)
        if aid is None:
            return None, "no member"
        changed = {}
        old = int(live["leader"])
        if old != aid:
            if str(old) in live["members"]:
                live["members"][str(old)]["grade"] = GRADE_MEMBER
                changed[old] = GRADE_MEMBER
            live["members"][str(aid)]["grade"] = GRADE_LEADER
            live["leader"] = aid
            changed[aid] = GRADE_LEADER
        done.append(fix_id)
        _save()
        return _copy(live), changed


@shared("clans")
def update(by: int, **fields):
    """The leader changes name / summary / condition / mark. Returns (clan,
    0) or (None, code)."""
    with _lock:
        clan = clan_of(by)
        if clan is None:
            return None, MSG_NOT_IN_CLAN
        if clan["leader"] != by:
            return None, MSG_NO_AUTHORITY
        name = fields.get("name")
        if name is not None and name.strip() and name.strip().lower() != clan["name"].lower():
            name = name.strip()
            if not name_ok(name):
                return None, MSG_NAME_RULES
            if by_name(name) is not None:
                return None, MSG_NAME_TAKEN
            fields["name"] = name
        elif name is not None:
            fields.pop("name")
        if fields.get("condition") not in JOIN_LEVEL:
            fields.pop("condition", None)
        live = _doc()["clans"][str(clan["id"])]
        for k in ("name", "summary", "condition", "mark"):
            if fields.get(k) is not None:
                new = fields[k] if k != "summary" else fields[k][:SUMMARY_MAX]
                if new != live.get(k):
                    kind = {"name": NEWS_NAME, "summary": NEWS_SUMMARY, "condition": NEWS_CONDITION,
                            "mark": NEWS_MARK}[k]
                    _news(live, kind, int(new) if k == "condition" else 0, new if k == "name" else "")
                live[k] = new
        _save()
        return _copy(live), 0


@shared("clans")
def note_member(aid: int, handle: str | None = None, level: int | None = None,
                now: float | None = None) -> dict | None:
    """Keep a member's name, level and last-seen time current (login, the
    end of a match). Returns their clan."""
    with _lock:
        clan = clan_of(aid)
        if clan is None:
            return None
        m = _doc()["clans"][str(clan["id"])]["members"][str(aid)]
        changed = False
        for k, v in (("name", handle), ("level", level)):
            if v is not None and v != "Player" and m.get(k) != v:
                m[k] = v
                changed = True
        m["seen"] = int(time.time() if now is None else now)
        if changed:
            _save()
        # (Dec 26, a player: the clan page's level badge is wrong) the clan with these changes in it: the copy from before
        # them went out, so the page showed each member the level they had at their lobby before
        return clan_of(aid)


# Dec 17 (the owner): a clan battle moves
# the clan's rank points (the Clan screen's, Search Clan's and the Ranking screen's Clan Match tab) by the game's own
# clan ranking rules (game_config.lua "ranking_*"): a clan starts at 0 (ranking_base); a win gives 20 at every grade
# (ranking_win*); a loss takes 0 in Bronze, 4 in Silver, 8 in Gold, 12 in Platinum, 16 in Diamond, 20 in Master
# (ranking_lose*); the grades are those of ratings.TIERS (Bronze 0, Silver 500 ... Master 2500), never below 0.
CLAN_WIN = 20
CLAN_LOSE = {"Bronze": 0, "Silver": 4, "Gold": 8, "Platinum": 12, "Diamond": 16, "Master": 20}
CLAN_GRADES = ((2500, "Master"), (2000, "Diamond"), (1500, "Platinum"), (1000, "Gold"), (500, "Silver"), (0, "Bronze"))


def clan_points(clan: dict | None) -> int:
    """The clan's rank points (0 before its first battle)."""
    return max(0, int((clan or {}).get("points", 0) or 0))


def clan_grade(points: int) -> str:
    return next(n for f, n in CLAN_GRADES if int(points) >= f)


# Clan EXP and level (Dec 17). The game's files have no clan level table (game_config.lua,
# the other script files and the old copy: none) and the game reads none: the Clan screen shows clan_level (u16) and
# clan_now_exp (u32) from 6a 02 and has a clan_target_exp it never gets from 6a 02 (0x1400e9be9; struct +0x54). So the
# numbers are ours: match_settings "clan_exp" {"win": EXP, "loss": EXP, "levels": [EXP at level 2, at 3, ...]}; no
# setting (the default) = no clan EXP, as before.
def clan_level_for(exp: int, levels) -> int:
    """1 + how many of the level thresholds the EXP has reached."""
    try:
        return 1 + sum(1 for t in levels or () if int(exp) >= int(t))
    except (TypeError, ValueError):
        return 1


def _clan_exp_gain(cfg, won: bool) -> int:
    if not isinstance(cfg, dict):
        return 0
    try:
        return max(0, int(cfg.get("win" if won else "loss", 0) or 0))
    except (TypeError, ValueError):
        return 0


@shared("clans")
def add_result(cid: int, won: bool, vs_points: int | None = None, exp: dict | None = None,
               vs_clan: int | None = None, mid: str | None = None) -> int | None:
    """Count a clan battle and move the clan's rank points by the game's rules. vs_points (the other clan's points)
    is kept for callers and not needed by the rules. exp: match_settings "clan_exp" (None = no clan EXP). vs_clan:
    the other clan's id, for the clan news line "[Clan Match] vs <clan> Victory / Defeat" (None = no news line).
    Returns the clan's new points."""
    with _lock:
        live = _doc()["clans"].get(str(cid))
        if live is None:
            return None
        if mid is not None and not awardbox.first_time(live, mid, 6):
            return int(live.get("points", 0))        # counted already: sent again after its answer got lost
        live["wins" if won else "losses"] += 1
        live["last_battle"] = int(time.time())          # the Clan Match season it played in
        mine = clan_points(live)
        live["points"] = mine + CLAN_WIN if won else max(0, mine - CLAN_LOSE[clan_grade(mine)])
        gain = _clan_exp_gain(exp, won)
        if gain:
            live["exp"] = int(live.get("exp", 0) or 0) + gain
            live["level"] = clan_level_for(live["exp"], exp.get("levels"))
        if vs_clan is not None:
            other = _doc()["clans"].get(str(vs_clan))
            _news(live, NEWS_CLAN_MATCH, NEWS_WIN if won else NEWS_LOSS,
                  "vs " + (other["name"] if other else "?"))
        _save()
        return int(live.get("points", 0))


# Clan news (read from ironsight.exe): the Clan screen's news list (MyClanNewsList, 0x14015b2b0) is the
# game's own list of the last 50 6a 07 records (0x1400ebb20), drawn by 0x1400ebde0 as "[text] <message>" with the
# time as "Recent" (under a minute), "%d M ago", "%d H ago", "%d D ago", "%d MO ago" or "Over 1 year ago". The game
# never asks for it: the server sends it. Kinds and what they show (localization_eng.xml):
#   0 "[name] has joined the Clan."   1 "[name] has left the Clan."   2 "[name] has been expelled from the Clan."
#   3 "[name] 's rank [Common | Deputy | Leader] is now the new rank." (value = the new grade 0 / 1 / 2)
#   4 "[name] is the new leader of the Clan."   10 "[text]"   11 "[name] Clan Name has been changed."
#   12 "[Open | Level 10 | Level 30 | Level 50 | Invitation Only] is the new condition to join the Clan." (value 0-4)
#   13 "Clan Summary has been changed."   14 "Clan Mark has been changed."
#   17 "[Clan Match] text  Draw | Victory | Defeat" (value 0 / 1 / 2)
# 15 / 16 ("is now the level of your Clan / of the vault") hand the value to a %ls: not sent.
NEWS_JOINED, NEWS_LEFT, NEWS_EXPELLED, NEWS_GRADE, NEWS_LEADER = 0, 1, 2, 3, 4
NEWS_TEXT, NEWS_NAME, NEWS_CONDITION, NEWS_SUMMARY, NEWS_MARK, NEWS_CLAN_MATCH = 10, 11, 12, 13, 14, 17
NEWS_DRAW, NEWS_WIN, NEWS_LOSS = 0, 1, 2
NEWS_MAX = 50                      # the game keeps 50 and drops the oldest (0x1400ebb20)
NEWS_TEXT_MAX = 64


def _news(live: dict, kind: int, value: int = 0, text: str = "", now: float | None = None) -> None:
    """Add a news record to a clan (the lock held), oldest first, the last NEWS_MAX kept."""
    items = live.setdefault("news", [])
    items.append([int(kind), int(value), (text or "")[:NEWS_TEXT_MAX], int(time.time() if now is None else now)])
    del items[:-NEWS_MAX]


def news_msg(clan: dict, append: bool = False, items=None) -> bytes:
    """6a 07: the clan's news (oldest first, as the game adds them to the bottom); append = add these to the list
    the game has instead of replacing it."""
    out = b"\x6a\x07" + struct.pack("<IB", int(clan["id"]), 1 if append else 0)
    for kind, value, text, when in (clan.get("news") or [] if items is None else items)[-NEWS_MAX:]:
        out += (struct.pack("<II", int(kind), int(value)) + wstr8(text, NEWS_TEXT_MAX)
                + struct.pack("<Q", max(0, int(when))))
    return out


def score_msg(clan: dict, place: int = 0) -> bytes:
    """6a 1c: the clan's Clan Match numbers after a battle (the Clan screen and the Ranking screen's Clan Match row
    read them: place at clan +0x50, points +0x19c, losses +0x1a4, wins +0x1a8)."""
    return b"\x6a\x1c" + struct.pack("<IIIII", int(clan["id"]), max(0, int(place)), clan_points(clan),
                                     int(clan.get("losses", 0)), int(clan.get("wins", 0)))


# Clan marks. The Create Clan / Manage Clan mark picker is the game's own: the clan view setup
# (0x14015a7b0) lists every item of itemtype 10, slot 19 in item_list.xml (8001-8059), and 0x1400ec750 leaves out
# game_config.lua's uniq_clan_marks (8051-8059, named after clans: "InTeam Clan Mark", "CAOS" ...), so 50 can be
# picked. The game never asks the server for a list. The mark is the item number (6a 00 / 6a 05, 6a 02 +0x48).
MARKS_PICKABLE = range(8001, 8051)
MARKS_UNIQUE = range(8051, 8060)


def mark_ok(mark, current=None) -> bool:
    """A mark the picker offers, or the clan's current one (a unique mark it was given)."""
    try:
        mark = int(mark)
    except (TypeError, ValueError):
        return False
    return mark in MARKS_PICKABLE or (current is not None and mark == int(current))


def mark_msg(mark: int) -> bytes:
    """6a 26: the clan's new mark, for the Clan screen."""
    return b"\x6a\x26" + struct.pack("<I", int(mark) & 0xFFFFFFFF)


# ---------------------------------------------------------------- messages
def info_msg(clan: dict, sub: int = 2, place: int = 0) -> bytes:
    """6a 00 (created) / 6a 02 (your clan). place: the clan's Clan Match place (clan +0x50: the Ranking screen's
    Clan Match tab shows it in the player's own row, 0x1401f3fb0; 0 = none)."""
    leader = clan["members"].get(str(clan["leader"]), {}).get("name", "")
    return (b"\x6a" + bytes([sub]) + struct.pack("<I", clan["id"]) + wstr8(clan["name"])
            + struct.pack("<I", 0) + wstr8(leader)
            + struct.pack("<IHHIIIII", int(clan.get("exp", 0)), int(clan.get("level", 1)), MAX_MEMBERS,
                          max(0, int(place)),
                          int(clan.get("points", 0)), int(clan.get("losses", 0)), int(clan.get("wins", 0)),
                          int(clan.get("condition", 0)))
            + wstr8(clan.get("summary", ""), SUMMARY_MAX)
            + struct.pack("<IQ", int(clan.get("mark", 0)), int(clan.get("created", 0))))


@shared("clans")
def search(text: str = "", limit: int = 50) -> list:
    """Clans whose name holds the text (all for an empty one), biggest first."""
    want = (text or "").strip().lower()
    with _lock:
        found = [c for c in _doc()["clans"].values() if want in c["name"].lower()]
    found.sort(key=lambda c: (-len(c["members"]), c["name"].lower()))
    return [_copy(c) for c in found[:limit]]


def search_msg(found) -> bytes:
    """6a 04: the Search Clan list (0x1400EAFA0): records back to back,
    u32 clan, wstr8 name, u32, wstr8 leader, u32 exp, u16 level, u32,
    u32 rank points, u16, u16 members, u32 who may join, wstr8 summary,
    u32 mark, u64 created; a clan id of 0 ends the list."""
    out = b"\x6a\x04"
    for clan in found:
        leader = clan["members"].get(str(clan["leader"]), {}).get("name", "")
        if len(out) > LIST_MOST:
            break
        out += (struct.pack("<I", clan["id"]) + wstr8(clan["name"]) + struct.pack("<I", 0) + wstr8(leader)
                + struct.pack("<IHIIHHI", int(clan.get("exp", 0)), int(clan.get("level", 1)), 0,
                              int(clan.get("points", 0)), MAX_MEMBERS, len(clan["members"]),
                              int(clan.get("condition", 0)))
                + wstr8(clan.get("summary", ""), SUMMARY_MAX)
                + struct.pack("<IQ", int(clan.get("mark", 0)), int(clan.get("created", 0))))
    return out + struct.pack("<I", 0)


def _member_rec(aid: int, m: dict, state: int, full: bool = True) -> bytes:
    rec = (struct.pack("<I", aid) + wstr8(m.get("name", "")) + struct.pack(
        "<IHIQIQ", int(m.get("grade", 0)), max(1, min(int(m.get("level", 1)), 0xFFFF)), 0,
        int(m.get("seen", 0)), state, int(m.get("joined", 0))))
    return rec + (struct.pack("<III", 0, 0, 0) if full else b"")


def members_msg(clan: dict, state_of=lambda aid: STATE_OFFLINE) -> bytes:
    """6a 03: the member list, the leader first."""
    order = sorted(clan["members"].items(),
                   key=lambda kv: (-int(kv[1].get("grade", 0)), kv[1].get("name", "").lower()))
    return (b"\x6a\x03" + struct.pack("<IH", clan["id"], len(order))
            + b"".join(_member_rec(int(a), m, state_of(int(a))) for a, m in order))


def joined_msg(clan: dict, aid: int, state: int = STATE_LOBBY) -> bytes:
    """6a 0e: "<name> has joined the Clan." """
    return b"\x6a\x0e" + struct.pack("<I", clan["id"]) + _member_rec(
        aid, clan["members"][str(aid)], state, full=False)


def out_msg(cid: int, account: int) -> bytes:
    """6a 01 <u32 clan> <u32 account>: that account is out of the clan. The
    game (0x1402DB7D9) clears its own clan when the account is its player's
    (0x1400E97E0) and otherwise takes that member off the list
    (0x1400EAF40). Ours sent 0 for the account: the game kept showing the
    clan it had left, and a new one couldn't be made (Oct 25, the owner)."""
    return b"\x6a\x01" + struct.pack("<II", cid, int(account))


def changed_msg(clan: dict) -> bytes:
    """6a 05: name / condition / summary / mark changed."""
    return (b"\x6a\x05" + struct.pack("<I", clan["id"]) + wstr8(clan["name"])
            + struct.pack("<I", int(clan.get("condition", 0))) + wstr8(clan.get("summary", ""), SUMMARY_MAX)
            + struct.pack("<I", int(clan.get("mark", 0))))


def state_msg(cid: int, aid: int, state: int) -> bytes:
    return b"\x6a\x0a" + struct.pack("<III", cid, aid, state)


def level_msg(cid: int, aid: int, level: int) -> bytes:
    """6a 0b: a member's level (0x1402dbdbe)."""
    return b"\x6a\x0b" + struct.pack("<IIH", cid, aid, max(1, min(int(level), 0xFFFF)))


def grade_msg(cid: int, aid: int, grade: int) -> bytes:
    return b"\x6a\x0c" + struct.pack("<III", cid, aid, grade)


def invite_msg(clan: dict) -> bytes:
    return b"\x6a\x0f" + struct.pack("<I", clan["id"]) + wstr8(clan["name"])


def game_message(code: int, text: str | None = None) -> bytes:
    return b"\x1f" + struct.pack("<H", code) + (wstr8(text) if text is not None else b"")
