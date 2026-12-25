# SPDX-License-Identifier: AGPL-3.0-only
"""Capture the Flag (mode 53, gamemode_ctf.lua / gamemode_ctf.trg).

Traced from a player's 7 CTF replays (Mart, Station, Cruise, Gas Station):

  flags        two tactical weapons lying in the field: NAF's flag item 211
               (carried in weapon slot 11) at the map's naf_flag trigger,
               EDEN's flag item 212 (slot 10) at edn_flag. AddFieldObject b1:
                 u8 0, u16 item, u16 0xFFFF, 8 x 0, u8 0, u32 object,
                 3 x i16 position, 3 x i16 rotation (y = trigger yaw),
                 ff7f 0000 ff7f, u32 who dropped it (0 at home), 9 x 0,
                 u32 2, u32 0xFFFFFFFF, 6 x 0
  take         an enemy picks it up (client GetFieldObject b3 <object>):
               AddPlayerWeapon b5 (flag into its slot), from home also
               ActTrigger 98 flag_taken_<taker's team>_send, then
               PickupFieldObject b4 <entity> <object>
  carrier dies the flag drops where the carrier died (b1, owner = carrier)
  recover      its own team touches a dropped flag: b5, the flag back at home
               (b1, new object), 98 trigger_recove_<flag's team>_send, b4
  capture      a carrier of the enemy flag stands in its own goal
               (t_goal_naf / t_goal_ede, around its own flag) while its own
               flag is at home: the enemy flag back home (b1), UpdateTeamScore
               3e, 98 trigger_goalin_<team>_send
  match        first to 5 captures or 10 minutes; kills give no team score;
               respawn 7 s; no kill drops in the replays

98 bodies: u32 0, then the trigger object's state (38 bytes): its 8-byte
id, u8 6, 6 x u32 0, u32 1 (enabled), u8 0.
"""
from __future__ import annotations

import json as _json
import math
import os as _os
import struct
import time

from . import matchstate

MODE = 53
WIN_SCORE = 5
FLAG_ITEM = {0: 211, 1: 212}          # NAF flag, EDEN flag
FLAG_SLOT = {0: 11, 1: 10}
FLAG_TRIGGER = {0: "naf_flag", 1: "edn_flag"}
GOAL = {0: "t_goal_naf", 1: "t_goal_ede"}
TEAM_NAME = {0: "naf", 1: "eden"}
TRIGGER_IDS = {"naf_flag": bytes.fromhex("0060004b41164083"),
               "edn_flag": bytes.fromhex("0060004b41360381"),
               "t_goal_naf": bytes.fromhex("05d0900be018e4a4"),
               "t_goal_ede": bytes.fromhex("c440900be018e4a4")}
FLAG_TEMPLATE = bytes.fromhex(
    "b100d400ffff00000000000000000035050000daf82c0156f50000ff1f0000ff7f0000ff7f"
    "000000000000000000000000000002000000ffffffff000000000000")

S: dict = matchstate.__dict__.setdefault("CTF_STATE", {"phase": "off"})

try:
    with open(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "ctf_maps.json"),
              encoding="utf-8") as _fh:
        CTF_MAPS = _json.load(_fh).get("maps", {})
except (OSError, ValueError):
    CTF_MAPS = {}

LOG_PATH: str | None = None


def _serial(fn):
    """Run a flag rule under the match's own lock (bots._STATE["lock"], the
    one a death already holds when its hooks run). Nov 6, (players): a carrier's death was
    handled by two threads at once, both found the flag carried and both
    dropped it, with two object ids at one spot. The game showed the first,
    the server knew only the second, so touching the flag did nothing: it
    could neither be picked up again nor returned."""
    import functools

    @functools.wraps(fn)
    def run(*args, **kwargs):
        from . import bots
        with bots._STATE["lock"]:
            return fn(*args, **kwargs)
    return run


NOTE_HOOK = None    # (Dec 12, a player, Mart 'couldn't take the flag') login_flow: every note into the event log too, so a
                    # regional server's takes, drops, captures and bot pickups come out in an export, not only a player's


def note(text: str) -> None:
    if NOTE_HOOK is not None:
        try:
            NOTE_HOOK(text)
        except Exception:
            pass
    if not LOG_PATH:
        return
    try:
        from . import snd
        snd.append(LOG_PATH, time.strftime("%H:%M:%S ") + "[ctf] " + text + "\n")
    except OSError:
        pass


# (Nov 22) the pickups a real player asks for, and why one was refused, as
# events (login_flow sets the hook: _log_event "ctf_pickup", map added): the regional servers' notes aren't exported,
# and three refusals said nothing at all (an old flag object, a flag being carried, dropped under a second ago)
EVENT_HOOK = None


def _player_event(entity: int, outcome: str, **kw) -> None:
    from . import bots
    if EVENT_HOOK is None or entity not in bots._PLAYERS:
        return
    try:
        EVENT_HOOK(entity=entity, outcome=outcome, **kw)
    except Exception:
        pass


def _retire(f: dict, team: int) -> None:
    """remember the flag's object as an old one before it gets a new one"""
    if f.get("obj"):
        past = S.setdefault("past_objs", {})
        past[f["obj"]] = team
        if len(past) > 64:
            past.pop(next(iter(past)))


def carries(entity: int) -> bool:
    """True while this entity carries a flag (checked before its death drops anything)."""
    if not active():
        return False
    return any(f.get("state") == "carried" and f.get("carrier") == entity for f in S.get("flags", {}).values())


def has_map(map_id) -> bool:
    return len(CTF_MAPS.get(str(map_id), {}).get("objects", {})) == 4


# (part of the Revival server, not of this one)
def creator_entry(_doc, _spawns):
    return None


def set_creator(_entry) -> None:
    pass


def _obj(name: str, map_id=None) -> dict:
    return CTF_MAPS.get(str(S.get("map") if map_id is None else map_id), {}).get("objects", {}).get(name, {})


def active() -> bool:
    return S.get("phase", "off") == "live"


def _clear_focus() -> None:
    """Take back the goal focus given to carrier bots (_carrier_focus)."""
    try:
        from . import bots
        for ent in list(S.get("focus_set") or ()) + list((S.get("roles") or {}).keys()):
            b = bots._STATE.get("bots", {}).get(ent)
            if b is not None:
                b.pop("focus", None)
                b.pop("focus_radius", None)
    except Exception:
        pass


def reset() -> None:
    _clear_focus()
    S.clear()
    S["phase"] = "off"
    try:
        from . import bots
        bots._STATE["objectives"] = {}       # (_bot_objectives sets them again every tick of a match)
    except Exception:
        pass


def scores() -> dict:
    return S.get("score", {0: 0, 1: 0})


def reached() -> bool:
    return max(scores().values(), default=0) >= S.get("win", WIN_SCORE)


# ---------------------------------------------------------------------------
# messages

def _i16(v: float) -> int:
    return max(-32768, min(32767, int(round(v))))


def flag_msg(team: int, obj: int, pos, owner: int = 0, opening: bool = False) -> bytes:
    b = bytearray(FLAG_TEMPLATE)
    struct.pack_into("<H", b, 2, FLAG_ITEM[team])
    struct.pack_into("<I", b, 15, obj)
    struct.pack_into("<3h", b, 19, *(_i16(v) for v in pos))
    yaw = _obj(FLAG_TRIGGER[team]).get("yaw", 0.0)
    # the replays: yaw 45 -> 0x1fff
    struct.pack_into("<3h", b, 25, 0, max(-32768, min(32767, int(yaw / 360.0 * 65536.0 - 0.5)))
                     if yaw else 0, 0)
    struct.pack_into("<I", b, 37, owner)
    if opening:
        b[OPENING_BYTE] = 1
    return bytes(b)


# The flags of a match start or a join (Nov 9: a yellow "Move"
# marker over both flags at home on Mart, from the start). The official
# server sent them in ONE b1 holding both flags (129 bytes, 64 per flag), and
# the byte after the u32 0xFFFFFFFF was 1 in every one of them (97 home and 2
# dropped flags in the CTF recordings' openings, 32 more in match restarts);
# the single b1s of a drop, return or capture have 0 (1,668). Ours sent two
# single b1s with 0 at the start. The "Move" marker is the map's home icon
# (hud_naf / hud_eden, SetIconTypeObject), which gamemode_ctf.lua hides while
# lua_call_is_trigger_inside_field_object finds the flag in its home trigger.
OPENING_BYTE = 59


def opening_msg(msgs: list) -> list:
    """Flag b1s as the official opening sent them: one b1, every flag in it."""
    msgs = [m for m in msgs if m[:1] == b"\xb1"]
    return [b"\xb1" + b"".join(m[1:] for m in msgs)] if msgs else []


