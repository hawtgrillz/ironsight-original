# SPDX-License-Identifier: AGPL-3.0-only
"""Custom rooms other players can see and join (Oct 25 vote). Off until match_settings.json "custom_rooms": true, so it
can be tried with two accounts first (docs/custom_rooms.md).

What the game sends (ironsight.exe):
  37                                  RoomList: the Custom Match list opened or
                                      Refresh pressed (0x14016d210, empty)
  31 <u32 room> <u32 key> <wstr8 pw>  EnterRoom: join a room from the list
                                      (0x14016e630; key = the list record's
                                      u32 at +0xc)
  3c 00 <u8 team>                     UserSetting: team change (0x140174680)
  3c 01 <u8 1|0>                      UserSetting: Ready / not ready
  50                                  the room master's Start
  73 00 <wstr8 call sign>             InviteChannelRoom: invite a player to
                                      my room (0x1401747df)
  73 02 <u8 1 yes|0 no> <u32> <u32>   the invited player's answer, the two
                                      u32s from the invitation (0x1401e859e;
                                      on yes from inside a room the game sends
                                      LeaveRoom 32 first)

What it reads:
  37 records back to back (custom list scene 0x14016d765), each
     u32 room, u8 mode, u8 status, u32 key, u32 sub type, wstr8 name,
     u32 map (rooms on a map the client does not know are skipped),
     u8 players, u8 max players, u32 score, u8 locked, u64 created (unix),
     u32 (read, not kept)
     The list shows them through CustomListView.AddRoomList (custom_list_view
     .gfx): status 1 = waiting (ROOMSTAT_READY), anything else shows the
     "playing" icon; sub type 1 Friends only, 2 Invited players only,
     3 Everyone. Official example (ChangeRoomInfo 3a, same record):
     3a 18002600 01 0a 01000000 03000000 "PlayerHL's Room" e9030000 03 0c
     64000000 01 982a866800000000 00000000
  31 EnterRoom (0x14026CF10): u32 room, u8 mode, wstr8 name, u32 map
     (room info +0x1fc, the map CreateRoom sends), u8 status, u8 max
     players, u32 score, wstr8 password (up to 13), u32 sub type, then the
     room settings block. No result code: a refused join gets no 31.
  33 AddUser / 3d UserList: user records (login_flow._room_user)
  34 RemoveUser: wstr8 name
  38 RoomMaster: wstr8 name
  73 00 <u32> <u32> <wstr8 name, 16>  an invitation (lobby scene case 73,
     0x1402de020): "%s invited you" (msg0010240) with Yes / No; the two
     u32s come back in the answer. Ours: the room, the inviter's account.
  3c UserSetting (0x1401044A0): 3c 00 <u8 team> <wstr8 name>, or
     3c 01|02 (<u8 state> <wstr8 name>)*: state bit 0 ready, bit 1 room
     master (official: 3c 02 03 "playerabcde"); 3c 03 clears everyone's.
"""
from __future__ import annotations

import struct
import threading
import time

from . import matchstate

FIRST_ROOM_ID = 101
ROOM_KEY = 1                        # the list record's +0xc, echoed in EnterRoom
STATUS_WAITING, STATUS_PLAYING = 1, 3
SUB_FRIENDS, SUB_INVITED, SUB_EVERYONE = 1, 2, 3
STATE_READY, STATE_MASTER = 1, 2
TEAM_EDEN, TEAM_NAF = 1, 0
NAME_CHARS = 20
STALE_SECONDS = 3 * 3600            # a room nobody left properly

_KEPT = matchstate.__dict__.setdefault("ROOM_STATE", {
    "lock": threading.RLock(), "rooms": {}, "of": {}, "next": [FIRST_ROOM_ID]})
_lock = _KEPT["lock"]
_ROOMS: dict = _KEPT["rooms"]       # room id -> room
_OF: dict = _KEPT["of"]             # account id -> room id
_INVITES: dict = _KEPT.setdefault("invites", {})   # (room id, invited account) -> (inviter, time)
INVITE_SECONDS = 300


def wstr8(text: str, chars: int = NAME_CHARS) -> bytes:
    data = (text or "")[:chars].encode("utf-16-le")
    return bytes([len(data)]) + data


