# SPDX-License-Identifier: AGPL-3.0-only
"""Parties (Oct 25 vote). Off until
match_settings.json "parties": true, so it can be tried with two accounts
first (docs/parties.md has the client research).

What the game sends (ironsight.exe):
  e2 <u32 id> <wstr8 name>     invite (lobby chat name menu 0x1402b40a0, invite
                               by name 0x140169f10, friend list...)
  e3 <u16 answer> <u32 id>     the invitee's answer to the inviter id:
                               0x2775 accept (0x1401678e0), 0x2776 decline
  e6                           leave the party
  e9 <u32 id>                  make someone the leader
  ee <u32 id>                  kick someone

What it reads (lobby dispatcher 0x1402d6862, wstr8 = u8 byte length +
UTF-16LE):
  e2 <wstr8 name> <u32 id> <u32> <wstr8>  "Agent %s invited you to a Party."
                                           with Accept / Decline (0x1402df80e)
  e3 <u16 result> <wstr8 name> <u32 id>   to the inviter: the invite went
                                           out (official: e3 0000 "P1AY" id)
  e7 <u16>                                you are in a party (list cleared)
  e4 <wstr8 name> <u32 id> <wstr8 clan> <u32 state> <u16 level>
                                           a member (official state 3)
  e9 <u32 id>                             the leader ("is now the Party leader")
  e5 <u32 id> <wstr8 name>                a member left
  ee <u32 id>                             a member was kicked
  ea                                       you are out of the party
In a party only the leader can pick a mode ("Only the Party leader can
select the game modes."), so the leader's Quick Match brings the members
along (login_flow).
"""
from __future__ import annotations

import struct
import threading
import time

from . import matchstate

# Oct 29, the owner (after a party of four against one): a report (the official game allowed 4). Nov 6, picked
# by the owner (a player): back to 4, since team balance now splits a party
# like anyone else (party_same_team false)
MAX_MEMBERS = 4
INVITE_SECONDS = 120.0
ACCEPT, DECLINE = 0x2775, 0x2776
RESULT_DECLINED = 0x277C       # e3 to the inviter: "Agent %s declined your invitation." (gfx0000485)
# (Dec 18; the lobby scene's e3 case 0x1402b4e50) the game's own texts for an invite it can't make:
RESULT_FULL = 0x2778           # "The Party is full." (gfx0000489)
RESULT_IN_ANOTHER = 0x277D     # "The player has already joined another Party." (gfx0000487)
RESULT_ALREADY_IN = 0x277A     # "Cannot join - Already in a Party." (gfx0000943)
# FailEnterParty e8 <u32 code>: "Party entry fail code: [%d]" (gfx0001208), the code shown as a number. No official
# code is known: ours are the e3 codes above for the same cause, and 0x2779 (no e3 text) for an invite that is gone.
ENTER_FAIL_GONE = 0x2779
MEMBER_STATE = 3                 # official f4 / e4 records
# A member's state in e4 / f4: the friend list's (friends.py: 0 offline, 1 lobby, 2 matching, 3 playing). The game's
# invite checks read the same record field (+0x60): 2 and 3 "Select player is currently in game." (0x140174740).
STATE_LOBBY, STATE_PLAYING = 1, 3
TEAM_OPTION_SUBOP = 6            # ExtLobbyPacket 70 06 <u32 0> <u8 on>: the "Team Separation" option

_KEPT = matchstate.__dict__.setdefault("PARTY_STATE", {
    "lock": threading.RLock(), "parties": {}, "member_of": {}, "invites": {}, "next": [1]})
_lock = _KEPT["lock"]
_PARTIES: dict = _KEPT["parties"]       # party id -> {"leader": aid, "members": [aid, ...]}
_MEMBER_OF: dict = _KEPT["member_of"]   # aid -> party id
_INVITES: dict = _KEPT["invites"]       # (inviter, target) -> time


def wstr8(text: str) -> bytes:
    data = (text or "")[:32].encode("utf-16-le")
    return bytes([len(data)]) + data