def give_msg(entity: int, team: int) -> bytes:
    """AddPlayerWeapon b5: u32 entity, u8 slot, u16 item, u16 0xFFFF, 11 x 0, 01 00."""
    return (b"\xb5" + struct.pack("<IBHH", entity, FLAG_SLOT[team], FLAG_ITEM[team], 0xFFFF)
            + bytes(11) + b"\x01\x00")


def trigger_msg(name: str, obj_name: str) -> bytes:
    n = name.encode("latin1")
    state = TRIGGER_IDS[obj_name] + b"\x06" + bytes(24) + struct.pack("<I", 1) + b"\x00"
    return b"\x98" + bytes([len(n)]) + n + bytes(4) + state


def team_score_msg() -> bytes:
    sc = scores()
    return b"\x3e\x01\x00\x26\x00" + struct.pack("<II", sc.get(0, 0), sc.get(1, 0)) + bytes(12)


def _new_object() -> int:
    from . import bots
    return bots.next_id()       # one counter with the characters (bots.next_id)


def _home(team: int) -> list:
    return list(_obj(FLAG_TRIGGER[team]).get("pos") or [0, 0, 0])


def _to_home(team: int, opening: bool = False) -> bytes:
    f = S["flags"][team]
    _retire(f, team)
    f.update(obj=_new_object(), state="home", carrier=None, pos=_home(team))
    return flag_msg(team, f["obj"], f["pos"], opening=opening)


# ---------------------------------------------------------------------------
# match flow

def start_match(map_id: int, win: int = WIN_SCORE) -> list[bytes]:
    _clear_focus()
    S.clear()
    S.update(phase="live", map=int(map_id), win=win, score={0: 0, 1: 0},
             flags={0: {}, 1: {}})
    note(f"match start on {map_id}, first to {win}")
    # official: EDEN's flag first (the lower object id), then NAF's
    eden = _to_home(1, opening=True)
    return opening_msg([eden, _to_home(0, opening=True)])


def join_state() -> list[bytes]:
    """The flags as they are now, for a player joining the match."""
    lying, carried = [], []
    for team, f in sorted(S.get("flags", {}).items(), reverse=True):     # EDEN's first, as official
        if f.get("state") in ("home", "dropped"):
            lying.append(flag_msg(team, f["obj"], _flag_pos(f) or f["pos"], f.get("owner", 0), opening=True))
        elif f.get("state") == "carried" and f.get("carrier"):
            carried.append(give_msg(f["carrier"], team))
    return opening_msg(lying) + carried + [team_score_msg()]


def _team_of(entity: int) -> int:
    from . import bots
    if entity in bots._PLAYERS:
        return bots._PLAYERS[entity].get("team", 1)
    return bots._STATE.get("bots", {}).get(entity, {}).get("team", 1)


PICKUP_RANGE = 400.0      # cm, across the ground
PICKUP_HEIGHT = 300.0


def _gap(entity: int, pos) -> dict:
    """how far the player stood from the flag (cm, across and up), for a refusal's event"""
    from . import bots
    me = bots._PLAYERS.get(entity, {}).get("pos")
    if me is None or pos is None:
        return {}
    return {"across": round(math.hypot(me[0] - pos[0], me[2] - pos[2])), "up": round(me[1] - pos[1])}


def _near(entity: int, pos) -> bool:
    """The client asks for the pickup when its player touches the flag; a
    public server should not take that on trust (a modified client could
    take flags from anywhere). Unknown positions are allowed."""
    from . import bots
    me = bots._PLAYERS.get(entity, {}).get("pos")
    if me is None or pos is None:
        return True
    return (math.hypot(me[0] - pos[0], me[2] - pos[2]) <= PICKUP_RANGE
            and abs(me[1] - pos[1]) <= PICKUP_HEIGHT)


@_serial
def on_pickup(entity: int, payload: bytes) -> list[bytes]:
    """Client GetFieldObject b3 <u32 object> on a flag."""
    if not active() or len(payload) < 5:
        return []
    obj = struct.unpack_from("<I", payload, 1)[0]
    flag_team = next((t for t, f in S["flags"].items() if f.get("obj") == obj
                      and f.get("state") in ("home", "dropped")), None)
    if flag_team is None:
        # not a flag lying anywhere: a weapon's object (most), or a flag's that is carried now or was replaced
        held = next((t for t, f in S["flags"].items() if f.get("obj") == obj), None)
        old = S.get("past_objs", {}).get(obj)
        if held is not None or old is not None:
            why = "carried" if held is not None else "old_object"
            t_ = held if held is not None else old
            note(f"{entity:#x} pickup of flag {t_} ignored: {why.replace('_', ' ')} {obj:#x}"
                 + (f" (it is {S['flags'][t_].get('state')} as {S['flags'][t_].get('obj'):#x})" if why == "old_object" else ""))
            _player_event(entity, why, flag=t_, state=S["flags"][t_].get("state"))
        return []
    f = S["flags"][flag_team]
    if time.monotonic() - S.get("dropped_at", {}).get(flag_team, -1e9) < DROP_PICKUP_LOCK:
        note(f"{entity:#x} pickup of flag {flag_team} ignored: dropped under {DROP_PICKUP_LOCK:g} s ago")
        _player_event(entity, "just_dropped", flag=flag_team, state=f.get("state"))
        return []           # just dropped by its carrier
    where = _flag_pos(f)
    # where it rides now, or where it fell (in case a game leaves it there)
    if not ((where is not None and _near(entity, where))
            or (f.get("train") and _near(entity, f.get("pos")))):
        note(f"{entity:#x} pickup of flag {flag_team} refused: too far away"
             + (" (on a train)" if f.get("train") else ""))
        _player_event(entity, "far", flag=flag_team, state=f.get("state"), **_gap(entity, where))
        return []
    f.pop("train", None)
    team = _team_of(entity)
    if team != flag_team:
        was_home = f["state"] == "home"
        f.update(state="carried", carrier=entity)
        note(f"{entity:#x} (team {team}) takes flag {flag_team}{' from home' if was_home else ''}")
        _player_event(entity, "take", flag=flag_team, state="home" if was_home else "dropped")
        out = [give_msg(entity, flag_team)]
        if was_home:
            # official (80 of 84): b5, the taker's +50, their ContributionPoint,
            # the flag_taken event
            mine, first, _ = _reward_parts(entity, REWARD_TAKE, FLAG_POINTS)
            out += mine + first
            out.append(trigger_msg(f"flag_taken_{TEAM_NAME[team]}_send", FLAG_TRIGGER[flag_team]))
            # ad again, the b4, then d2 for each ad
            return out + _again(first) + [b"\xb4" + struct.pack("<II", entity, obj)] + _event_tail(entity, 2)
        return out + [b"\xb4" + struct.pack("<II", entity, obj)]
    if f["state"] == "dropped":
        note(f"{entity:#x} returns flag {flag_team}")
        _player_event(entity, "return", flag=flag_team, state="dropped")
        # official (73 of 78): b5, the +50, a ContributionPoint, the flag
        # home, the second one with the return counted, the recover event
        mine, first, second = _reward_parts(entity, REWARD_RECOVER, FLAG_POINTS, "recovers")
        return ([give_msg(entity, flag_team)] + mine + _banner(entity, BANNER_RECOVER) + first
                + [_to_home(flag_team)] + second
                + [trigger_msg(f"trigger_recove_{TEAM_NAME[flag_team]}_send", FLAG_TRIGGER[flag_team])]
                + _again(second)                                    # the third ad
                + [b"\xb4" + struct.pack("<II", entity, obj)] + _event_tail(entity, 3))
    return []


def _drop(team: int, pos, owner: int) -> list[bytes]:
    from . import hazards
    f = S["flags"][team]
    _retire(f, team)
    f.update(obj=_new_object(), state="dropped", carrier=None, pos=list(pos), owner=owner, dropped_pos=list(pos))
    f.pop("train", None)
    ride = hazards.train_under(S.get("map"), pos)
    if ride is not None:
        f["train"] = {"i": ride[0], "run": ride[1], "dz": ride[2], "at": time.monotonic()}
    else:
        _bot_drop_settles(f, owner)
    note(f"flag {team} dropped by {owner:#x} at {[int(v) for v in pos]}"
         + (f" on train {ride[0] + 1}" if ride is not None else ""))
    return [flag_msg(team, f["obj"], f["pos"], owner)]