def read_wstr8(p: bytes, o: int) -> tuple[str, int]:
    n = p[o] if o < len(p) else 0
    return p[o + 1:o + 1 + n].decode("utf-16-le", "replace"), o + 1 + n


# ---------------------------------------------------------------- state
def _copy(room: dict | None) -> dict | None:
    if room is None:
        return None
    out = dict(room)
    out["members"] = list(room["members"])
    out["teams"] = dict(room["teams"])
    out["ready"] = list(room["ready"])
    if "kicked_bots" in room:
        out["kicked_bots"] = {t: list(v) for t, v in room["kicked_bots"].items()}
    return out


FRONT_LINE_MODE = 3


def _first_team(mode) -> int:
    """The room master's team: EDEN, but NAF (the attackers) in Front Line,
    where only NAF can take the points: alone with bots, the master always
    defended and could never capture (Nov 5)."""
    try:
        return TEAM_NAF if int(mode or 0) == FRONT_LINE_MODE else TEAM_EDEN
    except (TypeError, ValueError):
        return TEAM_EDEN


def create(aid: int, info: dict, now: float | None = None) -> dict:
    """A new room with aid as its master (aid leaves any room first).
    info: name, mode, map, max, score, password, sub_type, settings."""
    now = time.time() if now is None else now
    leave(aid)
    with _lock:
        rid = _KEPT["next"][0]
        _KEPT["next"][0] = rid + 1 if rid < 0xFFFFFF00 else FIRST_ROOM_ID
        room = {"id": rid, "name": (info.get("name") or "Room")[:NAME_CHARS],
                "mode": int(info.get("mode") or 1), "map": int(info.get("map") or 0),
                "max": max(2, min(int(info.get("max") or 12), 16)),
                "score": int(info.get("score") or 0),
                "password": info.get("password") or "",
                "sub_type": int(info.get("sub_type") or SUB_EVERYONE),
                "settings": bytes(info.get("settings") or b""),
                "master": aid, "members": [aid], "teams": {aid: _first_team(info.get("mode"))}, "ready": [],
                "status": STATUS_WAITING, "created": int(now), "touched": now}
        _ROOMS[rid] = room
        _OF[aid] = rid
        return _copy(room)


def get(rid: int) -> dict | None:
    with _lock:
        return _copy(_ROOMS.get(rid))


def room_of(aid: int) -> dict | None:
    with _lock:
        return _copy(_ROOMS.get(_OF.get(aid)))


def update(aid: int, **fields) -> dict | None:
    """The master changed the room's settings."""
    with _lock:
        room = _ROOMS.get(_OF.get(aid))
        if room is None or room["master"] != aid:
            return None
        before = room["mode"]
        for k in ("name", "mode", "map", "max", "score", "password", "sub_type", "settings"):
            if fields.get(k) is not None:
                room[k] = fields[k]
        if room["mode"] != before and len(room["members"]) == 1:
            # changed to or from Front Line while alone: the side that fits
            room["teams"][aid] = _first_team(room["mode"])
        room["touched"] = time.time()
        return _copy(room)


def note_kicked(rid: int, aid: int, until: float) -> None:
    """A real player the master kicked (login_flow._room_kick_player): kept
    out of this room until `until` (time.time()) unless invited."""
    with _lock:
        room = _ROOMS.get(rid)
        if room is not None:
            room.setdefault("kicked", {})[aid] = float(until)


def kick_bot(aid: int, team: int, name: str) -> dict | None:
    """The master kicked a bot (login_flow.room_kick): kept per team, by its
    shown name, for the room's list and the match it starts."""
    with _lock:
        room = _ROOMS.get(_OF.get(aid))
        if room is None or room["master"] != aid:
            return None
        names = room.setdefault("kicked_bots", {}).setdefault(str(team), [])
        if name not in names:
            names.append(name)
        room["touched"] = time.time()
        return _copy(room)


def set_bots(aid: int, n: int) -> dict | None:
    """The master set the room's bots a side (login_flow.room_bots_lines,
    "!bots <n>"): that many play, the kicked list starts over."""
    with _lock:
        room = _ROOMS.get(_OF.get(aid))
        if room is None or room["master"] != aid:
            return None
        room["bots"] = int(n)
        room.pop("kicked_bots", None)
        room["touched"] = time.time()
        return _copy(room)