def read_wstr8(p: bytes, o: int) -> tuple[str, int]:
    n = p[o] if o < len(p) else 0
    return p[o + 1:o + 1 + n].decode("utf-16-le", "replace"), o + 1 + n


# ---------------------------------------------------------------- messages
def invite_msg(name: str, aid: int) -> bytes:
    return b"\xe2" + wstr8(name) + struct.pack("<II", aid, 0) + wstr8("")


def invite_sent_msg(name: str, aid: int, result: int = 0) -> bytes:
    return b"\xe3" + struct.pack("<H", result) + wstr8(name) + struct.pack("<I", aid)


def enter_party_msg() -> bytes:
    return b"\xe7" + struct.pack("<H", 0)


def member_msg(name: str, aid: int, level: int = 1, clan: str = "", state: int = MEMBER_STATE,
               op: int = 0xE4) -> bytes:
    return (bytes([op]) + wstr8(name) + struct.pack("<I", aid) + wstr8(clan)
            + struct.pack("<IH", int(state), max(1, min(int(level), 0xFFFF))))


def update_msg(name: str, aid: int, level: int = 1, clan: str = "", state: int = MEMBER_STATE) -> bytes:
    """ChangePartyUserInfo f4: e4's record. The game finds the member by id and takes the name, clan, state and
    level (lobby dispatcher 0x1402d67e0 case 0xf4), then redraws the party view."""
    return member_msg(name, aid, level, clan, state, op=0xF4)


def enter_fail_msg(code: int) -> bytes:
    """FailEnterParty e8 <u32 code> (lobby scene case 0xe8): "Party entry fail code: [%d]"."""
    return b"\xe8" + struct.pack("<I", int(code) & 0xFFFFFFFF)


def option_msg(on: bool) -> bytes:
    """ExtLobbyPacket 70 06 <u32 0> <u8 on> (0x140214010 case 6): sets or clears the party's Team Separation bit
    (party +0x128 bit 3, which the game's Quick Match 41 sends as its byte 1) and redraws the option
    (SetPartyMixMatchOption)."""
    return b"\x70" + bytes([TEAM_OPTION_SUBOP]) + struct.pack("<IB", 0, 1 if on else 0)


# The members' looks in the lobby (Nov 14, Dynamic, a player). The lobby stands
# each member next to you (0x1401c1a70 -> 0x1401c20a0, slots at fixed
# offsets from your spot) built from a store in the party manager
# (0x140D26AB0 + 0x100: u32 id, 36-byte character, 40-byte outfit), which
# only ExtLobbyPacket 70 04 fills (0x140214010 case 4 -> 0x1400f1c40):
#   70 04 <u8 n> n x (u32 member id, character[36], outfit[40])
# character: u32 a variant index at 0 (0), u16 the character (1001 ...) at 4
# (the lobby builder 0x1401bdcb5 -> 0x1401babe0 takes these two), u16 x4 and 2 bytes we leave 0,
# u16 the weapon in hand at 0x10 (gun_info index, 0x1401bdf33) and u16 its
# item at 0x12, u16 x6 at 0x14-0x1e and u32 at 0x20 left 0 (not traced);
# outfit: the ten parts' u16 ids, then their ten u16 items (0x1401c23c0).
# Nothing the server sent before filled it, so no member ever stood there.
LOOKS_SUBOP = 4
CHAR_LOOK_SIZE = 36
OUTFIT_SIZE = 40