# A flag a bot dropped (Nov 15). Official, every one of 185 dropped flags in 20 CTF recordings: the
# b1 with the carrier as its owner, then 2-10 CE entries over ~0.2-0.6 s
# (the carrier's own game throwing it down from the hands, the server
# passing its reports on), the last one at rest, upright (rotation 0, yaw,
# 0) at about the b1's height. A bot has no game to throw it, so the flag
# stayed held in the air where its hands had been, and a bot taking it
# later never showed it. The server lays it down as it does a bot's gun
# (bots.drop_rest_msg at bots.DROP_SETTLE), on the floor under the bot
# when it died off the ground. "ctf_bot_drop_settle"
FLAG_SETTLE_DEPTH = 1200.0      # cm under a dead carrier looked at for the floor
# A bot carrier that died with its feet a little UNDER the floor (Nov 21,
# a player 'Flag can't be picked nor returned', Cruise: the bot's
# last state (1273, -19, 305), the deck there at 0 in the sight grid and in
# a player's own states) left the flag 19 cm under the deck, and a player, walking
# round it 27-40 cm away on the deck for two seconds, never got it (their game
# sent no GetFieldObject b3). Official, 64 dropped flags picked up in the CTF
# recordings: 44 lay within 2 cm of the picker's own height. Match setting
# "ctf_drop_raise_cm" (default 0 = as before): a bot's drop that far or less
# under the floor is laid on the floor. The sight grid's floor is a voxel top
# (12.5 cm voxels) and often one voxel over the real floor (players' own
# heights in the log: Cruise 2,145 states 12.5 cm under the grid's
# floor, 1,399 level with it), so a drop less than a voxel under it is left
# as it is: that is a bot standing on the floor.
FLAG_SCAN_ABOVE = 20.0          # cm over the carrier's feet the floor search starts
FLAG_GRID_SLACK = 12.5          # cm the grid's floor may sit over the real one


def _drop_raise_cm() -> float:
    try:
        from . import login_flow
        return max(0.0, min(100.0, float(login_flow.match_settings().get("ctf_drop_raise_cm", 0) or 0)))
    except Exception:
        return 0.0


# (Dec 16, two players, their Flag.mp4: the pick-up / return bar kept restarting where the
# flag lay inside the dead carrier's body; with no gun on it, the body alone still did) a dead bot's
# flag settles beside the body: FLAG_BESIDE_CM across, the first of eight directions (from behind where the bot faced)
# with a clear line from the body and a floor within FLAG_BESIDE_FLOOR_CM of the body's; none = where it fell.
# Match setting "ctf_flag_beside_body" (on by default).
FLAG_BESIDE_CM = 90.0
FLAG_BESIDE_FLOOR_CM = 40.0


def _beside_body(g, x: float, y: float, z: float, owner: int):
    from . import bots
    try:
        from . import login_flow
        if not login_flow.match_settings().get("ctf_flag_beside_body", True):
            return x, z
    except Exception:
        pass
    try:
        here = g.floor_below(x, y + FLAG_SCAN_ABOVE, z, FLAG_SETTLE_DEPTH)
        if here is None:
            return x, z
        yaw = int((bots._STATE.get("bots", {}).get(owner) or {}).get("yaw") or 0) & 0xFFFF
        a0 = yaw / 65536.0 * 2 * math.pi + math.pi          # behind where it faced first
        for k in range(8):
            a = a0 + k * math.pi / 4
            nx, nz = x + math.sin(a) * FLAG_BESIDE_CM, z + math.cos(a) * FLAG_BESIDE_CM
            fl = g.floor_below(nx, here + FLAG_BESIDE_FLOOR_CM, nz, 2 * FLAG_BESIDE_FLOOR_CM)
            if fl is None or abs(fl - here) > FLAG_BESIDE_FLOOR_CM:
                continue
            if not g.clear((x, here + 50.0, z), (nx, fl + 50.0, nz), 0.0, 0.0):
                continue
            return nx, nz
    except Exception:
        pass
    return x, z


# (Dec 16: the return bar restarting) The flag's last resting CE went out 1.5 s after the drop (bots.DROP_SETTLE,
# a bot's gun's timing), when a player who ran to it had their bar half full. Official, every dropped flag's CE entries
# came within 0.05-0.6 s of its b1 (notes/ctf_return.txt; 185 drops in Nov 15's count: ~0.2-0.6 s) and none later.
# Match setting "ctf_flag_settle_official" (on by default): FLAG_SETTLE_DELAYS, done by 0.6 s; false = as before.
FLAG_SETTLE_DELAYS = (0.15, 0.35, 0.6)


def _flag_settle_delays() -> tuple:
    from . import bots
    try:
        from . import login_flow
        if login_flow.match_settings().get("ctf_flag_settle_official", True) is False:
            return tuple(bots.DROP_SETTLE)
    except Exception:
        pass
    return FLAG_SETTLE_DELAYS


# Where a player's dropped flag really lies (Dec 17, Cruise). A player carrier's game throws the flag down and reports where it goes (object entries in its 0x84,
# passed on as CE); the server kept the spot of the drop's b1 (where the carrier was), and the assist that picks it up
# for a game that never asks (ctf_server_pickup, ASSIST_RANGE 70 cm) went by that spot. Official, 122 dropped flags in
# the CTF recordings: the reports left them a median 56-82 cm from the b1 (Cruise 82, p90 143, up to 2.1 m), height
# -12 cm p10 (notes/flag_rest.txt): standing on the flag, a player was often out of the assist's reach, and in it only
# where nothing lay. Match setting "ctf_flag_follow_reports" (on by default): a dropped flag's spot follows those
# reports, within FLAG_REPORT_RANGE of its drop. False = as before.
FLAG_REPORT_RANGE = 600.0


# The points' tail of a flag event (Dec 18; the 100% page's CTF gaps against the recordings). Official, every
# flag event in the 15 CTF recordings (scripts/ctf_after.py, the server's messages from the event's first one, 60 ms):
#   take    b5 (cd) ad 98 ad b4 d2 d2              (91 + 4 of 174 exactly; the rest the same set reordered)
#   return  b5 (cd) ad b1 ad 98 ad b4 d2 d2 d2     (41 + 12 + 6 of 107)
#   capture b1 3e (cd) ad ad 98 d2 d2              (29 + 3 of 58)
# Each ContributionPoint comes once more (the same bytes: the same score, recovers and captures counts), and the
# actor's DronePacket d2 follows, once per ad: the drones the new points made ready light up with the flag event.
# Ours stopped at the event (take b5 cd ad 98 b4, return b5 cd ad b1 ad 98 b4, capture b1 3e cd ad ad 98): a drone the
# +50 / +200 charged lit up only at the next drone tick (periodic_updates' ready_update). Players' events only: the
# bots' takes and returns (_bot_takes, _bot_returns) are unchanged.
# Match setting "ctf_event_drone_packets" (on by default); false = as before.
def _event_tail_on() -> bool:
    try:
        from . import login_flow
        return login_flow.match_settings().get("ctf_event_drone_packets", True) is not False
    except Exception:
        return True


def _event_tail(ent: int, ads: int) -> list[bytes]:
    """The actor's DronePacket d2, once per ContributionPoint of the event (official order: after the b4 / 98)."""
    from . import bots
    return bots.drone_packet(ent) * ads if _event_tail_on() else []


def _again(msgs: list) -> list:
    """The event's ContributionPoint once more (official: the same ad again after the event)."""
    return list(msgs) if _event_tail_on() else []


def _follow_reports_on() -> bool:
    try:
        from . import login_flow
        return login_flow.match_settings().get("ctf_flag_follow_reports", True) is not False
    except Exception:
        return True


def flag_owner_of(obj: int):
    """The entity whose game controls this flag object: its carrier while carried, else the player who dropped it
    (f["owner"]). None when no flag has this object (security audit Dec 24, round 2)."""
    for f in S.get("flags", {}).values():
        if f.get("obj") == obj:
            return f.get("carrier") if f.get("state") == "carried" else f.get("owner")
    return None


def note_object_pos(obj: int, pos, by: int | None = None) -> bool:
    """A game's report of where an object is (login_flow.split_states): a dropped flag's spot follows it. True if it
    was one. `by`: the entity whose game sent it; when given, only the player who dropped the flag (its owner) may
    move it, so another player can't drag a dropped flag with a forged CE (security audit Dec 24, round 2)."""
    if not active() or not S.get("flags"):
        return False
    for f in S["flags"].values():
        if f.get("obj") != obj or f.get("state") != "dropped" or f.get("train"):
            continue
        if not _follow_reports_on():
            return False
        if by is not None and f.get("owner") and int(by) != int(f["owner"]):
            return False            # only the dropper's own game reports where its flag now lies
        try:
            p = [float(v) for v in pos[:3]]
        except (TypeError, ValueError, IndexError):
            return False
        if not all(math.isfinite(v) for v in p):
            return False
        base = f.get("dropped_pos") or f.get("pos")
        if base is not None and math.hypot(p[0] - base[0], p[2] - base[2]) > FLAG_REPORT_RANGE:
            return False
        f["pos"] = p
        return True
    return False