def set_pug_rules(aid: int, on: bool) -> dict | None:
    """The master's "!pugrules on" / "!pugrules off" (login_flow room_pug_rules_lines): the room's match plays by the
    PUG rules set (banned items swapped / no damage, Search and Destroy overtime) and, turned on, without bots."""
    with _lock:
        room = _ROOMS.get(_OF.get(aid))
        if room is None or room["master"] != aid:
            return None
        room["pug_rules"] = bool(on)
        if on:
            room["bots"] = 0
            room.pop("kicked_bots", None)
        room["touched"] = time.time()
        return _copy(room)


def set_respawn(aid: int, fixed: bool) -> dict | None:
    """The master's "!respawn fixed" / "!respawn random" (login_flow
    room_respawn_lines): the match respawns each side at its own base, or
    anywhere away from the enemy (the default)."""
    with _lock:
        room = _ROOMS.get(_OF.get(aid))
        if room is None or room["master"] != aid:
            return None
        room["fixed_respawn"] = bool(fixed)
        room["touched"] = time.time()
        return _copy(room)


def set_options(aid: int, **opts) -> dict | None:
    """The room's Options as its settings block says (login_flow
    room_options): fixed_respawn, friendly_fire, and the mode's time limits
    (time_ms; Search and Destroy round_ms, bomb_ms). The master's latest
    Confirm (or !respawn) stands."""
    with _lock:
        room = _ROOMS.get(_OF.get(aid))
        if room is None or room["master"] != aid:
            return None
        for k in ("fixed_respawn", "friendly_fire"):
            if k in opts and opts[k] is not None:
                room[k] = bool(opts[k])
        for k in ("time_ms", "round_ms", "bomb_ms"):       # the mode's own Options (login_flow.room_times)
            room[k] = int(opts[k]) if opts.get(k) else None
        for k in ("max_hp", "protect_ms", "respawn_ms", "regen_pct"):    # Max HP, Respawn Invincibility time,
            # respawn delay, HP regeneration rate x100 (room_options)
            room[k] = int(opts[k]) if opts.get(k) is not None else None
        for k in ("death_delay_ms", "lives", "headshot_only", "skill_limit", "bans"):     # (Nov 26) the Respawn
            # delay penalty, Respawn limit, Head shot only, Skill limitation and the weapon types set Unused
            room[k] = int(opts[k]) if opts.get(k) is not None else None
        for k in ("cap_points", "cap_speed_pct", "scp_round_ms", "stage1_ms", "stage2_ms"):    # (Dec 6) a capture
            # mode's own Options (login_flow._room_dom_values)
            room[k] = int(opts[k]) if opts.get(k) else None
        for k in ("drone_limit", "death_bp_pct", "headshot_bp", "bp_rate_pct", "highlight_off"):   # (Dec 6) the
            # Drone Limit, Death point penalty, Head shot Kill Bonus Point, Battle Points Distribution Ratio, Highlight
            room[k] = int(opts[k]) if opts.get(k) is not None else None
        room["touched"] = time.time()
        return _copy(room)


def invite(rid: int, frm: int, to: int, now: float | None = None) -> None:
    """frm (in room rid) invited to: kept INVITE_SECONDS."""
    now = time.time() if now is None else now
    with _lock:
        for k, (_f, t) in list(_INVITES.items()):
            if now - t > INVITE_SECONDS:
                del _INVITES[k]
        _INVITES[(int(rid), int(to))] = (int(frm), now)


def take_invite(rid: int, to: int, now: float | None = None):
    """The inviter of `to` to room rid, if the invitation still stands
    (used up), else None."""
    now = time.time() if now is None else now
    with _lock:
        got = _INVITES.pop((int(rid), int(to)), None)
    if got is None or now - got[1] > INVITE_SECONDS:
        return None
    return got[0]


# The room's player limit and its spectators (Nov 21,
# 'Custom games'). With PLAYERS_ONLY (login_flow: match
# settings "room_max_players_only", default off) the limit counts EDEN and NAF
# only; a room whose teams are full still takes a joiner as a spectator while
# a spectator place is free (SPECTATORS_ON), and a spectator can't go back
# onto a team that is full.
PLAYERS_ONLY = lambda: False         # noqa: E731  (login_flow sets these)
SPECTATORS_ON = lambda: False        # noqa: E731