# (Nov 24) the lobby's gun (0x1401be140 -> 0x140235d50 -> 0x140234bd0) reads more of the character
# block than the weapon: 0x06-0x0e the five parts (u16 part ids, looked up in the parts table 0x140356740, 0 none),
# 0x12 a key into another table (record +0x151; skipped when 0xFFFF: we sent the gun's item there, most likely the
# charm's place), 0x18 the camo (the camo table's id, 0x140237c30: the camo texture and its metal map) and 0x1c the
# skin (the skin table 0x14036ba30; 0xFFFF none). The camo and skin are the gun item's camo_info / skin_info in the
# client's item_list (item_camo.json). Match setting "party_look_gun_parts".
GUN_PARTS_AT, GUN_KEY_AT, GUN_CAMO_AT, GUN_SKIN_AT = 0x06, 0x12, 0x18, 0x1C
# (Nov 27, a player's sniper showed without its scope in a party mate's lobby) 0x14 is the gun's weapon
# type (gun_info weapontype: 0 rifle, 1 SMG, 2 sniper...): the lobby puts a part on only when that type is in the
# part's mountable_Weapon_Category list (attach_info; part record +0x50, 0x1401be140), else the socket's default
# part. We sent 0 (rifle), so rifle parts showed and sniper-only ones (Variant Scope, LongEye, Silencer 338) didn't.
GUN_TYPE_AT = 0x14


def look_entry(aid: int, char_ref, gear_refs, gun_ref=None, gun_detail=None) -> bytes:
    """gun_detail: None (the weapon and its item only, as before) or {"parts": [5 part ids], "camo": id,
    "skin": id or None, "wtype": the gun's weapon type or None}."""
    ch = bytearray(CHAR_LOOK_SIZE)
    if char_ref is not None:
        # (Nov 22, a player's crash on the test server, accepting a party: VEH at +1BAE20 right after 70 04)
        # The lobby copies these 36 bytes to its slot at +0xc (0x1401bc960) and builds the member with
        # 0x1401babe0(slot, u16 at +4 = the character, u32 at +0 = an index into that character's variant
        # records, 0x48 / 0xF0 bytes each). We sent the character in the u32 and its item in the u16: a variant
        # index of 1001+ read far past the records (the crash, and the broken looks).
        # Variant 0 (always there), the character in the u16.
        struct.pack_into("<IH", ch, 0, 0, int(char_ref[0]) & 0xFFFF)
    if gun_ref is not None:
        struct.pack_into("<HH", ch, 0x10, int(gun_ref[0]) & 0xFFFF, int(gun_ref[1]) & 0xFFFF)
        if gun_detail is not None:
            parts = [int(p or 0) & 0xFFFF for p in list(gun_detail.get("parts") or [])[:5]]
            parts += [0] * (5 - len(parts))
            struct.pack_into("<5H", ch, GUN_PARTS_AT, *parts)
            struct.pack_into("<H", ch, GUN_KEY_AT, 0xFFFF)
            if gun_detail.get("wtype") is not None:
                struct.pack_into("<H", ch, GUN_TYPE_AT, int(gun_detail["wtype"]) & 0xFFFF)
            struct.pack_into("<H", ch, GUN_CAMO_AT, int(gun_detail.get("camo") or 0) & 0xFFFF)
            skin = gun_detail.get("skin")
            struct.pack_into("<H", ch, GUN_SKIN_AT, 0xFFFF if not skin else int(skin) & 0xFFFF)
    gear = list(gear_refs or [])[:10]
    gear += [None] * (10 - len(gear))
    ids = [(g[0] if g is not None else 0) & 0xFFFF for g in gear]
    items = [(g[1] if g is not None else 0) & 0xFFFF for g in gear]
    return struct.pack("<I", aid) + bytes(ch) + struct.pack("<10H", *ids) + struct.pack("<10H", *items)


def looks_msg(entries: list) -> bytes:
    """ExtLobbyPacket 70 04: member looks (entries from look_entry)."""
    return b"\x70" + bytes([LOOKS_SUBOP, len(entries)]) + b"".join(entries)


def leader_msg(aid: int) -> bytes:
    return b"\xe9" + struct.pack("<I", aid)


def left_msg(aid: int, name: str) -> bytes:
    return b"\xe5" + struct.pack("<I", aid) + wstr8(name)


def kicked_msg(aid: int, name: str = "") -> bytes:
    """ExpulsionParty ee <u32 id>, with the name after it as the official
    e5 carried one (Oct 31: the kick line had no name)."""
    return b"\xee" + struct.pack("<I", aid) + (wstr8(name) if name else b"")


LEAVE_PARTY = b"\xea"