# (B) A bot's flag beside the body on stairs or a slope (the same report: Cruise's flag base, raised on a deck, with
# stairs at its curve). _beside_body moves the flag FLAG_BESIDE_CM across onto a spot whose floor may be up to
# FLAG_BESIDE_FLOOR_CM above or below the body's; the height then came from a floor search starting FLAG_SCAN_ABOVE
# (20 cm) over the BODY's feet. A step higher than that above them was inside the search's first voxel, so the flag
# kept the body's height: buried up to 40 cm in the step, where a game touches nothing (no bar). The flag now takes
# the new spot's own floor: the body's height plus the difference between the two spots' floors (the grid's floor
# sits a voxel over the real one in places; the difference keeps the body's real height under it). Part of
# "ctf_flag_follow_reports" (on).
def _beside_dy(g, x: float, y: float, z: float, nx: float, nz: float) -> float:
    """How much higher the floor is at (nx, nz) than under the body at (x, y, z), or 0.0."""
    try:
        here = g.floor_below(x, y + FLAG_SCAN_ABOVE, z, FLAG_SETTLE_DEPTH)
        if here is None:
            return 0.0
        there = g.floor_below(nx, here + FLAG_BESIDE_FLOOR_CM, nz, 2 * FLAG_BESIDE_FLOOR_CM)
        if there is None or abs(there - here) > FLAG_BESIDE_FLOOR_CM:
            return 0.0
        return float(there - here)
    except Exception:
        return 0.0


def _bot_drop_settles(f: dict, owner: int) -> None:
    from . import bots
    try:
        from . import login_flow
        if not login_flow.match_settings().get("ctf_bot_drop_settle", True):
            return
    except Exception:
        pass
    send = bots._STATE.get("drop_broadcast")
    if not owner or not bots.is_bot(owner) or send is None:
        return
    x, y, z = (float(v) for v in f["pos"][:3])
    g = bots._STATE.get("sight3d")
    if g is not None:
        bx, bz = x, z
        x, z = _beside_body(g, x, y, z, owner)
        if (x, z) != (bx, bz) and _follow_reports_on():
            y += _beside_dy(g, bx, y, bz, x, z)       # (B) the floor of the spot it was moved to
        raise_cm = _drop_raise_cm()
        try:
            floor = g.floor_below(x, y + max(FLAG_SCAN_ABOVE, raise_cm), z, FLAG_SETTLE_DEPTH)
        except Exception:
            floor = None
        if floor is not None and (floor < y or FLAG_GRID_SLACK < floor - y <= raise_cm):
            y = float(floor)
    rest = (x, y, z)
    f["pos"] = list(rest)                      # the pickup checks go by where it lies
    yaw = int((bots._STATE.get("bots", {}).get(owner) or {}).get("yaw") or 0) & 0xFFFF
    obj, now = f["obj"], time.monotonic()
    for delay in _flag_settle_delays():
        def settle(obj=obj, f=f):
            if f.get("obj") == obj and f.get("state") == "dropped":
                send([bots.drop_rest_msg(obj, rest, (0, yaw, 0))])
        with bots._STATE["lock"]:
            bots._STATE["timers"].append((now + delay, settle))


# Station's trains (Oct 31, two players): a flag
# dropped on a running train's roof rides the train in every game, out of the
# station and back with its next run 32 s later, but our pickup check stayed
# at the spot where it fell, so touching it on the train did nothing. Now the
# check follows the train, and a flag still on it once the train has come
# back through the station and left again goes home (the original game left
# it there for good): its object removed (RemoveFieldObject b8, as for mines),
# a new one at home, and the recover event that lights its base again.
TRAIN_GIVE_UP = 75.0          # s; a run every 32 s, 17 s each: two passes


def _flag_pos(f: dict):
    """Where a flag is now (one riding a train moves with it; None while that
    train is off the map)."""
    from . import hazards
    t = f.get("train")
    if t is None or f.get("state") != "dropped":
        return f.get("pos")
    return hazards.riding_pos(S.get("map"), t["i"], t["dz"], f["pos"][0], f["pos"][1])


def _train_returns() -> list[bytes]:
    from . import hazards
    out: list[bytes] = []
    now = time.monotonic()
    for team, f in S.get("flags", {}).items():
        t = f.get("train")
        if t is None or f.get("state") != "dropped":
            continue
        run = hazards.train_run(S.get("map"), t["i"], now)
        if run is not None and run != t["run"]:
            t["back"] = run                    # its next run: the flag is in the station again
        gone = run is None and t.get("back") is not None
        if gone or now - t["at"] > TRAIN_GIVE_UP:
            note(f"flag {team} rode train {t['i'] + 1} away: back home")
            old = f["obj"]
            out += [b"\xb8" + struct.pack("<IBf", old, 0, 10.0), _to_home(team),
                    trigger_msg(f"trigger_recove_{TEAM_NAME[team]}_send", FLAG_TRIGGER[team])]
            f.pop("train", None)
    return out


# Dropping a carried flag (Oct 26): DropItem df <u8 the flag's slot> <u8 n>
# <name> ("naf_flag" from slot 11, "edn_flag" from 10). Official: the flag on
# the ground where the carrier stood, for everyone (b1 with the dropper's
# id), ~20 ms later. Ours didn't answer.
DROP_PICKUP_LOCK = 1.0


@_serial
def on_drop(entity: int, slot: int) -> list[bytes]:
    from . import bots
    if not active():
        return []
    for team, f in S["flags"].items():
        if f.get("state") == "carried" and f.get("carrier") == entity and FLAG_SLOT[team] == slot:
            pos = (bots._PLAYERS.get(entity, {}).get("pos")
                   or bots._STATE.get("bots", {}).get(entity, {}).get("pos") or _home(team))
            S.setdefault("dropped_at", {})[team] = time.monotonic()
            return _drop(team, pos, entity)
    return []


@_serial
def on_death(victim: int, killer: int) -> list[bytes]:
    """A carrier died: the flag drops where it fell (bots.kill_msgs hook)."""
    from . import bots
    if not active():
        return []
    out = []
    for team, f in S["flags"].items():
        if f.get("state") == "carried" and f.get("carrier") == victim:
            pos = (bots._PLAYERS.get(victim, {}).get("pos")
                   or bots._STATE.get("bots", {}).get(victim, {}).get("pos") or _home(team))
            out += _drop(team, pos, victim)
            if killer and killer != victim and _team_of(killer) == team:
                _banner_now(killer, BANNER_KILL_CARRIER)       # official: the banner, then the reward
                out += _reward(killer, REWARD_CARRIER_KILL, FLAG_POINTS)
    return out


# The capturer's reward (Oct 29; ours
# gave only the point). Official, 47 captures in 26 recordings, all the same
# bytes: RewardInfo cd 2b000000 5200 0000 c8000000 + 24 x 00 (kind 43,
# reason 82 = RewardType_FlagTakeover, +200) to the capturer only, with the
# 3e, then their ContributionPoint ad with the score up by 200
# (gamemode_ctf.lua lua_ServerGoalIn: add_contribution_point_by_flag_takeover
# 200 and banner 57, whose sound is interface/ingame/object_taking in
# banner_info.xml; no other message went to the capturer).
REWARD_TAKEOVER = (43, 82)
TAKEOVER_POINTS = 200
# The other flag rewards, each +50 to the player alone (official, the same
# message): 84 taking the enemy flag from its base (90 of 90 with the
# flag_taken event), 83 returning your own flag (56 of 56 with the recover
# event), 85 killing the enemy carrying your flag (53). Ours gave none.
REWARD_TAKE = (43, 84)
REWARD_RECOVER = (43, 83)
REWARD_CARRIER_KILL = (43, 85)
FLAG_POINTS = 50


class ForPlayer(bytes):
    """A message for one player only, kept in its place among the match's
    messages: login_flow._broadcast gives it to that player alone, with
    their DronePoint after the batch, and _push_tcp drops it for anyone
    else.

    Nov 4 (a player):
    the capturer's +200 went out on its own before the capture itself, so
    their game got the reward while it still saw them carrying the flag.
    Europe's log of their Cruise match, every capture: cd c9, then b1 3e ad
    ad 98. Official, all 14 captures the recording player made: b1 3e cd
    ad ad 98, then c9; the take (84) and return (83) rewards likewise come
    right after the flag's AddPlayerWeapon b5, never before it."""

    def __new__(cls, data: bytes, entity: int):
        obj = super().__new__(cls, data)
        obj.only_for = entity
        return obj


def _reward_parts(ent: int, kind_reason, points: int, count: str | None = None):
    """The player's score up by points, then (the "+points" popup as a
    ForPlayer for a real player, or nothing; the new ContributionPoint for
    everyone; with count ("recovers" / "captures"), a second one with that
    count up by one: official, see bots.contribution)."""
    from . import bots
    points = bots.room_points(points)        # a room's Battle Points Distribution Ratio
    with bots._STATE["lock"]:
        st = bots._STATS.setdefault(bots._stat_key(ent), {"kills": 0, "deaths": 0, "score": 0})
        st["score"] = st.get("score", 0) + points
    mine = [ForPlayer(bots.reward_msg(kind_reason, points), ent)] if ent in bots._PLAYERS else []
    first = bots.contribution(ent)
    second: list[bytes] = []
    if count:
        with bots._STATE["lock"]:
            st[count] = st.get(count, 0) + 1
        second = bots.contribution(ent)
    return mine, first, second