def _playing(room: dict) -> int:
    return sum(1 for m in room["members"] if room["teams"].get(m) != TEAM_SPECTATOR)


def _full(room: dict) -> bool:
    """No place for one more member (see PLAYERS_ONLY)."""
    if not _players_only():
        return len(room["members"]) >= room["max"]
    if _playing(room) < room["max"]:
        return False
    return not (_spectators_on() and len(spectators(room)) < MAX_SPECTATORS)


def _players_only() -> bool:
    try:
        return bool(PLAYERS_ONLY())
    except Exception:
        return False


def _spectators_on() -> bool:
    try:
        return bool(SPECTATORS_ON())
    except Exception:
        return False


def join(aid: int, rid: int, password: str = "", friend_of_master=lambda master: False,
         invited: bool = False):
    """Put aid in room rid. Returns (room, "") or (None, why): "gone",
    "full", "password", "closed" (friends / invited only). An invited
    player needs no password and gets into a friends / invited-only room."""
    with _lock:
        room = _ROOMS.get(rid)
        if room is None:
            return None, "gone"
        if aid in room["members"]:
            return _copy(room), ""
        if not invited and (room.get("kicked") or {}).get(aid, 0.0) > time.time():
            return None, "closed"                     # kicked from it a moment ago
        if _full(room):
            return None, "full"
        if not invited and room["password"] and (password or "") != room["password"]:
            return None, "password"
        if (not invited and room["sub_type"] in (SUB_FRIENDS, SUB_INVITED)
                and not friend_of_master(room["master"])):
            return None, "closed"
    leave(aid)
    with _lock:
        room = _ROOMS.get(rid)
        if room is None:
            return None, "gone"
        if _full(room):
            return None, "full"
        eden = sum(1 for m in room["members"] if room["teams"].get(m) == TEAM_EDEN)
        naf = sum(1 for m in room["members"] if room["teams"].get(m) == TEAM_NAF)    # (spectators on neither)
        if _players_only() and _playing(room) >= room["max"]:
            room["teams"][aid] = TEAM_SPECTATOR          # the teams are full: a spectator's place (_full let them in)
        else:
            room["teams"][aid] = TEAM_NAF if eden > naf else TEAM_EDEN
        room["members"].append(aid)
        room["touched"] = time.time()
        _OF[aid] = rid
        return _copy(room), ""


def join_spectator(aid: int, rid: int):
    """Put aid in room rid on a spectator place (Dec 1: watching a PUG, login_flow watch_lines), whatever its
    password or kind and however full its teams. Returns the room, or None (gone, or its MAX_SPECTATORS places are
    taken)."""
    with _lock:
        room = _ROOMS.get(rid)
        if room is None:
            return None
        if aid in room["members"]:
            if room["teams"].get(aid) == TEAM_SPECTATOR:
                return _copy(room)
            return None                                    # a player of it: not a spectator
        if len(spectators(room)) >= MAX_SPECTATORS:
            return None
    leave(aid)
    with _lock:
        room = _ROOMS.get(rid)
        if room is None or len(spectators(room)) >= MAX_SPECTATORS:
            return None
        room["teams"][aid] = TEAM_SPECTATOR
        room["members"].append(aid)
        room["touched"] = time.time()
        _OF[aid] = rid
        return _copy(room)


def leave(aid: int):
    """Take aid out of their room. Returns (the room as it was left, the
    new master or None, closed): an empty room is closed."""
    with _lock:
        rid = _OF.pop(aid, None)
        room = _ROOMS.get(rid)
        if room is None:
            return None, None, False
        room["members"] = [m for m in room["members"] if m != aid]
        room["teams"].pop(aid, None)
        room["ready"] = [m for m in room["ready"] if m != aid]
        new_master = None
        if not room["members"]:
            _ROOMS.pop(rid, None)
            return _copy(room), None, True
        if room["master"] == aid:
            room["master"] = new_master = room["members"][0]
            room["ready"] = [m for m in room["ready"] if m != new_master]
        return _copy(room), new_master, False