# ---------------------------------------------------------------- state
def party_of(aid: int):
    with _lock:
        pid = _MEMBER_OF.get(aid)
        p = _PARTIES.get(pid)
        return (pid, {"leader": p["leader"], "members": list(p["members"])}) if p else (None, None)


def members(aid: int) -> list:
    return party_of(aid)[1]["members"] if party_of(aid)[1] else []


def leader(aid: int):
    p = party_of(aid)[1]
    return p["leader"] if p else None


def invite(inviter: int, target: int, now: float | None = None, limit: int | None = None) -> str:
    """Note an invite. Returns "" or why not. limit: the party's size cap (MAX_MEMBERS unless given; login_flow
    gives a clan's party 5 for the Clan Match queue)."""
    now = time.monotonic() if now is None else now
    limit = MAX_MEMBERS if limit is None else int(limit)
    with _lock:
        if inviter == target:
            return "self"
        if target in _MEMBER_OF:
            return "in a party"
        p = _PARTIES.get(_MEMBER_OF.get(inviter))
        if p is not None and len(p["members"]) >= limit:
            return "full"
        _INVITES[(inviter, target)] = now
        return ""


def accept(target: int, inviter: int, now: float | None = None, limit: int | None = None):
    """The invitee said yes. Returns the party {"leader", "members"} or None
    (no such invite, too late, already in a party, full)."""
    now = time.monotonic() if now is None else now
    limit = MAX_MEMBERS if limit is None else int(limit)
    with _lock:
        t = _INVITES.pop((inviter, target), None)
        if t is None or now - t > INVITE_SECONDS or target in _MEMBER_OF:
            return None
        pid = _MEMBER_OF.get(inviter)
        p = _PARTIES.get(pid)
        if p is None:
            pid = _KEPT["next"][0]
            _KEPT["next"][0] += 1
            p = _PARTIES[pid] = {"leader": inviter, "members": [inviter]}
            _MEMBER_OF[inviter] = pid
        if len(p["members"]) >= limit:
            return None
        p["members"].append(target)
        _MEMBER_OF[target] = pid
        return {"leader": p["leader"], "members": list(p["members"])}


def decline(target: int, inviter: int) -> bool:
    """True when there was such an invite."""
    with _lock:
        return _INVITES.pop((inviter, target), None) is not None


def set_option(by: int, on: bool):
    """The leader's Team Separation option: the members (leader too) to tell, or None (no party, not the leader)."""
    with _lock:
        p = _PARTIES.get(_MEMBER_OF.get(by))
        if p is None or p["leader"] != by:
            return None
        p["team_option"] = bool(on)
        return list(p["members"])


def option(aid: int) -> bool:
    with _lock:
        p = _PARTIES.get(_MEMBER_OF.get(aid))
        return bool(p and p.get("team_option"))


def leave(aid: int):
    """Take a player out of their party. Returns (the others, the leader
    after, dissolved): a party left with one player is dissolved."""
    with _lock:
        pid = _MEMBER_OF.pop(aid, None)
        p = _PARTIES.get(pid)
        if p is None:
            return [], None, False
        p["members"] = [m for m in p["members"] if m != aid]
        if p["leader"] == aid and p["members"]:
            p["leader"] = p["members"][0]
        if len(p["members"]) <= 1:
            for m in p["members"]:
                _MEMBER_OF.pop(m, None)
            _PARTIES.pop(pid, None)
            return list(p["members"]), None, True
        return list(p["members"]), p["leader"], False


def set_leader(by: int, new: int) -> bool:
    with _lock:
        p = _PARTIES.get(_MEMBER_OF.get(by))
        if p is None or p["leader"] != by or new not in p["members"]:
            return False
        p["leader"] = new
        return True


def can_kick(by: int, target: int) -> bool:
    with _lock:
        p = _PARTIES.get(_MEMBER_OF.get(by))
        return p is not None and p["leader"] == by and target in p["members"] and target != by


def reset() -> None:
    with _lock:
        _PARTIES.clear()
        _MEMBER_OF.clear()
        _INVITES.clear()