def _reward(ent: int, kind_reason, points: int, count: str | None = None) -> list[bytes]:
    """_reward_parts with the popup sent at once through bots._STATE
    "capture_reward_hook" (login_flow), for messages that don't go out
    through login_flow._broadcast (a carrier's death goes out with the
    kill)."""
    from . import bots
    mine, first, second = _reward_parts(ent, kind_reason, points, count)
    hook = bots._STATE.get("capture_reward_hook")
    if hook is not None and mine:
        try:
            hook(ent, bytes(mine[0]))
        except Exception:
            pass
    return first + second


# The capture banner (Nov 8, an official clip: the carrier
# saw their name over "Flag captured!" with an icon, and heard the capture
# sound). gamemode_ctf.lua asks the server for it: lua_ServerGoalIn
# lua_call_request_show_banner(57, owner), lua_RecoverEdenFlag/Naf 56 (the
# returner) and lua_RewardFlagBearerKiller 55 (who killed the enemy
# carrier). banner_info.xml: 57 gfx0001879 "Flag captured!", sound
# interface/ingame/object_taking; 56 gfx0001878 "Flag was restored",
# object_restore; 55 gfx0001877 "Flag carrier eliminated", kill_special;
# each sender 1, shown to that player only. The game shows a banner the
# server asks for through 51 (the HUD's handler 0x140316360): u16 10049, u32
# banner, u32 player id (the AddPlayer id, matched to the character's
# 0xC2C), then ShowBanner 0x140307F00. None of the 1,942 recordings carry
# one (they are from the servers' last years), so the clip's era is the
# only evidence; "ctf_banners" (default off).
BANNER_KILL_CARRIER = 55
BANNER_RECOVER = 56
BANNER_CAPTURE = 57
BANNER_SUBTYPE = 10049
# Nov 8, a player (CTF on Mart, minutes after the
# banners went on everywhere): the capture ended the match for them with
# Victory at 1 - 0. A 51 on the wire is FinishGame (finish_game, the end of
# every match), not the HUD's event 51 above: their game read the banner as
# the end of the match. The wire op that reaches the HUD's event handler
# isn't known, so no banner goes out, whatever "ctf_banners" says, until
# BANNER_OP is set to one tested on a game.
# Nov 8: it is 1f. The match's message switch (0x1403096C8: u8
# op, the jump tables at 0x14030A568 / 0x14030A44C) sends 1f to the match
# object's virtual 0xF8, the handler above (vtable 0x1409DAC30, slot 31);
# 51 goes to virtual 0x118 (FinishGame). In the lobby 1f is the
# GameMessage notice (game_message); in a match it carries the HUD's
# events (u16 6, 10026, 10029, 10049). ShowBanner skips a player id it
# can't find ("ctf_banners").
BANNER_OP = 0x1F


def banner_msg(banner: int, pid: int) -> bytes:
    op = 0x51 if BANNER_OP is None else BANNER_OP
    return bytes([op]) + struct.pack("<HII", BANNER_SUBTYPE, banner, pid & 0xFFFFFFFF)


def _banners_on() -> bool:
    if BANNER_OP is None or BANNER_OP == 0x51:
        return False                # 51 is FinishGame on the wire
    try:
        from . import login_flow
        return bool(login_flow.match_settings().get("ctf_banners", False))
    except Exception:
        return False


def _banner(ent: int, banner: int) -> list[bytes]:
    """The banner for a real player, to them alone (ForPlayer); [] for a bot."""
    from . import bots
    if not _banners_on() or ent not in bots._PLAYERS:
        return []
    pid = bots._pid(ent)
    return [] if pid is None else [ForPlayer(banner_msg(banner, pid), ent)]


def _banner_now(ent: int, banner: int) -> None:
    """_banner sent at once through "capture_reward_hook", for messages that
    don't go out through login_flow._broadcast (a carrier's death)."""
    from . import bots
    hook = bots._STATE.get("capture_reward_hook")
    for m in _banner(ent, banner):
        if hook is not None:
            try:
                hook(ent, bytes(m))
            except Exception:
                pass


def _in_box(name: str, pos) -> bool:
    o = _obj(name)
    if not o or pos is None:
        return False
    cx, cy, cz = o["pos"]
    hx, hy, hz = o["half"]
    dx, dy, dz = pos[0] - cx, pos[1] - cy, pos[2] - cz
    a = math.radians(-o.get("yaw", 0.0))           # the .bsn's turn (scp._inside; Mart's t_goal_ede, 45)
    c, s = math.cos(a), math.sin(a)
    lx, lz = dx * c - dz * s, dx * s + dz * c
    return abs(lx) <= hx + 40 and abs(lz) <= hz + 40 and -hy - 100 <= dy <= hy


@_serial
def tick(players) -> list[bytes]:
    """Captures, and flags of carriers who left the match."""
    from . import bots
    if not active():
        return []
    out: list[bytes] = _train_returns()
    present = {p.entity for p in players}
    out += _bot_takes()
    for flag_team, f in list(S["flags"].items()):
        if f.get("state") != "carried":
            continue
        ent = f["carrier"]
        bot = bots._STATE.get("bots", {}).get(ent)
        if bot is not None and ent not in bots._PLAYERS:
            # a bot carrying (_bot_takes): its own position and life
            p = {"pos": bot.get("pos"), "dead": bot.get("hp", 0) <= 0}
            if p["dead"]:
                out += _drop(flag_team, p.get("pos") or _home(flag_team), ent)
                continue
        else:
            p = bots._PLAYERS.get(ent, {})
            if ent not in present or p.get("dead"):
                out += _drop(flag_team, p.get("pos") or _home(flag_team), ent)
                continue
        team = 1 - flag_team
        if S["flags"][team].get("state") == "home" and _in_box(GOAL[team], p.get("pos")):
            S["score"][team] = S["score"].get(team, 0) + 1
            note(f"{ent:#x} captures for team {team}: {S['score']}")
            # official order: the flag home, the team score, the capturer's
            # reward (to them alone, ForPlayer), their two ContributionPoints,
            # then the goal-in event
            mine, first, second = _reward_parts(ent, REWARD_TAKEOVER, TAKEOVER_POINTS, "captures")
            out += [_to_home(flag_team), team_score_msg()] + mine + first + second + _banner(ent, BANNER_CAPTURE)
            out.append(trigger_msg(f"trigger_goalin_{TEAM_NAME[team]}_send", GOAL[team]))
            out += _event_tail(ent, 2)                               # d2 for each ad
    _bot_objectives()
    out += _bot_returns()
    out += _player_assists()
    return out


# A real player standing on a flag whose game never asks for it (Nov 24, Mart: a bot carrying the NAF flag died by the EDEN stand, the flag lay 19-23 cm over the floor where that player stood,
# 7 cm from it for 4.7 s, and their game sent no GetFieldObject b3; 9 s later a bot took it. Another lay 41 cm over the
# floor. Official: 44 of 64 dropped flags picked up lay within 2 cm of the picker's height: the game gates its touch
# by height, the server's own check does not). Match setting "ctf_server_pickup" (off by default): once a living
# player has stood within ASSIST_RANGE of a lying flag (dropped, or the enemy's at home) for ASSIST_HOLD seconds
# without asking, the server does the pickup as if they had (on_pickup: take or return, the same messages).
ASSIST_RANGE = 70.0       # cm across the ground
ASSIST_HEIGHT = 100.0     # cm up or down
ASSIST_HOLD = 0.5         # s
# (Dec 12, Mart, their videos) 1. The enemy flag's stand stood empty while their game still marked
# the flag "Capture" on it; they walked over the stand for 5 s within about a metre of the pole and was never given it
# (70 cm was too tight for a flag at home: the stand's zone is a few metres wide). A flag at home: ASSIST_HOME_RANGE.
# 2. Their own dropped flag: the game shows a return bar for ~2 s (official returns 2.04 s median) and asks at its end;
# the server's assist took it back at 0.5 s and the bar broke off half way. Returning one's own flag: the assist waits
# ASSIST_RETURN_HOLD, a little longer than the bar, so the game's own request comes first and the assist is only the
# fallback for a game that never asks.
ASSIST_HOME_RANGE = 150.0  # cm across the ground, a flag at home
ASSIST_RETURN_HOLD = 2.4   # s, one's own dropped flag


def _assist_on() -> bool:
    try:
        from . import login_flow
        return bool(login_flow.match_settings().get("ctf_server_pickup", False))
    except Exception:
        return False