# Spectators (Nov 15: the 2019 open beta's spectator view for custom
# games): the room screen has four spectator places (custom_room_view
# slot_spectator0-3, TeamID_Spectator = gamemode_common.lua
# E_TEAM_ID_SPECTATOR 5; its OnClickMoveSpectate sends the ordinary team
# change with team 5, exe 0x140173b70). Taken only where the caller allows
# it (login_flow: match_settings "room_spectators").
TEAM_SPECTATOR = 5
MAX_SPECTATORS = 4


def spectators(room: dict) -> list:
    return [m for m in room.get("members") or [] if room["teams"].get(m) == TEAM_SPECTATOR]


def set_team(aid: int, team: int, allow_spectators: bool = False) -> dict | None:
    with _lock:
        room = _ROOMS.get(_OF.get(aid))
        if room is None:
            return None
        if team == TEAM_SPECTATOR and allow_spectators:
            if room["teams"].get(aid) != TEAM_SPECTATOR and len(spectators(room)) >= MAX_SPECTATORS:
                return None
        elif team not in (TEAM_EDEN, TEAM_NAF):
            return None
        elif (_players_only() and room["teams"].get(aid) == TEAM_SPECTATOR
              and _playing(room) >= room["max"]):
            return None                                   # the teams are full: stays a spectator
        room["teams"][aid] = team
        return _copy(room)


def swap_teams(aid: int) -> dict | None:
    """The master's "Replace all" (39 01): everyone on EDEN goes to NAF and the other way round; spectators stay."""
    with _lock:
        room = _ROOMS.get(_OF.get(aid))
        if room is None or room["master"] != aid:
            return None
        other = {TEAM_EDEN: TEAM_NAF, TEAM_NAF: TEAM_EDEN}
        room["teams"] = {m: other.get(t, t) for m, t in room["teams"].items()}
        room["touched"] = time.time()
        return _copy(room)


def set_ready(aid: int, ready: bool) -> dict | None:
    with _lock:
        room = _ROOMS.get(_OF.get(aid))
        if room is None:
            return None
        room["ready"] = [m for m in room["ready"] if m != aid] + ([aid] if ready else [])
        return _copy(room)


def set_status(rid: int, status: int) -> None:
    with _lock:
        room = _ROOMS.get(rid)
        if room is not None:
            room["status"] = status
            room["touched"] = time.time()


def back_from_match(rid: int) -> dict | None:
    """The room's match is over and its players come back to it (a player, the owner's pick): waiting again, nobody ready, and when that
    happened ("back_at", for the players still on the results screen)."""
    with _lock:
        room = _ROOMS.get(rid)
        if room is None:
            return None
        if room["status"] != STATUS_WAITING:
            room["status"] = STATUS_WAITING
            room["ready"] = []
            room["back_at"] = time.time()
        room["touched"] = time.time()
        return _copy(room)


def team_of(aid: int):
    with _lock:
        room = _ROOMS.get(_OF.get(aid))
        return None if room is None else room["teams"].get(aid)


def state_of(room: dict, aid: int, master_bit: bool = True) -> int:
    """The user state byte (3c / 3d): bit 0 ready. Bit 1 went to the room
    master, but the official servers set it for players in a match (1,920
    recordings: 3,658 in-match 3c 02 with 3, the game's PlayerStatus_Playing):
    the game draws its gamepad icon for it, so the master looked like they
    were in a match already (Nov 9). master_bit=False leaves it
    out; the master is named by RoomMaster 38 either way."""
    master = STATE_MASTER if master_bit and room["master"] == aid else 0
    return master | (STATE_READY if aid in room["ready"] else 0)


def rooms(alive=lambda aid: True, now: float | None = None) -> list:
    """Every open room, newest first. Members without a lobby connection
    (alive(aid) false) are dropped, and rooms left empty are closed."""
    now = time.time() if now is None else now
    with _lock:
        gone = [a for a in list(_OF) if not alive(a)]
    for a in gone:
        leave(a)
    with _lock:
        for rid, room in list(_ROOMS.items()):
            if now - room.get("touched", now) > STALE_SECONDS and room["status"] != STATUS_WAITING:
                for m in room["members"]:
                    _OF.pop(m, None)
                _ROOMS.pop(rid, None)
        return [_copy(r) for r in sorted(_ROOMS.values(), key=lambda r: -r["id"])]