def _player_assists(now: float | None = None) -> list[bytes]:
    from . import bots
    if not _assist_on():
        S.pop("assist_hold", None)
        return []
    now = time.monotonic() if now is None else now
    holds = S.setdefault("assist_hold", {})
    carrying = {f.get("carrier") for f in S["flags"].values() if f.get("state") == "carried"}
    seen, todo = set(), []
    with bots._STATE["lock"]:
        players = [(e, dict(p)) for e, p in bots._PLAYERS.items()]
    for flag_team, f in list(S["flags"].items()):
        state = f.get("state")
        if state not in ("dropped", "home") or f.get("train"):
            continue
        if state == "dropped" and now - S.get("dropped_at", {}).get(flag_team, -1e9) < DROP_PICKUP_LOCK:
            continue
        pos = _flag_pos(f) or f.get("pos")
        if pos is None:
            continue
        for ent, p in players:
            me = p.get("pos")
            if me is None or p.get("dead") or ent in carrying or bots.is_bot(ent):
                continue
            own = _team_of(ent) == flag_team
            if state == "home" and own:
                continue                      # their own flag at its stand: nothing to do
            reach = ASSIST_HOME_RANGE if state == "home" else ASSIST_RANGE
            if math.hypot(me[0] - pos[0], me[2] - pos[2]) > reach or abs(me[1] - pos[1]) > ASSIST_HEIGHT:
                continue
            key = (ent, f.get("obj"))
            seen.add(key)
            since = holds.setdefault(key, now)
            if now - since >= (ASSIST_RETURN_HOLD if own else ASSIST_HOLD):
                # (Dec 15: the return bar shows for a quarter second or not at all, the server's
                # return comes on time) where they stood against the flag: their game only touches a flag near their height
                gap = (round(math.hypot(me[0] - pos[0], me[2] - pos[2])), round(me[1] - pos[1]))
                todo.append((ent, flag_team, f.get("obj"), state, gap))
    for key in list(holds):
        if key not in seen:
            holds.pop(key, None)
    out: list[bytes] = []
    for ent, flag_team, obj, state, gap in todo:
        if S["flags"][flag_team].get("obj") != obj or S["flags"][flag_team].get("state") != state:
            continue                          # taken or moved meanwhile
        holds.pop((ent, obj), None)
        note(f"{ent:#x} stood on flag {flag_team} ({state}) without asking, {gap[0]} cm off, {gap[1]:+d} cm up: "
             f"the server picks it up")
        _player_event(ent, "assist", flag=flag_team, state=state, across_cm=gap[0], up_cm=gap[1])
        out += on_pickup(ent, b"\xb3" + struct.pack("<I", obj))
    return out


# Where each team's bots go (Nov 9): they had no objective
# in Capture the Flag and only returned a flag they happened to walk over.
# Now (bots._objective_for, per team): their own flag down somewhere -> most
# routes to it (and they return it, _bot_returns); their flag in an enemy's
# hands -> after the carrier; otherwise -> the enemy's flag and base (bots
# can't carry a flag, but they fight there). "ctf_objectives": false = none.
FLAG_RETURN_BIAS, FLAG_RETURN_RADIUS = 0.9, 150.0
FLAG_CHASE_BIAS, FLAG_CHASE_RADIUS = 0.6, 600.0
FLAG_ATTACK_BIAS, FLAG_ATTACK_RADIUS = 0.5, 900.0


# (Dec 16: returning their own flag after a bot carrier
# died, on every server) While a player stood on their own dropped flag, their team's bots kept coming onto it: the team's
# objective sent 90% of their routes to within 1.5 m of it (FLAG_RETURN_RADIUS), and the bot nearest to it took the
# "touch" role and walked onto the flag itself (TOUCH_RADIUS 60 cm); "ctf_bots_yield" only kept them from returning it.
# A body on the flag breaks the game's bar (the dead carrier's, Dec 16: ctf_flag_beside_body), and a bot standing in
# it did the same, again and again. The official game has no bots: a returning player had the flag to themselves (their
# b3 came 1.4-2.3 s after they reached it, notes/ctf_return.txt). Match setting "ctf_bots_keep_off" (on by default):
# while a living player of the team touches the flag (_player_touching), the team's bots take their next objective
# instead (the enemy's flag or its carrier), no bot of that team is sent onto it, and those within KEEP_OFF_CM drop
# the route they were on. False = as before.
KEEP_OFF_CM = 300.0


def _keep_off_on() -> bool:
    try:
        from . import login_flow
        return login_flow.match_settings().get("ctf_bots_keep_off", True) is not False
    except Exception:
        return True


def _being_returned(team: int, f: dict):
    """The spot of a team's own dropped flag that one of its players is touching now (ctf_bots_keep_off), or None."""
    if f.get("state") != "dropped" or f.get("train") or not _keep_off_on():
        return None
    pos = _flag_pos(f) or f.get("pos")
    if pos is None or _player_touching(team, pos) is None:
        return None
    return pos


def _clear_bots_off(team: int, pos) -> None:
    """The team's bots near a flag a player is returning go elsewhere: their routes there are dropped (once per touch)."""
    from . import bots
    with bots._STATE["lock"]:
        for b in bots._STATE.get("bots", {}).values():
            p = b.get("pos")
            if b.get("team") == team and b.get("hp", 0) > 0 and p is not None \
                    and math.hypot(p[0] - pos[0], p[2] - pos[2]) <= KEEP_OFF_CM:
                b["path"] = []
                b.pop("hold_until", None)


def _bot_objectives() -> None:
    from . import bots
    if not bots._STATE.get("ctf_objectives", True):
        bots._STATE["objectives"] = {}
        return
    want = {}
    kept = S.setdefault("kept_off", set())
    for team in (0, 1):
        own = S.get("flags", {}).get(team) or {}
        returning = _being_returned(team, own)
        if returning is not None:
            if team not in kept:
                kept.add(team)
                _clear_bots_off(team, returning)
        else:
            kept.discard(team)
        if returning is None and own.get("state") == "dropped" and (own.get("pos") is not None or own.get("train")):
            pos = _flag_pos(own) or own.get("pos")
            if pos is not None:
                want[team] = {"pos": list(pos), "bias": FLAG_RETURN_BIAS, "radius": FLAG_RETURN_RADIUS}
                continue
        if own.get("state") == "carried" and own.get("carrier"):
            c = own["carrier"]
            cpos = (bots._PLAYERS.get(c) or {}).get("pos") or (bots._STATE.get("bots", {}).get(c) or {}).get("pos")
            if cpos is not None:
                want[team] = {"pos": list(cpos), "bias": FLAG_CHASE_BIAS, "radius": FLAG_CHASE_RADIUS}
                continue
        want[team] = {"pos": _home(1 - team), "bias": FLAG_ATTACK_BIAS, "radius": FLAG_ATTACK_RADIUS}
    bots._STATE["objectives"] = want
    _carrier_focus()
    try:
        _bot_roles()
    except Exception:
        pass


# Bots with a job of their own (Nov 26, Gas Station). The team objectives
# only steered a share of each bot's routes to a spot within a few metres of the flag or its carrier, so a team
# chased the carrier slowly and stood round a flag without anyone stepping on it. Now, each tick, per team:
# the CHASERS bots nearest to whoever carries the team's flag go after the carrier on every route; the bot
# nearest to a flag it should touch (the enemy's to take, its own dropped one to return), within TAKER_RANGE,
# goes onto it. "ctf_bot_roles": false = as before.
CHASERS = 3
CHASE_FOCUS_RADIUS = 400.0
TAKER_RANGE = 3000.0
TOUCH_RADIUS = 60.0


def _roles_on() -> bool:
    try:
        from . import login_flow
        return bool(login_flow.match_settings().get("ctf_bot_roles", True))
    except Exception:
        return False


def _set_focus(b: dict, pos, radius: float) -> None:
    old = b.get("focus")
    if old is None or math.hypot(old[0] - pos[0], old[2] - pos[2]) > 500.0 or b.get("focus_radius") != radius:
        b["path"] = []                          # a new route now (and again when the target moved on)
    b["focus"] = list(pos)
    b["focus_radius"] = radius


def _bot_roles() -> None:
    from . import bots
    roles = S.setdefault("roles", {})
    want = {}
    if _roles_on():
        carriers = set(S.get("focus_set") or ())
        living = {ent: b for ent, b in bots._STATE.get("bots", {}).items()
                  if b.get("hp", 0) > 0 and b.get("pos") is not None and ent not in carriers}
        for team in (0, 1):
            mine = {e: b for e, b in living.items() if b.get("team") == team}
            own = S.get("flags", {}).get(team) or {}
            if own.get("state") == "carried" and own.get("carrier"):
                c = own["carrier"]
                cpos = (bots._PLAYERS.get(c) or {}).get("pos") or (bots._STATE.get("bots", {}).get(c) or {}).get("pos")
                if cpos is not None:
                    near = sorted(mine, key=lambda e: math.dist(mine[e]["pos"], cpos))[:CHASERS]
                    for e in near:
                        want[e] = ("chase", list(cpos), CHASE_FOCUS_RADIUS)
            spots = []
            enemy = S.get("flags", {}).get(1 - team) or {}
            if enemy.get("state") in ("home", "dropped"):
                spots.append(_flag_pos(enemy) if enemy.get("state") == "dropped" else enemy.get("pos"))
            if own.get("state") == "dropped" and not own.get("train") and team not in S.get("kept_off", ()):
                spots.append(_flag_pos(own) or own.get("pos"))       # (not while a player returns it)
            for pos in spots:
                if pos is None:
                    continue
                free = [e for e in mine if e not in want and math.dist(mine[e]["pos"], pos) <= TAKER_RANGE]
                if free:
                    e = min(free, key=lambda e: math.dist(mine[e]["pos"], pos))
                    want[e] = ("touch", list(pos), TOUCH_RADIUS)
    for ent in [e for e in roles if e not in want]:
        b = bots._STATE.get("bots", {}).get(ent)
        if b is not None and ent not in (S.get("focus_set") or ()):
            b.pop("focus", None)
            b.pop("focus_radius", None)
        roles.pop(ent, None)
    for ent, (kind, pos, radius) in want.items():
        b = bots._STATE["bots"].get(ent)
        if b is None:
            continue
        _set_focus(b, pos, radius)
        roles[ent] = kind


# The goal a carrier bot has to stand in (Nov 26, Gas Station). Gas Station's NAF goal box
# (t_goal_naf, 2 x 2 m) has no bot path point inside it: the nearest is outside, so a NAF carrier walked up to the
# box's edge and never stood in it. A point at the box's centre (the nearest point's height) joins the paths
# once per map load, linked to the nearest points in reach; carriers aim for it (TOUCH_RADIUS).
GOAL_LINK_RANGE = 600.0


def _goal_node(team: int):
    from . import bots
    nodes, edges = bots._NAV.get("nodes"), bots._NAV.get("edges")
    if not nodes or edges is None or len(edges) != len(nodes):
        return None
    done = S.setdefault("goal_nodes", {})
    if team in done and done[team][0] is nodes:         # (the list itself, not its id(): a later map's list can get the same one)
        return done[team][1]
    done[team] = (nodes, None)
    o = _obj(GOAL[team])
    if not o:
        return None
    c = o["pos"]
    if any(math.hypot(n[0] - c[0], n[2] - c[2]) <= TOUCH_RADIUS and _in_box(GOAL[team], n) for n in nodes):
        return None                               # one is there already
    grid = bots._STATE.get("sight3d")
    cand = []
    for i, n in enumerate(nodes):
        d = math.hypot(n[0] - c[0], n[2] - c[2])
        if d <= GOAL_LINK_RANGE and abs(n[1] - c[1]) <= 400.0:
            cand.append((d, i))
    cand.sort()
    if not cand:
        return None
    y = nodes[cand[0][1]][1]
    point = [float(c[0]), float(y), float(c[2])]
    links = []
    for _d, i in cand[:4]:
        n = nodes[i]
        if grid is not None:
            try:
                if not grid.clear((n[0], n[1] + 100.0, n[2]), (point[0], point[1] + 100.0, point[2])):
                    continue
            except Exception:
                pass
        links.append(i)
    if not links:
        return None
    new = len(nodes)
    nodes.append(point)
    edges.append(list(links))
    for i in links:
        edges[i].append(new)
    done[team] = (nodes, new)
    return new


def _carrier_focus() -> None:
    """A bot carrying the enemy flag takes every route to its own goal
    (bot["focus"]); the focus goes again once it no longer carries."""
    from . import bots
    mine = S.setdefault("focus_set", set())
    carrying = {}
    for flag_team, f in S.get("flags", {}).items():
        if f.get("state") == "carried" and f.get("carrier") in bots._STATE.get("bots", {}):
            goal = _obj(GOAL[1 - flag_team]).get("pos")
            if goal is not None:
                carrying[f["carrier"]] = list(goal)
    for ent in list(mine):
        if ent not in carrying:
            b = bots._STATE.get("bots", {}).get(ent)
            if b is not None:
                b.pop("focus", None)
                b.pop("focus_radius", None)
                b.pop("flag_run", None)
            mine.discard(ent)
    for flag_team, f in S.get("flags", {}).items():
        if f.get("state") == "carried" and f.get("carrier") in carrying:
            try:
                node = _goal_node(1 - flag_team)
                if node is not None:
                    carrying[f["carrier"]] = list(bots._NAV["nodes"][node])
            except Exception:
                pass
    for ent, goal in carrying.items():
        b = bots._STATE["bots"][ent]
        if b.get("focus") != goal:
            b["focus"] = goal
            b["path"] = []               # a new route now, not after the old one
        b["focus_radius"] = TOUCH_RADIUS if _roles_on() else None   # into the goal box itself
        # Nov 10, a player's report: it keeps
        # going home, shooting on the move, no stopping to fight or for cover
        # (bots: "flag_run"; match_settings "ctf_carrier_runs": false = off)
        b["flag_run"] = bool(bots._STATE.get("ctf_carrier_runs", True))
        mine.add(ent)


# Bots take the enemy flag (Nov 10). A living bot within BOT_TAKE_RANGE of
# the enemy's flag, at home or dropped, takes it as a player's touch does
# official takes came at once: 18 of them 0.13 s after reaching the flag:
# the same messages (AddPlayerWeapon b5 to the bot, the take event, the
# pickup b4); others' games show it on the bot, and official carriers kept
# shooting with it (f0 / f1 after the b5 in the recordings). It then heads
# for its own goal (_carrier_focus), captures there as a player does (tick)
# and drops the flag where it dies (on_death). "ctf_bot_carry" (from Nov 10; on everywhere from Nov 15; false = bots never take it).
BOT_TAKE_RANGE = 200.0


def _carry_on() -> bool:
    try:
        from . import login_flow
        return bool(login_flow.match_settings().get("ctf_bot_carry", True))
    except Exception:
        return False


def _bot_takes(now: float | None = None) -> list[bytes]:
    from . import bots
    if not _carry_on():
        return []
    now = time.monotonic() if now is None else now
    out: list[bytes] = []
    for flag_team, f in list(S.get("flags", {}).items()):
        if f.get("state") not in ("home", "dropped") or f.get("obj") is None:
            continue
        if now - S.get("dropped_at", {}).get(flag_team, -1e9) < DROP_PICKUP_LOCK:
            continue
        pos = _flag_pos(f) if f.get("state") == "dropped" else f.get("pos")
        if pos is None:
            continue
        if _player_touching(1 - flag_team, pos) is not None:
            continue                         # a player of the taking team is on it: theirs to take
        near = []
        for ent, b in bots._STATE.get("bots", {}).items():
            bp = b.get("pos")
            if b.get("team") != 1 - flag_team or b.get("hp", 0) <= 0 or bp is None:
                continue
            side = math.hypot(bp[0] - pos[0], bp[2] - pos[2])
            if side <= BOT_TAKE_RANGE and abs(bp[1] - pos[1]) <= PICKUP_HEIGHT:
                near.append((side, ent))
        if near:
            ent = min(near)[1]
            got = on_pickup(ent, b"\xb3" + struct.pack("<I", f["obj"]))
            if got:
                note(f"bot {ent:#x} takes flag {flag_team}")
                out += got
    if out:
        _carrier_focus()
    return out


# A bot touching its own team's dropped flag returns it, as a player's touch
# does (Oct 31). Bots have no game to ask
# for the pickup, so the server checks: within BOT_RETURN_RANGE of the flag,
# alive, after the drop's own lock. The same messages as a player's return
# (the flag goes home, the recover event, the old flag picked up; the +50 is
# a player's popup only).
BOT_RETURN_RANGE = 250.0     # (Nov 9: 150 -> 250, a nav point by the flag is close enough now that bots go to it)
# A return takes standing at the dropped flag for a while (Nov 8): official, 71 returns by the recording player came 2.04 s (median)
# after they reached the flag, while 18 takes came at once (0.13 s). A
# player's game holds its own pickup until the bar is full; a bot has no
# game, so the server holds it: the same bot within range for
# RETURN_HOLD_SECONDS ("ctf_bot_return_hold", seconds; 0 = at once).
RETURN_HOLD_SECONDS = 2.0


def _return_hold() -> float:
    try:
        from . import login_flow
        v = login_flow.match_settings().get("ctf_bot_return_hold")
        return RETURN_HOLD_SECONDS if v is None else max(0.0, float(v))
    except Exception:
        return RETURN_HOLD_SECONDS


# ... and it stands still while it does, as a player has to (Nov 10): the
# holding bot is held where it is (bots._advance's hold_until) each tick
# until the return or until it dies. A bot passing by used to walk out of
# range before the hold was up, so returns were rare. "ctf_bot_return_stands"
RETURN_STAND_STEP = 0.5


def _return_stands() -> bool:
    try:
        from . import login_flow
        return bool(login_flow.match_settings().get("ctf_bot_return_stands", True))
    except Exception:
        return True