def reset() -> None:
    with _lock:
        _ROOMS.clear()
        _OF.clear()
        _KEPT["next"][0] = FIRST_ROOM_ID


# ---------------------------------------------------------------- messages
def list_record(room: dict) -> bytes:
    return (struct.pack("<IBBII", room["id"], room["mode"] & 0xFF, room["status"], ROOM_KEY,
                        room["sub_type"])
            + wstr8(room["name"])
            + struct.pack("<IBBIBQI", room["map"], min(len(room["members"]), 255), room["max"],
                          room["score"], 1 if room["password"] else 0, room["created"], 0))


def room_list_msg(room_list) -> bytes:
    return b"\x37" + b"".join(list_record(r) for r in room_list)


def invite_msg(rid: int, frm: int, name: str) -> bytes:
    """InviteChannelRoom 73 00 to the invited player: the popup."""
    return b"\x73\x00" + struct.pack("<II", int(rid), int(frm)) + wstr8(name, 16)


# The room's password goes back to its master only. The game keeps it in its
# room info (+0x1de, 12 characters: EnterRoom 31 and the 39 answer write it,
# 0x14026d0db / 0x14026cc83) and sends it again with every Settings Confirm
# (0x140177334). Sent back empty, the master's next Confirm sent an empty
# password and the room lost it (Nov 9).
PASSWORD_CHARS = 12


MODE_HOOK: list = [None]           # (snd.wire_mode, set by login_flow) the mode a room's players are told


def _mode(room: dict) -> int:
    return int(MODE_HOOK[0](room["mode"]) if MODE_HOOK[0] is not None else room["mode"]) & 0xFF


BLOCK_HOOK: list = [None]          # (login_flow._room_block_out) the settings block in the shape of the room's mode


def _block(room: dict) -> bytes:
    block = bytes(room.get("settings") or b"")
    return BLOCK_HOOK[0](block, room.get("mode")) if BLOCK_HOOK[0] is not None else block


# EnterRoom's status byte goes to the player's state (user info +0x184,
# 0x14026d1b4), which the room view reads to show a player who isn't the
# master Ready instead of Start (0x1401758f0, AsFunSwapStartReady: Ready
# only when it is 1, the list's ROOMSTAT_READY, or 14-16 after a match).
# Ours sent 0, so everyone in a room had a Start button (Nov 11). The room's own status now.
def enter_room_msg(room: dict, master: bool = False, status: bool = True) -> bytes:
    pw = (room.get("password") or "") if master else ""
    st = int(room.get("status") or STATUS_WAITING) & 0xFF if status else 0
    return (b"\x31" + struct.pack("<IB", room["id"], _mode(room)) + wstr8(room["name"])
            + struct.pack("<IBBI", room["map"], st, room["max"], room["score"]) + wstr8(pw, PASSWORD_CHARS)
            + struct.pack("<I", room["sub_type"]) + _block(room))


def setting_msg(room: dict, master: bool = False) -> bytes:
    """The room's settings as the answer to Settings Confirm (39; the game's
    reader 0x14026CA70): u8 0, wstr8 name, u8 mode, u32 map, u8 max players,
    u32 score, u8 locked, wstr8 password, u32 who may join, settings."""
    pw = (room.get("password") or "") if master else ""
    return (b"\x39\x00" + wstr8(room["name"])
            + struct.pack("<BIBI", _mode(room), room["map"], room["max"], room["score"])
            + bytes([1 if room.get("password") else 0]) + wstr8(pw, PASSWORD_CHARS)
            + struct.pack("<I", room["sub_type"]) + _block(room))


def remove_user_msg(name: str) -> bytes:
    return b"\x34" + wstr8(name, 16)


def master_msg(name: str) -> bytes:
    return b"\x38" + wstr8(name, 16)


def team_msg(name: str, team: int) -> bytes:
    return b"\x3c\x00" + bytes([team & 0xFF]) + wstr8(name, 16)


def state_msg(pairs) -> bytes:
    """pairs: (name, state) for each user whose state changed."""
    return b"\x3c\x01" + b"".join(bytes([s & 0xFF]) + wstr8(n, 16) for n, s in pairs)