# (Dec 16, two players: the bar stops before it is full; a Cruise match: every flag they reached, a bot of their own team had
# taken or returned seconds before) a bot leaves a flag alone while a living player of its team touches it: within
# YIELD_RANGE across and ASSIST_HEIGHT up. The player's own game finishes its bar and asks (the assist is its fallback).
# Match setting "ctf_bots_yield" (on by default).
YIELD_RANGE = 150.0       # cm across the ground


def _yield_on() -> bool:
    try:
        from . import login_flow
        return bool(login_flow.match_settings().get("ctf_bots_yield", True))
    except Exception:
        return True


def _player_touching(team: int, pos) -> int | None:
    """A living player (not a bot) of this team touching the flag at pos, or None."""
    from . import bots
    if pos is None or not _yield_on():
        return None
    with bots._STATE["lock"]:
        players = [(e, dict(p)) for e, p in bots._PLAYERS.items()]
    for ent, p in players:
        me = p.get("pos")
        if me is None or p.get("dead") or bots.is_bot(ent) or _team_of(ent) != team:
            continue
        if math.hypot(me[0] - pos[0], me[2] - pos[2]) <= YIELD_RANGE and abs(me[1] - pos[1]) <= ASSIST_HEIGHT:
            return ent
    return None


def _bot_returns(now: float | None = None) -> list[bytes]:
    from . import bots
    out: list[bytes] = []
    now = time.monotonic() if now is None else now
    holds = S.setdefault("return_hold", {})
    for flag_team, f in list(S["flags"].items()):
        if f.get("state") != "dropped" or f.get("train"):
            holds.pop(flag_team, None)
            continue
        if now - S.get("dropped_at", {}).get(flag_team, -1e9) < DROP_PICKUP_LOCK:
            continue
        pos = f.get("pos")
        if pos is None:
            continue
        if _player_touching(flag_team, _flag_pos(f) or pos) is not None:
            holds.pop(flag_team, None)       # a player of its team is returning it: their bar, not a bot's
            continue
        with bots._STATE["lock"]:
            near = [ent for ent, b in bots._STATE.get("bots", {}).items()
                    if b.get("team") == flag_team and b.get("hp", 0) > 0 and b.get("pos") is not None
                    and math.hypot(b["pos"][0] - pos[0], b["pos"][2] - pos[2]) <= BOT_RETURN_RANGE
                    and abs(b["pos"][1] - pos[1]) <= PICKUP_HEIGHT]
        if not near:
            holds.pop(flag_team, None)
            continue
        held = holds.get(flag_team)
        if held is None or held[0] not in near or held[2] != f.get("obj"):
            holds[flag_team] = held = (near[0], now, f.get("obj"))     # starts holding it
        if now - held[1] < _return_hold():
            if _return_stands():
                with bots._STATE["lock"]:
                    b = bots._STATE.get("bots", {}).get(held[0])
                    if b is not None:
                        b["hold_until"] = max(b.get("hold_until", 0.0), now + RETURN_STAND_STEP)
                        b["path"] = []
            continue
        holds.pop(flag_team, None)
        ent, obj = held[0], f.get("obj")
        note(f"bot {ent:#x} returns flag {flag_team}")
        # no AddPlayerWeapon for a bot: nothing would take the flag out of
        # its hands again (a player's game drops it with the recover)
        out += [_to_home(flag_team),
                trigger_msg(f"trigger_recove_{TEAM_NAME[flag_team]}_send", FLAG_TRIGGER[flag_team]),
                b"\xb4" + struct.pack("<II", ent, obj or 0)] + _reward(ent, REWARD_RECOVER, FLAG_POINTS, "recovers")
    return out


# A team's official respawn points all in one small cluster (Gas Station: its
# base, 4 m across in the 6 CTF replays) are a spawn trap with bots around
# (Nov 7, a player's 19.rep: they stood by the enemy base and
# every respawn, theirs and their bots', came to them). Such a team also
# respawns on the map's Team Deathmatch points on its own flag's side, the
# one furthest from the enemy picked as always (bots.pick_spawn).
CLUSTER_SPREAD = 1500.0


def _spread(pts) -> float:
    return max((math.hypot(p[0] - q[0], p[2] - q[2]) for p in pts for q in pts), default=0.0)


def team_respawns(map_id, tdm_points=()) -> dict | None:
    """Respawn points per team where they differ from the start points
    (team_spawns): a clustered team's own points plus the Team Deathmatch
    points on its flag's side. None when no team needs more."""
    sp = team_spawns(map_id, tdm_points)
    if not sp or not has_map(map_id) or not tdm_points:
        return None
    if all(_spread(sp[t]) >= CLUSTER_SPREAD for t in (0, 1)):
        return None
    home = {t: _obj(FLAG_TRIGGER[t], map_id)["pos"] for t in (0, 1)}
    # Dec 17 (our fix-reuse audit): the added points took any Team Deathmatch point nearer the own
    # flag, so Gas Station's NAF got 3 respawns in the middle (~68 m from its flag, ~69 m from the enemy's), the
    # cause of Paloo's Nov 14 report. Now they keep to the same rule as team_spawns: clearly on the own side
    # (SIDE_RATIO) and off the map's spawn_exclude spots. match_settings "ctf_respawn_side_rule": false = as before.
    side_rule = _respawn_side_rule()
    skip = list(CTF_MAPS.get(str(map_id), {}).get("spawn_exclude") or []) if side_rule else []
    out = {}
    for t in (0, 1):
        pts = [list(p) for p in sp[t]]
        if _spread(pts) < CLUSTER_SPREAD:
            for p in tdm_points:
                d_own = math.hypot(p[0] - home[t][0], p[2] - home[t][2])
                d_other = math.hypot(p[0] - home[1 - t][0], p[2] - home[1 - t][2])
                if not d_own < d_other or list(p) in pts:
                    continue
                if side_rule and (d_own > SIDE_RATIO * d_other
                                  or any(math.hypot(p[0] - q[0], p[2] - q[2]) <= SPAWN_EXCLUDE_CM for q in skip)):
                    continue
                pts.append(list(p))
        out[t] = pts
    return out


def _respawn_side_rule() -> bool:
    try:
        from . import login_flow
        return login_flow.match_settings().get("ctf_respawn_side_rule", True) is not False
    except Exception:
        return True


def team_spawns(map_id, tdm_points=()) -> dict | None:
    """Spawn points per team: the CTF replays' own, otherwise the map's
    Team Deathmatch points on the side of each team's flag."""
    m = CTF_MAPS.get(str(map_id), {})
    sp = m.get("spawns") or {}
    if len(sp.get("0", [])) >= 4 and len(sp.get("1", [])) >= 4:
        return {0: sp["0"], 1: sp["1"]}
    if m.get("creator") and sp.get("0") and sp.get("1"):
        return {0: sp["0"], 1: sp["1"]}         # the map's own NAF / EDEN spawns, however few
    if not has_map(map_id) or not tdm_points:
        return None
    home = {t: _obj(FLAG_TRIGGER[t], map_id)["pos"] for t in (0, 1)}
    split = {0: [], 1: []}
    own_side = {0: [], 1: []}
    # Dec 17 (a player, Paloo CTF: a bot spawned on their flag-return path and shot them at once): points that pass
    # the side rule but stand on the carriers' route through the middle (ctf_maps.json "spawn_exclude")
    skip = [q for q in (m.get("spawn_exclude") or [])]
    tdm_points = [p for p in tdm_points
                  if not any(math.hypot(p[0] - q[0], p[2] - q[2]) <= SPAWN_EXCLUDE_CM for q in skip)]
    for p in tdm_points:
        d0 = math.hypot(p[0] - home[0][0], p[2] - home[0][2])
        d1 = math.hypot(p[0] - home[1][0], p[2] - home[1][2])
        t = 0 if d0 < d1 else 1
        split[t].append(list(p))
        if min(d0, d1) <= SIDE_RATIO * max(d0, d1):
            own_side[t].append(list(p))
    if len(own_side[0]) >= MIN_SIDE_POINTS and len(own_side[1]) >= MIN_SIDE_POINTS:
        return own_side
    return split if split[0] and split[1] else None


# Only the points clearly on a team's own side (Nov 14, Paloo CTF: three of their nine respawns at (-2594, -250, 3892), 62 m from
# their flag and 65 m from the enemy's, level with the enemy base). Paloo has
# no CTF recordings, so its sides come from its Team Deathmatch points, and
# "nearer its own flag" took the midfield corner. A point counts for a side
# when it is at most SIDE_RATIO of its distance to the other flag from its
# own (Paloo: 13 and 16 points left of 15 and 18), as long as each side keeps
# MIN_SIDE_POINTS.
SIDE_RATIO = 0.75
MIN_SIDE_POINTS = 6
SPAWN_EXCLUDE_CM = 150
