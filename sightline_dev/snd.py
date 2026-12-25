# SPDX-License-Identifier: AGPL-3.0-only
"""Search and Destroy rounds (game mode 5), rebuilt from a player's 34 official
replays and the game's own mode script (script/mode/gamemode_snd.lua/.trg).

What the official server did (in short):
  round live      3b 0a, d0 (round clock from 0)
  plant/defuse    the client sends ActTrigger 98 "check_<name>"; the server
                  answers with the trigger the .trg file names (start_install_dem_a,
                  install_dem_a, defuse_bomb_a, ...) and TriggerObject c4 for
                  the bomb object; d0 carries the bomb clock once planted
  bomb timer      40 s after the plant: 98 check_demolition_dem_<site>
  round end       3b 0c and FinishRound c6 (winner, team scores, reason)
  next round      3b 0b, RestartRound c5 <side> <sides swapped>, everyone
                  resurrected, then 3b 0a, d0, c5 0a
  match end       first team to 9: 3b 0e, 3b 10, FinishGame 51
Sides swap every 4 rounds (c5 in every replay: 00 00 x3, 01 01, 01 00 x3,
00 01, ...). The mode script says team 0 attacks (is_attack_team).

Nobody respawns inside a round (bots.RESPAWN = False while this runs).

Without the bomb (start_match bomb=False) the same rounds are Team Battle
Royal's (mode 49, gamemode_rdm.lua): a round ends when a side is wiped out,
or at the round clock with the side that has more alive (round_time_out:
equal is a draw), the map reset is the caller's (no bomb sites), and there
is no bomb to carry, plant or defuse.
"""
from __future__ import annotations

import math
import struct
import threading
import time

MODE = 5
ROUND_MS = 120000                 # gamemode_snd.lua round_time
BOMB_MS = 40000                   # demolition_bomb_act_time
ROUND_RESTART_SECONDS = 6.0       # round_restart_delay
PREPARE_SECONDS = 1.5             # 3b 0b -> 3b 0a in the replays
FINISH_DELAY_SECONDS = 4.0        # last round end -> FinishGame
FINAL_SCREEN_SECONDS = 0.3        # the winning round: 3b 0e -> 3b 10 (official)
WIN_ROUNDS = 9                    # A player's replays: first to 9, sides swap every 4


# The break between two rounds (Dec 22, our own checks against the recordings; 40 breaks in 7 Search and Destroy
# matches, 45 in 11 of Secure Point): when the sides change the next round came 10.05 to 10.98 s after the result
# (Secure Point 9.5 to 10.6), not the usual 6 (5), and the 3b 0a always 0.25 to 0.54 s after the 3b 0b (median 0.36).
# Ours: 6 (5) s every time, then 1.5. Match setting "round_break_official" (default off): true = as they were.
HALF_TIME_SECONDS = 10.0
PREPARE_OFFICIAL_SECONDS = 0.35


def official_breaks() -> bool:
    return _setting("round_break_official", False) is True


def prepare_seconds() -> float:
    return PREPARE_OFFICIAL_SECONDS if official_breaks() else PREPARE_SECONDS


def round_gap(usual: float, swap: bool) -> float:
    """Seconds from a round's result to the next one's 3b 0b; swap: the sides change for it."""
    return max(usual, HALF_TIME_SECONDS) if swap and official_breaks() else usual


def _side_changes_next() -> bool:
    r = S.get("round", 1)
    return (r // rounds_per_side()) % 2 != ((r - 1) // rounds_per_side()) % 2


def win_rounds() -> int:
    return S.get("win", WIN_ROUNDS)


# Overtime (Nov 27, a player's PUG suggestion, the owner: start work on it): at 8-8 (one short of the goal each) the match
# is no longer won by the next round but by two clear rounds, like CS's overtime with fewer rounds; after
# OVERTIME_ROUNDS more rounds without that, the next round decides. Only where S["overtime"] (a PUG's match).
OVERTIME_ROUNDS = 6


def match_won(score: dict | None = None) -> bool:
    """The score ends the match: a side at the goal (and, in overtime, two clear, or past the overtime rounds)."""
    sc = S.get("score") if score is None else score
    vals = list((sc or {}).values())
    if not vals:
        return False
    hi, lo = max(vals), (min(vals) if len(vals) > 1 else 0)
    w = win_rounds()
    if hi < w:
        return False
    if not S.get("overtime") or lo < w - 1:
        return True
    if hi + lo - 2 * (w - 1) >= OVERTIME_ROUNDS:
        return hi > lo                   # overtime's rounds are played out: the next round decides
    return hi - lo >= 2


def rounds_per_side() -> int:
    return max(1, win_rounds() // 2)
BOMB_WEAPON = 248                 # lua_call_create_tactical_weapon(248, 'snd_bomb')
BOMB_SLOT = 6
BOMB_OBJECT = bytes.fromhex("494c8814304ea0")

# FinishRound c6 reasons (string table at 0x1409D4A28)
REASON_KILL, REASON_INSTALL, REASON_DEFUSE, REASON_TIMEOUT = 1, 2, 3, 4

# Bots defuse (Oct 30). Once the bomb is down the bots head for it (the bots'
# objective, as a Secure Point zone), and a defending bot that reaches it
# defuses it in the mode's 7 s (gamemode_snd.lua demolition_defuse_bomb_time),
# held there; its death or a step away cancels it. The messages are the ones
# a player's own defuse gets: start_defuse_bomb_X, then defuse_bomb_X and the
# round's end (official, 04.rep: start, 7.0 s, defuse).
DEFUSE_SECONDS = 7.0
# A player's defuse holds the bomb: no bot starts one of its own over it
# while it runs (Nov 4), until it's cancelled, done, or this long
# after its start (a cancel that never came).
HUMAN_DEFUSE_HOLD = DEFUSE_SECONDS + 3.0
# The player's own game says when its defuse is done, and the server took its word for it: a changed game could defuse at
# once (Dec 24, our own test's check). The game's rule (check_defuse_bomb): key held and at the site for 7 s, 4.9 s with the
# perk (x 0.7). Official, start to finish: five times 7.0-7.2 s and once 4.7 s. The start goes out only when the bomb is free
# (usekey_down comes every frame the key is down, 0x1400c3e4b), so a player who holds the key while a mate defuses can
# finish sooner after their own start; and on a line that froze both messages arrive at once. So one that comes sooner than
# this isn't refused: it counts when the time is up, unless the defuser dies or leaves the match before that. (Their game
# says nothing more after its finish, not even that they let go.) Match setting "snd_defuse_min_s" (0 = as before).
DEFUSE_MIN_SECONDS = 4.0
# The same for a plant (5 s, 3.5 s with the perk; official, start to finish: 3.51-3.56 s and 5.00-5.10 s). Match setting
# "snd_plant_min_s" (0 = as before).
PLANT_MIN_SECONDS = 2.8
PLANT_SECONDS = 5.0               # demolition_bomb_install_time
ACT_RETRY_SECONDS = 3.0           # a plant / defuse given up for an enemy in sight: no bot starts again this soon
BOT_PLANT_RADIUS = 400.0          # cm from the site's plant spot (snd_maps.json "sites"; the
                                  # nearest nav point is within 3.4 m of every one)
BOT_PICKUP_RADIUS = 200.0         # a bot walking over the dropped bomb takes it
# A bot's plant sends what a player's game sends: check_start_install_dem_X,
# then 5 s later check_finish_install_dem_X, with the bot's player id (+0 and
# +13), its team (+12) and the site. The bodies are the game's own for each
# site, the same on every map (official: 199 plant messages, one body per
# site and kind apart from the player's id, team and clock; our players' games
# send the same). The 58-byte bodies of a player's 01.rep the bots used before
# lacked the last 46 bytes: a bot's plant put the Defense text out of place
# and a defuse of it came back garbled (Oct 31, a player's tests).
_TAIL = {"a": "010700000000000000c9384e6000000000644430c874000040160511304e900000403a4b400e8d9401004002c4400e8d94008c11900039490da2004323910039490da200",
         "b": "010700000000000001c9384e6000000004644430c874004040160511304e900040403a4b400e8d9401404002c4400e8d94008c11900139490da2004323910139490da200"}
PLANT_START_BODIES = {site: bytes.fromhex("145b0600" + ("00" if site == "a" else "01") + "494c8814304ea0" + "06" + "145b0600"
                                          + "00000000" + "02000000" + "000000000000000000000000" + tail)
                      for site, tail in _TAIL.items()}
PLANT_FINISH_BODIES = {site: bytes.fromhex("145b0600" + ("00" if site == "a" else "01") + "494c8814304ea0" + "00" + "145b0600"
                                           + "79ff0700" + "03000000" + "010000000000000000000000" + tail)
                       for site, tail in _TAIL.items()}
_TEMPLATE_PID = bytes.fromhex("145b0600")
# The bots' paths run between nav points 1.5-3 m apart, and a bot sent to an
# objective wanders the points within 3.3 m of it (bots.OBJECTIVE_RADIUS):
# one that gets within 3 m steps up to the bomb and starts.
BOT_DEFUSE_RADIUS = 300.0         # cm from where the bomb was planted
BOT_DEFUSE_AT = 80.0              # where the defusing bot then stands
BOT_DEFUSE_LEAVE = 400.0          # further than this: the defuse is cancelled

# Bomb object state words (u32 at TriggerObject body +17)
STATE_PLANTED_TRIGGER = 0x14
# (Dec 23, a player) the planted state is 20 in the scripts of Search and
# Destroy, Classic and Hardcore, but 3 in gamemode_rm.trg (Ranked Match, 48) and gamemode_msnd.trg (44): their game waits
# for a 3 before it offers the defuse, and we sent 20 in every mode.
STATE_PLANTED_OLD = 3
OLD_STATE_MODES = (48, 44)
# The Ranked Match was a queue, not a mode of its own: gamemode_info.xml gives 48 random_mode 59, as Clan Match (35), so
# what was played is Search and Destroy Classic (the players' guide of 2022, no drones). The game's own lists of bomb modes (0x1402ed4b0, 0x14030aea7)
# have 5, 59 and 60, not 48: in 48 its overlay and markers are not Search and Destroy's. Match setting "ranked_as_classic"
# off unless set: the players' games are told 59 (EnterGame 77, GameModeInfo d0); here the match stays 48.
# And told so from the room on (QuickMatchEnterRoom 41, EnterRoom 31, the room's settings 39): a game opens its mode's script
# as it loads the map, before EnterGame (0x14023eda0: the .lua is step 0, the .trg step 2, both by the mode it has then). The
# room still said 48, so gamemode_rm.lua was loaded for a match of Classic's: plants worked, but Classic's defuse asks
# check_possible_defuse_bomb first, the one function gamemode_rm.lua doesn't have, and gamemode_rm.trg waits for the old
# planted state 3. No player could defuse (Dec 23, a player's clip and our own test), only bots, whose defuse is ours.
RANKED_MODE, CLASSIC_MODE = 48, 59
STATE_DEMOLITION = 4
STATE_DEFUSED = 6
STATE_DEFUSING = 5                # the defuser's own check_defuse_bomb
# The bomb object body (official, every plant and defuse in the replays,
# Oct 31): +8 the team of whoever acted last (the planter's, the defuser's at
# the defuse: 225 of 225 flipped), +9 their player id, +13 the server's clock
# (ms, as KillPlayer's) when it was planted (81 of 82 install_dem: the
# client's own value replaced), +29 the defuser's player id while it is
# being defused, and +91, +100 set while it is (344 of 346 start_defuse;
# cleared again in defuse_bomb, 29 of 29). Our bots' plants and defuses
# sent the recorded template's team, clock and none of the defuser's parts:
# a bot's defuse stopped the bomb music as it started, and a bot's plant put
# the Defense text out of place (Oct 31, a player's tests).
BODY_TEAM, BODY_ACTOR, BODY_STAMP, BODY_DEFUSER = 8, 9, 13, 29
BODY_DEFUSING = (91, 100)
BOMB_BODY_MOST = 160           # a game's bomb message has 4 + 101 bytes after its name; it goes on to everybody


def _set(c4body: bytes, at: int, value: bytes) -> bytes:
    b = bytearray(c4body)
    if len(b) >= at + len(value):
        b[at:at + len(value)] = value
    return bytes(b)


def _defusing(c4body: bytes, on: bool) -> bytes:
    b = bytearray(c4body)
    for at in BODY_DEFUSING:
        if len(b) > at:
            b[at] = 1 if on else 0
    return bytes(b)


def _game_body(site: str, body: bytes) -> bytes:
    """A bomb message's 105 bytes after its name (4 + the bomb object's state) as a game writes them: our own body for the
    site, with the message's own numbers put in: who, the team, the clock, the state, the defuser, the two "being defused"
    marks. It goes on to everybody, so nothing else a player sends is in it (Dec 24). The same bytes for all
    39 real messages at hand, all of 105 bytes; a shorter or longer one gets who it is and nothing more."""
    own = PLANT_FINISH_BODIES.get(site)
    if own is None:
        return body
    out = bytearray(own)
    out[:4] = body[:4].ljust(4, b"\0")
    if len(body) != len(own):
        out[13:17] = out[:4]
        return bytes(out)
    for a, z in ((12, 22), (33, 37)):          # the team, who, the clock and the state; the defuser
        out[a:z] = body[a:z]
    for at in (25, *(4 + k for k in BODY_DEFUSING)):
        out[at] = body[at] & 1
    return bytes(out)


def _server_ms() -> int:
    from . import bots
    return bots._now_ms() & 0xFFFFFFFF

# client trigger -> server trigger (gamemode_snd.trg, stand='server')
REPLY = {
    "check_start_install_dem_": "start_install_dem_",
    "check_cancel_install_dem_": "cancel_install_dem_{}_final",
    "leave_install_dem_": "cancel_install_dem_{}_final",
    "check_finish_install_dem_": "install_dem_",
    "check_start_defuse_bomb_": "start_defuse_bomb_",
    "check_cancel_defuse_bomb_": "cancel_defuse_bomb_",
    "leave_defuse_bomb_": "cancel_defuse_bomb_",
    "check_defuse_bomb_": "defuse_bomb_",
}

# Round-start reset of the bomb object (39-byte c4 seen 33 times in the replays)
BOMB_RESET = b"\xc4\x00" + BOMB_OBJECT + bytes.fromhex(
    "060000000000000000000000000000000000000000000000000100000000")

# Kept in matchstate so a hot reload in the middle of a match keeps the rounds.
from . import matchstate as _matchstate
S: dict = _matchstate.__dict__.setdefault("SND_STATE", {"phase": "off"})
# (Dec 21) a player's trigger comes in
# on a network thread while tick runs on the round thread: a defuse landing while the same tick was ending the round
# (the bomb clock, the last kill) ended it twice, with both teams given the round. One at a time now; taken before the
# bots' lock, never while holding it.
_ROUND_LOCK = _matchstate.__dict__.setdefault("SND_ROUND_LOCK", threading.RLock())

# Bomb-site map triggers the official server sent after a plant (harvested
# from a player's replays for maps 1001/1005/1006/1014/1017; the bodies are the
# same on every map). "plant" goes out with the plant, "loop" a few seconds
# later (the planted bomb's light/beep loop).
import json as _json
import os as _os
try:
    with open(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "snd_map_triggers.json"),
              encoding="utf-8") as _fh:
        MAP_TRIGGERS = _json.load(_fh)
except (OSError, ValueError):
    MAP_TRIGGERS = {}
LOOP_DELAY_SECONDS = 5.0

# Map reset sent by the official server between rounds (3b 0b .. 3b 0a), the
# same bytes every round of every replay on that map: ActTriggers that switch
# the map's mission objects off (main_mis_tr_off, main_hv_obj_off,
# main_emp_ob_off, main_gst_off, main_other_tr, main_hud_on_off ... on
# Airport 199 of them; without them the pvp map keeps its mission layout),
# the bomb-site outlines, and TriggerObject c4 resets for doors and props.
# Harvested from a player's replays: maps 1001, 1005, 1006, 1014, 1017.
try:
    with open(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "snd_round_reset.json"),
              encoding="utf-8") as _fh:
        MAP_RESET = {k: [bytes.fromhex(h) for h in v] for k, v in _json.load(_fh).items()}
except (OSError, ValueError):
    MAP_RESET = {}


try:
    with open(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "snd_maps.json"),
              encoding="utf-8") as _fh:
        SND_MAPS = _json.load(_fh).get("maps", {})
except (OSError, ValueError):
    SND_MAPS = {}


# (part of the Revival server, not of this one)
def creator_entry(_doc, _spawns):
    return None


def set_creator(_entry) -> None:
    pass


def map_data() -> dict:
    return SND_MAPS.get(str(S.get("map", 1017)), {})


def official_spawns(side_: int, team: int) -> list:
    """Round-start spawn points the official server used on this map for a
    team on a side (a player's replays), or [] when the map has none."""
    return map_data().get("spawns", {}).get(str(side_), {}).get(str(team), [])


def map_reset() -> list[bytes]:
    if S.get("reset_rows") is not None:          # an elimination match: the caller's rows
        return list(S["reset_rows"])
    return list(MAP_RESET.get(str(S.get("map", 1017)), []))


def round_rows() -> list[bytes]:
    """The start batch of a round after the first. An elimination match's own rows (reset_rows) are a match's start, with
    the map's script in them: every round sailed Oceanfront's ship in again. With "round_map_restart" it gets the official
    batch of a later round, which holds nothing of a bomb mode's own."""
    from . import login_flow
    rows = MAP_RESET.get(str(S.get("map", 1017)))
    if S.get("reset_rows") is None or not rows or not login_flow._round_map_restart():
        rows = map_reset()
    return login_flow.map_round_batch(rows)


def has_bomb() -> bool:
    return bool(S.get("bomb", True))


DRAW = 6                          # FinishRound's winner for a draw (E_TEAM_ID_NONE)


def _site_triggers(site: str, group: str) -> list:
    m = MAP_TRIGGERS.get(str(S.get("map", 1017))) or MAP_TRIGGERS.get("1017") or {}
    return [(n, bytes.fromhex(b)) for n, b in m.get(site, {}).get(group, [])]


def _site_byte(site: str | None) -> int:
    return 1 if site == "b" else 0
LOG_PATH: str | None = None       # set by login_flow (snd_events.log next to the server)


EVENT_HOOK = None    # login_flow: the round's notes into the event log too (regional servers' logs can be exported)


NOTE_MAX = 20 * 1024 * 1024      # bytes; then the file becomes <name>.old, in place of the one before


def append(path: str, text: str) -> None:
    """A line for snd_events.log, which players' messages and errors fill: never more than two files of NOTE_MAX."""
    try:
        if _os.path.isfile(path) and _os.path.getsize(path) > NOTE_MAX:
            _os.replace(path, path + ".old")
    except OSError:
        pass
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(text)


def note(text: str) -> None:
    if EVENT_HOOK is not None and not text.startswith("tcp "):
        try:
            EVENT_HOOK(text)
        except Exception:
            pass
    if not LOG_PATH:
        return
    try:
        append(LOG_PATH, time.strftime("%H:%M:%S ") + text + "\n")
    except OSError:
        pass


def active() -> bool:
    return S.get("phase", "off") != "off"


def reset() -> None:
    from . import bots
    S.clear()
    S["phase"] = "off"
    bots._STATE["paused"] = False      # a finished SND match left the bots paused


def side() -> int:
    return ((S.get("round", 1) - 1) // rounds_per_side()) % 2


def attack_team() -> int:
    # side 0: team 0 attacks (is_attack_team); sides swap every 4 rounds
    return side()


def _trigger(name: str, body: bytes) -> bytes:
    n = name.encode("latin1")
    return b"\x98" + bytes([len(n)]) + n + body


def wire_mode(mode):
    """The mode the players' games are told they play."""
    if mode == RANKED_MODE and _setting("ranked_as_classic", False) is True:
        return CLASSIC_MODE
    return mode


def planted_state() -> int:
    return STATE_PLANTED_OLD if wire_mode(S.get("mode", MODE)) in OLD_STATE_MODES else STATE_PLANTED_TRIGGER


def _with_state(c4body: bytes, state: int) -> bytes:
    b = bytearray(c4body)
    if len(b) >= 21:
        struct.pack_into("<I", b, 17, state)
    return bytes(b)


def mode_info(now: float | None = None) -> bytes:
    """GameModeInfo d0 for SND: u8 mode, (u32 ms, i32 elapsed) for the match
    clock, the round clock and the bomb clock (-1 = not planted), 8 bytes
    bomb object (set once planted), then 6 x u32 3000 and u32 0."""
    now = time.monotonic() if now is None else now
    if S.get("phase") == "live":
        el = int((now - S["t0"]) * 1000)
    else:
        el = 0
    planted = S.get("planted_at")
    bomb_el = int((now - planted) * 1000) if planted is not None else -1
    obj = (bytes([_site_byte(S.get("site"))]) + BOMB_OBJECT) if planted is not None else bytes(8)
    return (b"\xd0" + bytes([wire_mode(S.get("mode", MODE))]) + struct.pack("<IiIiIi", 0, el, S.get("round_ms", ROUND_MS), el, S.get("bomb_ms", BOMB_MS), bomb_el)
            + obj + struct.pack("<6I", *([3000] * 6)) + bytes(4))


def give_bomb(entity: int) -> bytes:
    """AddPlayerWeapon b5 as sent to the bomb carrier every round:
    u32 entity, u8 slot 6, u16 weapon 248, u16 0xFFFF, 11 x 0, u8 1, u8 0."""
    return (b"\xb5" + struct.pack("<IBHH", entity, BOMB_SLOT, BOMB_WEAPON, 0xFFFF)
            + bytes(11) + b"\x01\x00")


# AddFieldObject b1 for the bomb as the official server sent it at every
# round start (01.rep): u8 0, u16 weapon 248, u16 0xFFFF, 8 x 0, u8 0,
# u32 object id, then position and state (kept as recorded).
BOMB_FIELD_OBJECT = bytes.fromhex(
    "b100f800ffff0000000000000000002f02000078058f01951000006b410000ff7f0000ff7f"
    "000000000000000000000000000002000000ffffffff000000000000")


def bomb_object_id() -> int:
    """The round-start bomb's object id: from the same counter as every other
    field object (bots.new_object), so after hours of uptime it can't be a
    drop or a drone's id (it was 0x7000 + round, which the counter reaches
    after about a day)."""
    obj = S.get("round_obj")
    return obj if obj is not None else 0x7000 + S.get("round", 1)


def is_carrier(entity: int) -> bool:
    c = S.get("carrier")
    return active() and c is not None and c == entity


def bomb_drop_msg() -> bytes:
    b = bytearray(BOMB_FIELD_OBJECT)
    tail = map_data().get("bomb")
    if tail:                       # this map's bomb spot (replays)
        b = b[:19] + bytearray.fromhex(tail)
    struct.pack_into("<I", b, 15, bomb_object_id())
    return bytes(b)


def pickup_msgs(entity: int, obj: int | None = None) -> list[bytes]:
    """The carrier gets the bomb: AddPlayerWeapon b5, then PickupFieldObject
    b4 (u32 entity, u32 object id), the order of the replays."""
    obj = bomb_object_id() if obj is None else obj
    return [give_bomb(entity), b"\xb4" + struct.pack("<II", entity, obj)]


def bomb_dropped_msg(obj: int, pos, owner: int = 0) -> bytes:
    """AddFieldObject b1 00 for the bomb lying where its carrier died or
    dropped it (official: a new object id and the spot, the rest as at the
    round start: 00.rep 44.6 s, b1 00 f800 ... 6bfa 9701 fd08 ...; the u32
    at 37 is who dropped it, as for CTF's flags: 38 of 38 voluntary drops)."""
    b = bytearray(BOMB_FIELD_OBJECT)
    struct.pack_into("<I", b, 15, obj)
    struct.pack_into("<3h", b, 19, *(max(-32768, min(32767, int(v))) for v in pos[:3]))
    struct.pack_into("<I", b, 37, owner)
    return bytes(b)


def on_death(victim: int, killer: int) -> list[bytes]:
    """The bomb carrier died: the bomb drops where they fell, as a new field
    object anyone on the attacking team can pick up (b3). Ours kept it on
    the dead carrier, so nobody could pick it up again that round (Oct 24
    report)."""
    from . import bots
    with bots._STATE["lock"]:
        c = S.get("carrier")
        if not active() or S.get("phase") != "live" or c is None or bots.current_entity(c) != victim:
            return []
        return _drop_bomb(victim)


def _drop_bomb(entity: int) -> list[bytes]:
    """The carrier is gone (dead or left the match): the bomb lies where they
    last were, as a new field object. Called with the bots lock held."""
    from . import bots
    pos = (bots._PLAYERS.get(entity, {}).get("pos")
           or bots._STATE.get("bots", {}).get(entity, {}).get("pos"))
    S["carrier"] = None
    S["bot_plant"] = None
    obj = bots.new_object()
    S["bomb_obj"] = obj
    S["bomb_drop_pos"] = [float(v) for v in pos[:3]] if pos is not None else None
    if pos is None:
        # nowhere known (a player who left): back at the round-start spot
        b = bytearray(bomb_drop_msg())
        struct.pack_into("<I", b, 15, obj)
        note(f"bomb of {entity:#x} back at the start, object {obj:#x}")
        return [bytes(b)]
    note(f"bomb dropped by {entity:#x} at {[int(v) for v in pos[:3]]}, object {obj:#x}")
    return [bomb_dropped_msg(obj, pos, entity)]


# Dropping the bomb (Oct 26). The carrier's drop key sends DropItem df
# <u8 slot 6> <u8 0>; the official server put the bomb on the ground there
# for everyone (b1 00, ~100 ms later, 38 drops in 29 replays) and nobody got
# it back for a second (the first pickups 1.0-1.2 s after the drop). Ours
# didn't answer: the key did nothing.
DROP_PICKUP_LOCK = 1.0


def on_drop(entity: int) -> list[bytes]:
    from . import bots
    with bots._STATE["lock"]:
        c = S.get("carrier")
        if (not active() or S.get("phase") != "live" or S.get("planted_at") is not None
                or c is None or bots.current_entity(c) != entity or bots._PLAYERS.get(entity, {}).get("dead")):
            return []
        S["dropped_at"] = time.monotonic()
        return _drop_bomb(entity)


def on_pickup(entity: int, payload: bytes) -> list[bytes]:
    """Client b3 <u32 object>: pick up the bomb lying on the ground (the
    round start's, or one a carrier dropped), attackers only."""
    if not active() or len(payload) < 5:
        return []
    from . import bots
    obj = struct.unpack_from("<I", payload, 1)[0]
    # only a bomb lying on the ground (the round-start one goes straight to
    # its carrier, _bomb_for)
    if S.get("bomb_obj") is None or obj != S.get("bomb_obj"):
        return []
    if time.monotonic() - S.get("dropped_at", -1e9) < DROP_PICKUP_LOCK:
        return []           # just dropped: not straight back into a hand
    note(f"pickup request {obj:#x} by {entity:#x}")
    # pickups come in on several threads: two attackers on the bomb at once
    # must not both get it
    with bots._STATE["lock"]:
        if obj != S.get("bomb_obj") or S.get("carrier") is not None:
            return []
        if S.get("phase") != "live" or S.get("planted_at") is not None or _player_team(entity) != attack_team():
            return []
        if bots._PLAYERS.get(entity, {}).get("dead"):
            return []
        S["carrier"] = entity
        S["bomb_obj"] = None
    return pickup_msgs(entity, obj)


def joiner_bomb_msgs() -> list[bytes]:
    """The round's bomb lying on the ground, for a player loading into the match under way. Nov 28, a PUG
    (a player): round 1's bomb (start_match) went only to the player whose loading
    started the match; everyone who loaded after them had no bomb to see or take until round 2."""
    from . import bots
    with bots._STATE["lock"]:
        if active() and S.get("phase") == "live" and S.get("planted_at") is not None:
            return joiner_planted_msgs()
        obj = S.get("bomb_obj")
        if (not active() or S.get("phase") != "live" or not has_bomb() or obj is None
                or S.get("carrier") is not None or S.get("planted_at") is not None):
            return []
        if obj == bomb_object_id() and S.get("round_obj") is not None:
            return [bomb_drop_msg()]                    # at the round's spot, as the round started
        pos = S.get("bomb_drop_pos")
        return [bomb_dropped_msg(obj, pos)] if pos else []


def joiner_planted_msgs() -> list[bytes]:
    """The bomb that is planted now, for a player loading into the round (Dec 23). They got its clock (mode_info) and nothing
    else: in their game no bag stood at the site, no red light, no beep, until the round was over. The messages the
    others got at the plant: the bomb object as it is now, the site's triggers (and those of 5 s later once they are
    out) and install_dem_, whose part in the game's own script shows the bag, the light and the beep. No recording begins with a
    bomb down; the original's join state has both sites' bomb objects in it. Match setting "snd_join_planted" (off
    unless set)."""
    body, site = S.get("planted_body"), S.get("site")
    if _setting("snd_join_planted", False) is not True or not body or not site:
        return []
    planter = struct.pack("<I", S.get("planter_pid") or 0)
    out = [b"\xc4" + body]
    out += [_trigger(n, (bytes(4) if i == 0 else planter) + b) for i, (n, b) in enumerate(_site_triggers(site, "plant"))]
    if S.get("loop_at") is None:
        out += [_trigger(n, bytes(4) + b) for n, b in _site_triggers(site, "loop")]
    return out + [_trigger("install_dem_" + site, bytes(4) + body)]


def score_msg() -> bytes:
    """UpdateTeamScore 3e with the rounds won, for a player joining a match
    under way (Oct 31: the top of their screen said 0:0 in the
    last round until that round ended). The official S&D recordings start
    with this message, the rounds won so far in it (146 of 146; e.g. 3e 0b00
    2600 4 7), the same layout as Team Deathmatch's."""
    sc = S.get("score") or {}
    return b"\x3e\x01\x00\x26\x00" + struct.pack("<II", sc.get(0, 0), sc.get(1, 0)) + bytes(12)


# The last round's result before the victory screen (Nov 22, Island Secure Point, next to a Team Deathmatch clip
# with the right order: Victory, the score, the board, the highlight). With the last round's result on (the trial
# above), its FinishRound c6 played the whole round result (Round Victory, the round's board) for the usual gap
# between rounds, then the victory screen and the game's own match end (the score, the board again, the highlight):
# two of each. The c6 sets the round score at once; "snd_final_result_seconds" (seconds, 0-6; unset = the full gap as before) brings the
# victory screen that soon after it.
def final_result_seconds() -> float:
    try:
        from . import login_flow
        v = login_flow.match_settings().get("snd_final_result_seconds")
        return ROUND_RESTART_SECONDS if v is None else max(0.0, min(6.0, float(v)))
    except Exception:
        return ROUND_RESTART_SECONDS


def last_round_result() -> bool:
    """The round that wins the match gets its round result (FinishRound c6)
    before the victory screen, as the other rounds do. The round score on
    the Tab board and in the result tally (client +0x344/+0x354) is written
    by c6 alone (0x1403151a0), and the official last round has none, so a
    5-0 win showed EDEN 4 NAF 0 (Nov 21, Airport).
    match_settings "snd_last_round_result": true (a trial); false = as before (3b 0c and 3b 0e together)."""
    try:
        from . import login_flow
        return bool(login_flow.match_settings().get("snd_last_round_result", False))
    except Exception:
        return False


def finish_round_msg(winner: int, reason: int, last: bool = False) -> bytes:
    nxt = S.get("round", 1) + 1
    next_swaps = not last and ((nxt - 1) // rounds_per_side()) % 2 != side()
    """FinishRound c6 (0x1403151A0): u8 winning team (6 = draw), u32 team 0
    score, u32 team 1 score (room info +0x344/+0x354), u8 reason (none, kill,
    install, defuse, timeout), u8 (kept 0: no last-kill cam), u8 side
    (scene +0x14), u8 2."""
    sc = S["score"]
    return (b"\xc6" + struct.pack("<BII", winner, sc.get(0, 0), sc.get(1, 0))
            + bytes([reason, 0, side(), 1 if next_swaps else 0]))


# ---------------------------------------------------------------------------
def start_match(players, now: float | None = None, round_ms: int = ROUND_MS,
                bomb_ms: int = BOMB_MS, map_id: int = 1017, win: int = WIN_ROUNDS,
                mode: int = MODE, bomb: bool = True, reset_rows=None, countdown: float = 0.0) -> list[bytes]:
    """Round 1 goes live (login_flow.round_start already sent 3b 09/0a + d0). countdown (Nov 29, the owner): round 1 waits that long in its prepare phase, everyone frozen, and goes live for all at once
    (tick: 3b 0a, the clock and the bomb), as rounds 2 and on do after their PREPARE_SECONDS."""
    from . import bots
    now = time.monotonic() if now is None else now
    S.clear()
    overtime = bool(bots._STATE.get("pug_match")) and bool(bots._STATE.get("snd_overtime", True))
    S.update(phase="live", round=1, score={0: 0, 1: 0}, t0=now, planted_at=None, overtime=overtime,
             site=None, ended_at=None, bomb_body=None, round_ms=round_ms, bomb_ms=bomb_ms,
             map=map_id, loop_at=None, planted_body=None, win=win, mode=mode, bomb=bool(bomb),
             reset_rows=None if bomb else list(reset_rows or []))
    bots.RESPAWN = False
    bots._STATE["paused"] = False
    note(f"match start, {len(players)} player(s), attack team {attack_team()}, "
         f"round {round_ms // 1000} s, bomb {bomb_ms // 1000} s, first to {win}")
    if countdown and countdown > prepare_seconds():
        S["phase"] = "prepare"
        S["prepare_at"] = now + float(countdown) - prepare_seconds()
        bots._STATE["paused"] = True
        return map_reset()
    return map_reset() + _bomb_for(players)


def countdown_left(now: float | None = None) -> float | None:
    """Seconds until round 1 goes live while its start countdown runs (start_match countdown), else None."""
    if not active() or S.get("round") != 1 or S.get("phase") != "prepare" or S.get("prepare_at") is None:
        return None
    now = time.monotonic() if now is None else now
    left = S["prepare_at"] + prepare_seconds() - now
    return left if left > 0 else None


def _bomb_for(players) -> list[bytes]:
    """The bomb goes to a player on the attacking team, else to one of its
    bots (on maps with plant spots for them)."""
    from . import bots
    S["bomb_obj"] = None
    if not has_bomb():
        S["carrier"] = None
        return []
    S["round_obj"] = bots.new_object()
    S["bot_plant"] = None
    S["bot_site"] = None
    if _sites():
        import random as _random
        S["guard_site"] = _random.choice(sorted(_sites()))     # the defending bots hold it (_roles)
    attackers = [p for p in players if _start_team(p) == attack_team()]
    # Nov 28, a PUG: a defender's loading started the match, no attacker
    # was in yet and no bot plays, so round 1 had no bomb at all; it lies at its spot for whoever attacks
    # (joiner_bomb_msgs for the players loading after). "snd_bomb_no_attacker": false = as before.
    if not attackers and _bomb_on_ground() and _no_attacking_bot() and _setting("snd_bomb_no_attacker", True):
        attackers_later = True
    else:
        attackers_later = False
    if (attackers or attackers_later) and _bomb_on_ground():
        # Nov 15, a player's report. Official, 96 round
        # starts in 25 Search and Destroy recordings: the bomb's b1 with no
        # owner at the map's spot, and the first attacker to walk over it
        # took it (b4) 1.0-22 s later (median 1.7 s); never handed out. So
        # it lies there for anyone attacking, the bots too (_bot_plant).
        S["carrier"] = None
        S["bomb_obj"] = bomb_object_id()
        msg = bomb_drop_msg()
        S["bomb_drop_pos"] = [float(v) for v in struct.unpack_from("<3h", msg, 19)]
        S["dropped_at"] = -1e9
        # the attacking bots leave it to the players for a while: they spawn on it
        S["bots_wait_until"] = time.monotonic() + BOTS_LEAVE_BOMB_S
        note(f"bomb {bomb_object_id():#x} on the ground at {[int(v) for v in S['bomb_drop_pos']]}")
        return [msg]
    for p in attackers:
        S["carrier"] = p.entity
        note(f"bomb {bomb_object_id():#x} to {p.entity:#x}")
        return [bomb_drop_msg()] + pickup_msgs(p.entity)
    # no player attacks: a bot carries it and plants it (Oct 30: on
    # defence the round could only end by a kill or the clock)
    with bots._STATE["lock"]:
        cands = sorted(ent for ent, b in bots._STATE.get("bots", {}).items()
                       if b.get("team", 0) == attack_team() and b.get("hp", 0) > 0)
    if cands and _sites():
        import random as _random
        ent = _random.choice(cands)
        S["carrier"] = ent
        S["bot_site"] = _random.choice(sorted(_sites()))
        note(f"bomb {bomb_object_id():#x} to bot {ent:#x}, for site {S['bot_site']}")
        return [bomb_drop_msg()] + pickup_msgs(ent)
    S["carrier"] = None
    return []


BOTS_LEAVE_BOMB_S = 10.0     # after this the attacking bots go and take the round's bomb
# Nov 28, a player's report:
# during the head start no bot is sent for it, but one whose own way takes it over the bomb (within STEP_ON_RADIUS,
# about where a player's walking over it picks it up) takes it. match_settings "snd_bot_step_pickup": false = they
# leave it lying until the 10 s are over, as before.
STEP_ON_RADIUS = 100.0


def _no_attacking_bot() -> bool:
    from . import bots
    with bots._STATE["lock"]:
        return not any(b.get("team", 0) == attack_team() and b.get("hp", 0) > 0
                       for b in bots._STATE.get("bots", {}).values())


def _setting(key: str, default):
    try:
        from . import login_flow
        return login_flow.match_settings().get(key, default)
    except Exception:
        return default


# A knocked-down bot does nothing with the bomb (Dec 18: the 100% list, Search and Destroy Hardcore 60's
# knock-down, gamemode_sndh.lua enable_revive; knock_down_modes). A knocked bot keeps its knocked HP (login_flow
# KNOCK_HP), so every "hp > 0" check here took it for a bot on its feet: a knocked carrier at its site still planted
# (and one already planting finished it), a knocked defender at the bomb was moved onto it and defused it, and a
# knocked attacker next to a dropped bomb picked it up. A player in that state (groggy) only crawls with a sidearm.
# Now a knocked bot can't start, finish or keep a plant or defuse (one under way is cancelled, as a player's let go),
# nor pick the bomb up; a knocked carrier keeps the bomb until it is revived or dies (then it drops, on_death).
# Match setting "snd_knocked_no_actions" (on); false = as before.
def _can_act(b) -> bool:
    """A bot that can carry out the bomb's actions: alive, and not knocked down (snd_knocked_no_actions)."""
    if not b or b.get("hp", 0) <= 0:
        return False
    return not (b.get("knocked") and _setting("snd_knocked_no_actions", True) is not False)


def _bomb_on_ground() -> bool:
    """match_settings "snd_bomb_on_ground" (on): the round's bomb lies at
    the attackers' spot until one takes it; off: handed to the first
    attacking player as before."""
    try:
        from . import login_flow
        return bool(login_flow.match_settings().get("snd_bomb_on_ground", True))
    except Exception:
        return True


def _sites() -> dict:
    """{site: plant spot} of this map (official plants, snd_maps.json; else the desks', _desk_sites)."""
    got = {k: v for k, v in (map_data().get("sites") or {}).items() if v}
    if got or not _setting("snd_desk_sites", True):
        return got
    return _desk_sites()


# Plant spots where no official plant was recorded (Dec 18). Cloud 9 (1005), Bio Lab (1015) and
# Hide (1016) are on the map lists of Search and Destroy, Classic, Hardcore (Bio Lab, Hide), Massive and Clan Match
# (Cloud 9) (mode_rules.json), but snd_maps.json has no "sites" for them: the attacking bots never got a site to go
# to (_bot_plant: no spot, nothing to do) and the defending bots none to hold. Both sites' desks are known there, as
# everywhere (snd_desks.json [a, b], from each map's .bsn; hazards.desks walls them for the bots), and every official
# plant spot is 138-262 cm from its desk's centre at the desk's own height, outside its box (the 34 sites of the 17
# maps that have official plants). The bots' own nearest path point to the desk on its floor (bots._NAV, within
# DESK_SITE_DY up or down, DESK_SITE_MAX at most, outside the desk's box grown by DESK_SITE_GROW) stands in: on those
# 17 maps it is within BOT_PLANT_RADIUS of the official spot for 31 of the 34 sites (the other three 412-540 cm:
# Riverside A, Island A, Rust A). match_settings "snd_desk_sites" (default on; false = as before: no site, the bots
# don't plant or guard there).
DESK_SITE_DY = 150.0
DESK_SITE_MAX = 600.0
DESK_SITE_GROW = 30.0
_DESK_SITES: dict = {}           # (map, the nav nodes' id, count) -> {site: spot}


def _desk_sites() -> dict:
    from . import bots, hazards
    mp = str(S.get("map", 1017))
    nodes = (getattr(bots, "_NAV", None) or {}).get("nodes") or []
    if not nodes:
        return {}
    key = (mp, id(nodes), len(nodes))
    got = _DESK_SITES.get(key)
    if got is None:
        got = {}
        boxes = hazards.desks(mp, DESK_SITE_GROW)
        for site, box in zip(("a", "b"), boxes[:2] if len(boxes) >= 2 else []):
            dx, dy, dz = box.pos
            best = None
            for n in nodes:
                if abs(float(n[1]) - dy) > DESK_SITE_DY or box.inside((float(n[0]), dy + 50.0, float(n[2]))):
                    continue
                r = (float(n[0]) - dx) ** 2 + (float(n[2]) - dz) ** 2
                if r <= DESK_SITE_MAX ** 2 and (best is None or r < best[0]):
                    best = (r, n)
            if best is not None:
                got[site] = [int(round(float(v))) for v in best[1][:3]]
        _DESK_SITES.clear()
        _DESK_SITES[key] = got
    return dict(got)


def _bot_plant(now: float) -> list[bytes]:
    """The bots' side of the bomb before it is planted: they head for the
    bomb lying on the ground and pick it up, and the bot carrying it goes to
    its site and plants it in 5 s, held there; its death drops the bomb."""
    from . import bots
    if S.get("phase") != "live" or S.get("planted_at") is not None:
        return []
    c = S.get("carrier")
    bots_now = bots._STATE.get("bots", {})
    if c is None:
        # a bomb on the ground: the nearest attacking bot within reach takes it
        obj, pos = S.get("bomb_obj"), S.get("bomb_drop_pos")
        if obj is None or pos is None or now - S.get("dropped_at", -1e9) < DROP_PICKUP_LOCK:
            return []
        waiting = now < S.get("bots_wait_until", 0.0)
        if waiting and not bots._STATE.get("snd_step_pickup", True):
            return []          # the round's bomb: an attacking player's to take first
        if waiting:
            # the head start: only a bot that steps on it takes it (no objective, nobody sent)
            with bots._STATE["lock"]:
                near = [(_dist2(b.get("pos"), pos), ent) for ent, b in bots_now.items()
                        if b.get("team", 0) == attack_team() and _can_act(b)]
            # a bot that started the round standing on it doesn't take it: it has to have stepped off and onto it
            seen = S.get("step_off")
            if not seen or seen[0] != obj:
                seen = S["step_off"] = (obj, set())
            seen[1].update(ent for d, ent in near if d > STEP_ON_RADIUS)
            near = [x for x in near if x[0] <= STEP_ON_RADIUS and x[1] in seen[1]]
            if not near:
                return []
            ent = min(near)[1]
            S["fetcher"] = None
            if S.get("bot_site") is None and _sites():
                import random as _random
                S["bot_site"] = _random.choice(sorted(_sites()))
            note(f"bot {ent:#x} stepped on the bomb in the head start")
            return on_pickup(ent, b"\xb3" + struct.pack("<I", obj))
        # bots go after it, with players on their side too (Nov 4; they only did with no attacking player alive)
        bots._STATE["objective"] = list(pos)
        with bots._STATE["lock"]:
            near = [(_dist2(b.get("pos"), pos), ent) for ent, b in bots_now.items()
                    if b.get("team", 0) == attack_team() and _can_act(b)]
        fetch_on = bots._STATE.get("snd_bomb_fetch", False)
        fetcher = S.get("fetcher") if fetch_on else None
        reach = FETCH_RADIUS if fetch_on else BOT_PICKUP_RADIUS     # walking over it, about as close as a player
        end_reach = FETCH_END_RADIUS
        if bots._STATE.get("snd_fetch_last_leg") and fetcher in bots_now:
            # it walks the last bit itself (bots.bomb_leg_ok); no clear way there: taken from its route's end
            end_reach = reach if bots.bomb_leg_ok(bots_now[fetcher]) else FETCH_BLOCKED_RADIUS
        near = [x for x in near if x[0] <= reach
                or (x[1] == fetcher and x[0] <= end_reach and not bots_now[fetcher].get("path"))]
        if not near:
            return []
        ent = min(near)[1]
        S["fetcher"] = None
        if S.get("bot_site") is None and _sites():
            import random as _random
            S["bot_site"] = _random.choice(sorted(_sites()))
        return on_pickup(ent, b"\xb3" + struct.pack("<I", obj))
    bot = bots_now.get(c)
    site = S.get("bot_site")
    spot = _sites().get(site) if site else None
    if bot is None or spot is None:
        return []                  # a player carries it
    bots._STATE["objective"] = list(spot)
    pl = S.get("bot_plant")
    breaks = bots._STATE.get("act_break_on_enemy", False)
    if pl is not None:
        if bot.get("hp", 0) <= 0:
            S["bot_plant"] = None
            return []
        if not _can_act(bot):
            # knocked down while planting: let go, as a player's cancel (snd_knocked_no_actions)
            S["bot_plant"] = None
            note(f"bot {c:#x} knocked down while planting at {site}")
            return (bots.bomb_out_of_hand(c)
                    + on_trigger(_trigger_payload("check_cancel_install_dem_" + site, bytes(bot["id"])), now))
        if breaks and not bot.get("acting"):
            # an enemy in front of it: the plant given up (bots.combat_tick
            # took the bomb out of its hands), as a player's cancel
            S["bot_plant"] = None
            S["bot_act_retry"] = now + ACT_RETRY_SECONDS
            note(f"bot {c:#x} stops planting at {site}: enemy in sight")
            return on_trigger(_trigger_payload("check_cancel_install_dem_" + site, bytes(bot["id"])), now)
        bot["hold_until"] = now + 0.5
        bot["path"] = []
        bots.keep_acting(c, now)
        if now - pl < PLANT_SECONDS:
            return []
        S["bot_plant"] = None
        note(f"bot {c:#x} planted at {site}")
        # the gun back first (official: the planter's f3 12-14 ~0.2 s before install_dem)
        return bots.bomb_out_of_hand(c) + on_trigger(_plant_payload("check_finish_install_dem_", site,
                                                                     PLANT_FINISH_BODIES, bot), now)
    if not _can_act(bot) or _dist2(bot.get("pos"), spot) > BOT_PLANT_RADIUS:
        return []
    seen = bot.get("last_seen")
    near_fight = bot.get("target") is not None and not (seen and bots.carrier_keeps_going(bot, seen[0]))
    if breaks and (near_fight or now < S.get("bot_act_retry", 0.0)):
        return []                  # fighting first: the plant again once it's clear (a far enemy: not, carrier_run)
    # it plants from the official spot itself, which is outside the desk:
    # 60 cm from it on the side the bot came from put a bot that came round
    # the far side inside the desk (Oct 30)
    bot["pos"] = _off_desks([spot[0], spot[1], spot[2]])
    S["bot_plant"] = now
    bot["hold_until"] = now + 0.5
    bot["path"] = []
    note(f"bot {c:#x} starts planting at {site}")
    return (on_trigger(_plant_payload("check_start_install_dem_", site, PLANT_START_BODIES, bot), now)
            + bots.bomb_in_hand(c))


# Roles (Nov 9, a player testing with one enemy bot):
# with the shared objective alone, the defenders before the plant, and every
# bot while a player carried the bomb, had none and hunted the players. Now
# (bots._objective_for) the bot carrying the bomb heads for its site on every
# route, and until the bomb is planted the defending bots hold a bomb site
# (S["guard_site"], picked each round), most routes within DEFEND_RADIUS of
# its plant spot. Once it is planted everyone has the bomb as before.
# match_settings "snd_roles": false goes back.
DEFEND_RADIUS = 1200.0
DEFEND_BIAS = 0.7


def _roles() -> None:
    from . import bots
    on = bots._STATE.get("snd_roles", True)
    planted = S.get("planted_at") is not None
    site = S.get("bot_site")
    spot = _sites().get(site) if site else None
    c = S.get("carrier")
    fetch = _fetcher(time.monotonic()) if (on and not planted and c is None) else None
    for ent, b in list(bots._STATE.get("bots", {}).items()):
        want = list(spot) if (on and not planted and ent == c and spot is not None) else None
        if want is not None and bots._STATE.get("snd_carrier_first"):
            b["carrier_run"] = True        # far enemies don't stop it (bots.carrier_keeps_going)
        else:
            b.pop("carrier_run", None)
        if fetch is not None and ent == fetch[0]:
            want = list(fetch[1])          # the bot sent for the bomb lying on the ground
            b["focus_radius"] = FETCH_GOAL_RADIUS
        else:
            b.pop("focus_radius", None)
        if want is not None:
            b.pop("rescue", None)          # the bomb first
        elif b.get("rescue") is not None:
            # on its way to a knocked teammate (login_flow._knock_rescue: its "focus"). (Dec 23, a player in Search and
            # Destroy Hardcore) this took the errand and the route from it again
            # five times a second, so nobody arrived who wasn't there already.
            continue
        if b.get("focus") != want:
            b["focus"] = want
            b["path"] = []                 # a new route now
    guard = _sites().get(S.get("guard_site")) if S.get("guard_site") else None
    if on and not planted and guard is not None:
        bots._STATE["objectives"] = {1 - attack_team(): {"pos": list(guard), "bias": DEFEND_BIAS,
                                                         "radius": DEFEND_RADIUS}}
    else:
        bots._STATE["objectives"] = {}


# A bomb on the ground goes to one bot (Nov 20). Once the attacking players' head start (BOTS_LEAVE_BOMB_S) or a drop's lock is over, the shared
# objective drew only some of the attackers' new routes there, routes that end anywhere within OBJECTIVE_RADIUS of it,
# and the pickup needs BOT_PICKUP_RADIUS. Now the nearest living attacking bot goes for it on every route (its
# "focus", as the carrier's site), and takes it within FETCH_RADIUS. bots._STATE "snd_bomb_fetch" (match_settings
# "snd_bomb_fetch"). A player: a report (it took it within 3.8 m, wherever its route
# into the objective's 3.3 m ended): the fetcher's route now ends at the nav node nearest the bomb (FETCH_GOAL_RADIUS,
# bot "focus_radius"), and it takes it within FETCH_RADIUS, or within FETCH_END_RADIUS once its route has ended there.
FETCH_RADIUS = 120.0
FETCH_END_RADIUS = 250.0
FETCH_GOAL_RADIUS = 100.0
FETCH_BLOCKED_RADIUS = 600.0         # "snd_fetch_last_leg": no straight way from its route's end (bots.bomb_leg_ok)


def _fetcher(now: float):
    """(bot entity, bomb position) of the bot sent for the bomb lying on the ground, or None."""
    from . import bots
    if not bots._STATE.get("snd_bomb_fetch", False):
        S["fetcher"] = None
        return None
    obj, pos = S.get("bomb_obj"), S.get("bomb_drop_pos")
    if (S.get("phase") != "live" or obj is None or pos is None or now - S.get("dropped_at", -1e9) < DROP_PICKUP_LOCK
            or now < S.get("bots_wait_until", 0.0)):
        S["fetcher"] = None
        return None
    bots_now = bots._STATE.get("bots", {})
    cur = S.get("fetcher")
    b = bots_now.get(cur) if cur is not None else None
    if b is None or not _can_act(b) or b.get("team", 0) != attack_team():
        near = sorted((_dist2(q.get("pos"), pos), ent) for ent, q in bots_now.items()
                      if q.get("team", 0) == attack_team() and _can_act(q) and q.get("pos") is not None)
        S["fetcher"] = cur = near[0][1] if near else None
    return (cur, pos) if cur is not None else None


def clear_roles() -> None:
    from . import bots
    bots._STATE["objectives"] = {}
    for b in list(bots._STATE.get("bots", {}).values()):
        b.pop("focus", None)


def _off_desks(pos) -> list:
    """pos, or the nearest spot beside the bomb-site desk it falls in."""
    from . import hazards
    for box in hazards.desks(S.get("map")):
        pos = box.push_out(pos)
    return pos


def _dist2(pos, spot) -> float:
    if pos is None or spot is None or abs(pos[1] - spot[1]) > 250:
        return float("inf")
    return ((pos[0] - spot[0]) ** 2 + (pos[2] - spot[2]) ** 2) ** 0.5


def _plant_payload(prefix: str, site: str, templates: dict, bot: dict) -> bytes:
    template = templates.get(site) or templates["a"]
    body = bytearray(template.replace(_TEMPLATE_PID, bytes(bot["id"])))
    body[4] = _site_byte(site)
    if prefix.startswith("check_finish"):
        body[4 + BODY_TEAM] = int(bot.get("team", attack_team())) & 0xFF     # the planter's team
    return _trigger_payload(prefix + site, bytes(body))


def _bot_defuse_body(planted: bytes, pid: bytes, done: bool) -> bytes:
    """What a defending player's game sends for its defuse, for a bot:
    check_start_defuse_bomb (done False) or check_defuse_bomb (True)."""
    c4 = _defusing(_set(planted, BODY_DEFUSER, pid), True)
    if done:
        c4 = _set(c4, BODY_TEAM, bytes([1 - planted[BODY_TEAM] if planted[BODY_TEAM] in (0, 1) else 1 - attack_team()]))
        c4 = _with_state(_set(c4, BODY_ACTOR, pid), STATE_DEFUSING)
    return pid + c4


def _start_team(p) -> int:
    """A real player's side at a round's start. Dec 6 (a player; Dec 5: round 1 had no bomb on the ground, rounds 2+ did): at
    round 1's start the player hasn't moved yet, so the bots' table could still hold the default side (EDEN) or the
    last match's, and the attacking player wasn't counted: the bomb went to an attacking bot or nowhere. The side
    join_match gave the player (player.team) comes first. "snd_start_team": false = as before."""
    t = getattr(p, "team", None)
    if t is not None and _setting("snd_start_team", True):
        try:
            return int(t)
        except (TypeError, ValueError):
            pass
    return _player_team(p.entity)


def _player_team(entity: int) -> int:
    from . import bots
    b = bots._STATE.get("bots", {}).get(entity)
    if b is not None and entity not in bots._PLAYERS:
        return b.get("team", 0)
    return bots._PLAYERS.get(entity, {}).get("team", 1)


# for Search and Destroy (Dec 17; Secure Point's fix passed a tester's PC retest: Victory,
# 3:0, the board with 3, the highlight alone). The round that wins the match had either no c6 (the board and tally one
# round short, Nov 21) or, with "snd_last_round_result", a normal c6 whose round board (0x14030ac80 sets the board's
# timer when byte 11 is 0) ran under the match end's own board cycle (e1 -> 0x140310af0). The board and the tally read
# the round score at room info +0x344/+0x354, which only c6 writes. Now: the victory screen at the round's end with
# 3b 0c, as the official recordings (8 of 8 S&D match ends: 3b 0c and 3b 0e in the same moment, 3b 10 227-396 ms
# later, then the 51), and just before it a c6 with byte 11 = 1: the round score is set, no round board starts. (The
# recordings hold no c6 at all, in any round or mode, so they can't say whether the official last round had one.)
# Match setting "snd_official_match_end": true (default); false = as before ("snd_last_round_result" decides).
def official_match_end() -> bool:
    try:
        from . import login_flow
        return login_flow.match_settings().get("snd_official_match_end", True) is not False
    except Exception:
        return True


# (Dec 17) the one S&D-only message left in the match end is the last
# round's c6 (byte 11 = 1). Its handler (0x14030ac80) also plays the round result in the round-result view and sets
# scene +0xd8 bit 8, which the match end's ceremony (0x140310af0) later turns into one round board. A trial
# of where (or whether) it goes. Match setting "snd_last_round_score":
#   "c6"    (default, unset or anything else) as now: 3b 0c, the score c6, 3b 0e
#   "first" the score c6 before 3b 0c: c6, 3b 0c, 3b 0e
#   "none"  no c6: UpdateTeamScore 3e with the rounds won, 3b 0c, 3b 0e. 3e writes the team score at room info +0x314;
#           the round-mode board and tally read +0x344/+0x354, which only c6 writes (scp.py note), so with "none" the
#           board/tally will most likely show the winner one round short (the Nov 21 bug): a test of the bars only.
LAST_ROUND_SCORE_MODES = ("c6", "first", "none")


def last_round_score_mode() -> str:
    try:
        from . import login_flow
        v = login_flow.match_settings().get("snd_last_round_score", "c6")
    except Exception:
        return "c6"
    return v if v in LAST_ROUND_SCORE_MODES else "c6"


def official_end_msgs(winner: int, reason: int) -> list[bytes]:
    """The messages at the round that wins the match (snd_official_match_end on), per snd_last_round_score."""
    mode = last_round_score_mode()
    if mode == "none":
        return [score_msg(), b"\x3b\x0c", b"\x3b\x0e"]
    c6 = last_round_score_msg(winner, reason)
    if mode == "first":
        return [c6, b"\x3b\x0c", b"\x3b\x0e"]
    return [b"\x3b\x0c", c6, b"\x3b\x0e"]


def last_round_score_msg(winner: int, reason: int) -> bytes:
    """The last round's c6 with its board timer off (byte 11 = 1)."""
    m = bytearray(finish_round_msg(winner, reason, last=True))
    m[11] = 1
    return bytes(m)


def _alive(team: int) -> tuple[int, int]:
    """(alive, members) on a team, bots and players."""
    from . import bots
    alive = members = 0
    for b in bots._STATE.get("bots", {}).values():
        if b.get("team", 0) == team:
            members += 1
            alive += b.get("hp", 0) > 0
    for p in bots._PLAYERS.values():
        if p.get("team", 1) == team:
            members += 1
            alive += not p.get("dead")
    return alive, members


def _end_round(winner: int, reason: int, now: float) -> list[bytes]:
    from . import bots
    if S.get("phase") != "live":
        return []                      # already over: a round ends once
    if winner in (0, 1):
        S["score"][winner] = S["score"].get(winner, 0) + 1
    S["phase"] = "ended"
    S["ended_at"] = now
    S["planted_at"] = None
    S["loop_at"] = None
    S["bomb_pos"] = None
    S["bot_defuser"] = None
    S["human_defuse"] = None
    S["defuse_starts"] = S["early_defuse"] = S["plant_starts"] = S["early_plant"] = None
    bots._STATE["objective"] = None
    clear_roles()
    # nothing of this round's bomb is left to drop or pick up (kills still
    # land in the 6 s before the next round)
    S["carrier"] = None
    S["bomb_obj"] = None
    bots._STATE["paused"] = True
    note(f"round {S.get('round')} end: team {winner} wins (reason {reason}), score {S['score']}")
    if match_won():
        if official_match_end():
            # the score (c6, no round board) and the victory screen at once, 3b 10 0.3 s later (tick)
            S["phase"] = "finishing"
            S["finish_at"] = now + FINAL_SCREEN_SECONDS
            return official_end_msgs(winner, reason)
        if last_round_result():
            # its round result first, as every other round's (the round
            # score the Tab board and the result tally show is FinishRound
            # c6's alone), then the victory screen (tick: "ended" ->
            # 3b 0e, 3b 10 FINAL_SCREEN_SECONDS later)
            S["final_result"] = True
            return [b"\x3b\x0c", finish_round_msg(winner, reason, last=True)]
        # The round that wins the match: straight to the victory screen
        # (official, 209 Search and Destroy endings: 3b 0c and 3b 0e
        # together, 3b 10 0.3 s later, then FinishGame; no FinishRound c6).
        # Ours sent the round result c6, then 3b 0e 6 s later and the
        # podium 4 s after that, so the round's highlight played on over
        # the victory screen (Oct 26).
        S["phase"] = "finishing"
        S["finish_at"] = now + FINAL_SCREEN_SECONDS
        return [b"\x3b\x0c", b"\x3b\x0e"]
    return [b"\x3b\x0c", finish_round_msg(winner, reason)]


def on_trigger(payload: bytes, now: float | None = None) -> list[bytes]:
    """A client ActTrigger 98: answer the SND bomb triggers."""
    with _ROUND_LOCK:
        return _on_trigger(payload, now)


# Who may say what about the bomb (Dec 24): the server took every bomb message as it came, whoever's number was
# in it, so an attacker could defuse, and anybody from the other end of the map. Now a player speaks only for themselves,
# plants as an attacker with the bomb, defuses as a defender, alive, and has been at the place a moment ago. From the
# official recordings (101 bomb messages): a plant at most 3.6 m from the site's spot, a defuse 3.5 m from where the
# planter stood, planter and defuser always on different sides, a game's own messages always with its player's number.
# Wider than that on purpose: the message comes by TCP, the position by UDP, and either can be late.
# Match setting "snd_trigger_checks" (on; false = as before).
NEAR_SITE_CM = 1000.0
NEAR_DESK_SITE_CM = 1500.0        # a site whose spot is worked out from its desk (_desk_sites): up to 5.4 m off
NEAR_BOMB_CM = 800.0
NEAR_KEPT_S = 10.0                # at the place this recently is enough (a message that waited on a frozen line)
NEAR_RUN_CM_S = 1000.0            # and this much further for every second their position is old
NEAR_EVERY_S = 0.25


def _near_places() -> dict:
    """{"a" / "b": [(plant spot, reach)]} before the plant; after it {"bomb": where the planter stood, or the site's spot
    (the planter's position can have been an old one)}."""
    known = map_data().get("sites") or {}
    sites = {k: [(v, NEAR_SITE_CM if known.get(k) else NEAR_DESK_SITE_CM)] for k, v in _sites().items() if v}
    if S.get("planted_at") is None:
        return sites
    if not S.get("bomb_pos"):
        return {}
    return {"bomb": [(S["bomb_pos"], NEAR_BOMB_CM)] + sites.get(S.get("site"), [])}


def _is_near(entity: int, spots: list, now: float) -> bool:
    """Is this player at one of the spots, as far as is known? Yes when their game never said where they are."""
    from . import bots
    q = bots._PLAYERS.get(entity) or {}
    pos, at = q.get("pos"), q.get("t")
    if pos is None or at is None:
        return True
    more = NEAR_RUN_CM_S * max(0.0, now - at)
    return any(math.dist([float(v) for v in pos[:3]], [float(v) for v in spot[:3]]) <= reach + more
               for spot, reach in spots)


def _note_near(players, now: float) -> list[bytes]:
    """Remembers when each player was last at a place a bomb message can come from (every NEAR_EVERY_S)."""
    from . import bots
    if 0.0 <= now - S.get("near_noted", -1e9) < NEAR_EVERY_S:
        return []
    S["near_noted"] = now
    near = {k: t for k, t in (S.get("near") or {}).items() if now - t <= NEAR_KEPT_S}
    places = _near_places()
    for p in players:
        ent = bots.current_entity(p.entity)
        near.update({(ent, where): now for where, spots in places.items() if _is_near(ent, spots, now)})
    S["near"] = near
    return []


def trigger_refused(player, team: int, payload: bytes, now: float | None = None) -> str:
    """Why this bomb message from a player's game doesn't count, or "" (also for every message that isn't one). player:
    matchstate's, None for a connection that isn't in the match."""
    if not active() or len(payload) < 3:
        return ""
    name = payload[2:2 + payload[1]].decode("latin1", "replace")
    prefix = next((k for k in REPLY if name.startswith(k)), None)
    if prefix is None or _setting("snd_trigger_checks", True) is False:
        return ""
    from . import bots
    now = time.monotonic() if now is None else now
    actor, plant = payload[2 + payload[1]:][:4], "install_dem" in prefix
    with _ROUND_LOCK:
        if _bomb_stale(prefix):
            return ""                                       # (left out by _on_trigger, with its note)
        if player is None:
            return "not in the match"
        if actor != struct.pack("<I", int(player.account_id) & 0xFFFFFFFF):
            return "somebody else's number"
        if len(payload) - 2 - payload[1] > BOMB_BODY_MOST:
            return "too long"                   # the answer to everyone has these bytes and this name in it
        if name[len(prefix):] not in PLANT_FINISH_BODIES:
            return "no such site"
        if prefix.startswith(("check_cancel_", "leave_")):
            # letting go, dead or alive; but it puts the bomb back for everybody, so not while only others are at it
            starts = S.get("plant_starts" if plant else "defuse_starts") or {}
            return "somebody else is at it" if starts and actor not in starts else ""
        if team != (attack_team() if plant else 1 - attack_team()):
            return "wrong side"
        mine = bots.current_entity(player.entity)
        if (bots._PLAYERS.get(mine) or {}).get("dead"):
            return "dead"
        c, where = S.get("carrier"), "bomb"
        if plant:
            where = name[len(prefix):]
            if where not in PLANT_FINISH_BODIES:
                return "no such site"
            if c is None or bots.current_entity(c) != mine:
                return "hasn't the bomb"
        spots = _near_places().get(where)
        if not spots or _is_near(mine, spots, now) or now - (S.get("near") or {}).get((mine, where), -1e9) <= NEAR_KEPT_S:
            return ""
        return "too far away"


def on_player_trigger(player, team: int, payload: bytes) -> tuple[list[bytes], str]:
    """on_trigger for a message from a player's game: (the messages, "") or ([], why it doesn't count)."""
    with _ROUND_LOCK:                                       # (the round can't change between the check and the message)
        why = trigger_refused(player, team, payload)
        return ([], why) if why else (on_trigger(payload), "")


def _bomb_stale(prefix: str) -> bool:
    """A bomb trigger that no longer fits the round. A game sends leave_defuse_bomb_ when its player leaves the bomb's
    spot, and the next round's respawn takes the defuser away from it: ours answered with the last round's planted bomb
    (c4, state planted) to everyone, right after the round's reset, so the new round began with a bomb already down
    (Dec 21). Same for a plant given up after the bomb went down: its reset took the planted bomb away."""
    if S.get("phase") != "live":
        return True
    planted = S.get("planted_at") is not None
    return planted if "install_dem" in prefix else not planted


def _on_trigger(payload: bytes, now: float | None = None) -> list[bytes]:
    if not active() or len(payload) < 3:
        return []
    now = time.monotonic() if now is None else now
    n = payload[1]
    name = payload[2:2 + n].decode("latin1", "replace")
    body = payload[2 + n:]
    prefix = next((k for k in REPLY if name.startswith(k)), None)
    if prefix is None:
        return []
    site = name[len(prefix):]
    note(f"trigger {name} ({len(body)} bytes body)")
    body = _game_body(site, body)
    if _bomb_stale(prefix):
        note(f"trigger {name} left out: phase {S.get('phase')}, planted {S.get('planted_at') is not None}")
        return []
    reply = REPLY[prefix]
    reply = reply.format(site) if "{}" in reply else reply + site
    c4body = body[4:]
    is_bomb = c4body[1:8] == BOMB_OBJECT
    out = []
    if _defuse_too_soon(prefix, payload, body[:4], now) or _plant_too_soon(prefix, payload, body[:4], now):
        return []
    _note_human_defuse(prefix, body[:4], now)
    if prefix == "check_finish_install_dem_":
        if S.get("phase") != "live" or S.get("planted_at") is not None:
            return []
        planter = body[:4]
        S["planted_at"] = now
        S["planter_pid"] = struct.unpack_from("<I", planter)[0]
        S["bomb_pos"] = _pos_of_pid(struct.unpack_from("<I", planter)[0])
        S["bot_defuser"] = None
        S["carrier"] = None          # planted: nobody carries it any more
        S["bomb_obj"] = None
        S["site"] = site
        c4body = _set(c4body, BODY_STAMP, struct.pack("<I", _server_ms()))
        S["bomb_body"] = c4body
        S["loop_at"] = now + LOOP_DELAY_SECONDS
        planted = _with_state(c4body, planted_state())
        S["planted_body"] = planted
        # Order of the replays: bomb object (planted), GameModeInfo with the
        # bomb clock, the site triggers (bomb model, light, sound), install_dem.
        out.append(b"\xc4" + c4body)
        out.append(mode_info(now))
        for i, (tname, tbody) in enumerate(_site_triggers(site, "plant")):
            out.append(_trigger(tname, (bytes(4) if i == 0 else planter) + tbody))
        out.append(_trigger(reply, bytes(4) + planted))
        return out + _team_points(attack_team(), REWARD_TEAM_PLANT, struct.unpack_from("<I", planter)[0])
    if prefix == "check_defuse_bomb_":
        if S.get("phase") != "live" or S.get("planted_at") is None:
            return []
        defused = _defusing(_with_state(c4body, STATE_DEFUSED), False)
        out.append(_trigger(reply, bytes(4) + defused))
        if is_bomb:
            out.append(b"\xc4" + defused)
        return out + _team_points(1 - attack_team(), REWARD_TEAM_DEFUSE) + _end_round(1 - attack_team(), REASON_DEFUSE, now)
    if reply.startswith("cancel_install_dem_"):
        # reset_object_state: the bomb object goes back to "nothing planted"
        # (state 0) so the next plant is allowed; the replays send the reset
        # body with the site byte kept.
        reset = bytearray(BOMB_RESET[1:])
        reset[0] = _site_byte(site)
        out.append(_trigger(reply, body[:4] + bytes(reset)))
        out.append(b"\xc4" + bytes(reset))
        return out
    if reply.startswith("cancel_defuse_bomb_") and S.get("planted_body"):
        # back to the planted bomb, the defuser's id cleared but the two
        # "being defused" bytes kept (official, every cancel_defuse in the
        # replays: +91 / +100 stay 1 in its body and the c4 after it, until
        # the defuse_bomb that clears them). Ours sent the plant's body with
        # them at 0, and the bomb music stopped as if it had been defused
        # (Oct 31)
        back = _defusing(_set(S["planted_body"], BODY_DEFUSER, bytes(4)), True)
        S["planted_body"] = back
        out.append(_trigger(reply, body[:4] + back))
        out.append(b"\xc4" + back)
        return out
    out.append(_trigger(reply, body))
    if is_bomb:
        out.append(b"\xc4" + c4body)
    return out


# (Dec 8, the original mode script: gamemode_snd.lua team_add_point_by_install_bomb / _defuse_bomb ->
# lua_call_add_team_reward(team, DEF_VALUE_TEAM_POINT_INSTALL 25, DEF_VALUE_TEAM_POINT_DEFUSE 25 ...)) a plant or a
# defuse scores for the whole team. Official S&D recordings (11): after install_dem the recorder's RewardInfo cd
# 43/44 +50 (8 plants), after defuse_bomb cd 43/43 +50 (4), the planter's own cd 29/44 +100 (the one plant the
# recorder made), with the ContributionPoint scores going up by as much. Ours gave nothing.
# Setting snd_team_points (UNDO: false).
REWARD_TEAM_PLANT = (43, 44)
REWARD_TEAM_DEFUSE = (43, 43)
REWARD_PLANTER = (29, 44)
TEAM_POINTS = 50
PLANTER_POINTS = 100


def _team_points(team: int, kind_reason, planter_pid: int | None = None) -> list[bytes]:
    """+TEAM_POINTS (and the planter's +PLANTER_POINTS) on every member's score, the popup to the players, the
    new ContributionPoints."""
    if not _setting("snd_team_points", True):
        return []
    from . import bots
    out: list[bytes] = []
    try:
        with bots._STATE["lock"]:
            ents = [e for e, p in bots._PLAYERS.items() if p.get("team") == team]
            ents += [e for e, b in (bots._STATE.get("bots") or {}).items()
                     if b.get("team") == team and e not in bots._PLAYERS]
        hook = bots._STATE.get("capture_reward_hook")
        for e in ents:
            # the planter's own reward only, not also the team's report (Dec 17; the one official plant the
            # recorder made shows its cd 29/44 +100)
            if planter_pid is not None and bots._PIDS.get(e) == planter_pid:
                gets = [(REWARD_PLANTER, PLANTER_POINTS)]
            else:
                gets = [(kind_reason, TEAM_POINTS)]
            gets = [(kr, bots.room_points(pts)) for kr, pts in gets]   # a room's Battle Points ratio
            with bots._STATE["lock"]:
                st = bots._STATS.setdefault(bots._stat_key(e), {"kills": 0, "deaths": 0, "score": 0})
                for _kr, pts in gets:
                    st["score"] = st.get("score", 0) + pts
                    st["objective"] = st.get("objective", 0) + pts
            if hook is not None and e in bots._PLAYERS:
                for kr, pts in gets:
                    try:
                        hook(e, bots.reward_msg(kr, pts))
                    except Exception:
                        pass
            out += bots.contribution(e)
    except Exception as exc:
        note(f"team points: {exc!r}")
    return out


# The bomb going off (Dec 17): reward_trigger.lua demolition: RewardType_Mod_Explosion (42), 100 points; the
# official S&D recording 68.rep, the recorder's own plant: cd 29/44 +100 at the plant, then cd 27/42 +200 when it went
# off (S&D's contribution_point_rate 2, as PLANTER_POINTS). Ours gave nothing at the explosion. To the planter (a real
# player still in the match), on their score too. Setting snd_demolition_reward (off unless set).
REWARD_DEMOLITION = (27, 42)
DEMOLITION_POINTS = 200


def _demolition_points(planter_pid) -> list[bytes]:
    if planter_pid is None or not _setting("snd_demolition_reward", False):
        return []
    from . import bots
    try:
        ent = next((e for e, pid in list(bots._PIDS.items()) if pid == planter_pid and e in bots._PLAYERS), None)
        if ent is None:
            return []
        pts = bots.room_points(DEMOLITION_POINTS)      # a room's Battle Points ratio
        with bots._STATE["lock"]:
            st = bots._STATS.setdefault(bots._stat_key(ent), {"kills": 0, "deaths": 0, "score": 0})
            st["score"] = st.get("score", 0) + pts
            st["objective"] = st.get("objective", 0) + pts
        hook = bots._STATE.get("capture_reward_hook")
        if hook is not None:
            hook(ent, bots.reward_msg(REWARD_DEMOLITION, pts))
        return bots.contribution(ent)
    except Exception as exc:
        note(f"demolition points: {exc!r}")
        return []


def _defuse_too_soon(prefix: str, payload: bytes, actor: bytes, now: float) -> bool:
    """Keeps when each player's defuse began; True for a finish that comes too soon after it (DEFUSE_MIN_SECONDS): it is
    put by for _early_defuse."""
    starts = S.get("defuse_starts") or {}
    if prefix == "check_start_defuse_bomb_":
        S["defuse_starts"] = {actor: now, **starts}         # (said again without letting go: the first one counts)
    elif prefix in ("check_cancel_defuse_bomb_", "leave_defuse_bomb_"):
        S["defuse_starts"] = {a: t for a, t in starts.items() if a != actor}
        if (S.get("early_defuse") or (None,))[0] == actor:
            S["early_defuse"] = None
    elif prefix == "check_defuse_bomb_":
        try:
            least = float(_setting("snd_defuse_min_s", DEFUSE_MIN_SECONDS))
        except (TypeError, ValueError):
            least = DEFUSE_MIN_SECONDS
        began = starts.get(actor)
        if began is None:                                   # no start at all: it counts from now
            S["defuse_starts"] = {**starts, actor: now}
            began = now
        if now - began < least:
            if S.get("early_defuse") is None:
                S["early_defuse"] = (actor, began + least, payload)
                S["human_defuse"] = (actor, began)          # theirs until then: no bot starts one
                note(f"defuse by {struct.unpack('<I', actor)[0]} done after {now - began:.2f} s: counts at {least:g} s")
            return True
    return False


def _plant_too_soon(prefix: str, payload: bytes, actor: bytes, now: float) -> bool:
    """_defuse_too_soon for a plant (PLANT_MIN_SECONDS), put by for _early_plant with the spot the planter stands on."""
    starts = S.get("plant_starts") or {}
    if prefix == "check_start_install_dem_":
        S["plant_starts"] = {actor: now, **starts}
    elif prefix in ("check_cancel_install_dem_", "leave_install_dem_"):
        S["plant_starts"] = {a: t for a, t in starts.items() if a != actor}
        if (S.get("early_plant") or (None,))[0] == actor:
            S["early_plant"] = None
    elif prefix == "check_finish_install_dem_":
        try:
            least = float(_setting("snd_plant_min_s", PLANT_MIN_SECONDS))
        except (TypeError, ValueError):
            least = PLANT_MIN_SECONDS
        began = starts.get(actor)
        if began is None:                                   # no start at all: it counts from now
            S["plant_starts"] = {**starts, actor: now}
            began = now
        if now - began < least:
            if S.get("early_plant") is None:
                pid = struct.unpack("<I", actor)[0]
                S["early_plant"] = (actor, began + least, payload, _pos_of_pid(pid))
                note(f"plant by {pid} done after {now - began:.2f} s: counts at {least:g} s")
            return True
    return False


def _early_plant(players, now: float) -> list[bytes]:
    """The plant that was done too soon (_plant_too_soon), once its time is up. The planter dead or gone before that: given
    up for them (their game, done with it, says nothing more), so the next one can plant."""
    e = S.get("early_plant")
    if e is None:
        return []
    from . import bots
    pid = struct.unpack("<I", e[0])[0]
    ents = [x for x, q in list(bots._PIDS.items()) if q == pid]
    here = ({bots.current_entity(x) for x in ents} | set(ents)) & {p.entity for p in players}
    if ents and all((bots._PLAYERS.get(x) or {}).get("dead") for x in here):
        name, body = e[2][2:2 + e[2][1]].decode("latin1", "replace"), e[2][2 + e[2][1]:]
        note(f"planter {pid} {'dead' if here else 'gone'}: plant given up")
        return _on_trigger(_trigger_payload(name.replace("check_finish_", "check_cancel_"), body), now)
    if now < e[1]:
        return []
    S["early_plant"] = None
    out = _on_trigger(e[2], now)
    if out:
        if e[3] is not None:
            S["bomb_pos"] = e[3]                            # (they may have walked on)
        try:
            from . import login_flow
            login_flow.bomb_progress_of(pid, e[2])
        except Exception as exc:
            note(f"plant progress: {exc!r}")
    return out


def _early_defuse(players, now: float) -> list[bytes]:
    """The defuse that was done too soon (_defuse_too_soon), once its time is up."""
    e = S.get("early_defuse")
    if e is None or now < e[1]:
        return []
    S["early_defuse"] = None
    from . import bots
    pid = struct.unpack("<I", e[0])[0]
    ents = [x for x, q in list(bots._PIDS.items()) if q == pid]
    if ents:
        here = ({bots.current_entity(x) for x in ents} | set(ents)) & {p.entity for p in players}
        if all((bots._PLAYERS.get(x) or {}).get("dead") for x in here):
            return []                                       # dead or gone (_human_defuser_gone frees the bomb)
    out = _on_trigger(e[2], now)
    if out:
        try:
            from . import login_flow
            login_flow.bomb_progress_of(pid, e[2])
        except Exception as exc:
            note(f"defuse progress: {exc!r}")
    return out


def _note_human_defuse(prefix: str, actor: bytes, now: float) -> None:
    """Who is defusing: a player's start holds the bomb for them (a bot
    that was at it gives way), their cancel or the defuse lets it go."""
    d = S.get("bot_defuser")
    if prefix == "check_start_defuse_bomb_":
        if d is None or d[1] != actor:
            S["human_defuse"] = (actor, now)
            if d is not None:
                S["bot_defuser"] = None          # a player took the defuse over
                note(f"bot {d[0]} gives the defuse to a player")
    elif prefix in ("check_cancel_defuse_bomb_", "leave_defuse_bomb_"):
        h = S.get("human_defuse")
        if h is not None and h[0] == actor:
            S["human_defuse"] = None
    elif prefix in ("check_defuse_bomb_", "check_finish_install_dem_"):
        S["human_defuse"] = None


def _pos_of_pid(pid: int):
    """Where the player (or bot) with this player id is, or None."""
    from . import bots
    with bots._STATE["lock"]:
        for ent, q in list(bots._PIDS.items()):
            if q == pid:
                pos = (bots._PLAYERS.get(bots.current_entity(ent)) or bots._PLAYERS.get(ent) or {}).get("pos")
                if pos is not None:
                    return [float(v) for v in pos]
        for b in bots._STATE.get("bots", {}).values():
            if b.get("pos") is not None and bytes(b.get("id") or b"") == struct.pack("<I", pid):
                return [float(v) for v in b["pos"]]
    return None


def _bomb_dist(pos) -> float:
    bp = S.get("bomb_pos")
    if pos is None or bp is None:
        return float("inf")
    return ((pos[0] - bp[0]) ** 2 + (pos[2] - bp[2]) ** 2) ** 0.5 if abs(pos[1] - bp[1]) <= 250 else float("inf")


def _trigger_payload(name: str, body: bytes) -> bytes:
    raw = name.encode("latin1")
    return b"\x98" + bytes([len(raw)]) + raw + body


def _bot_defuse(now: float) -> list[bytes]:
    """A defending bot at the planted bomb defuses it (see DEFUSE_SECONDS)."""
    from . import bots
    if S.get("phase") != "live" or S.get("planted_at") is None or S.get("bomb_pos") is None:
        return []
    site = S.get("site") or "a"
    planted = S.get("planted_body")
    if not planted:
        return []
    bots._STATE["objective"] = list(S["bomb_pos"])
    d = S.get("bot_defuser")
    if d is not None:
        ent, pid, t0 = d
        bot = bots._STATE.get("bots", {}).get(ent)
        broken = (bot is not None and bots._STATE.get("act_break_on_enemy", False) and not bot.get("acting"))
        if bot is None or not _can_act(bot) or _bomb_dist(bot.get("pos")) > BOT_DEFUSE_LEAVE or broken:
            S["bot_defuser"] = None
            if broken:
                S["bot_act_retry"] = now + ACT_RETRY_SECONDS      # an enemy in front of it (bots.combat_tick)
            note(f"bot {ent} defuse cancelled" + (": enemy in sight" if broken else ""))
            return (bots.bomb_out_of_hand(ent)
                    + on_trigger(_trigger_payload("check_cancel_defuse_bomb_" + site, pid + planted), now))
        bot["hold_until"] = now + 0.5
        bot["path"] = []
        bots.keep_acting(ent, now)
        if now - t0 < DEFUSE_SECONDS:
            return []
        S["bot_defuser"] = None
        note(f"bot {ent} defused the bomb at {site}")
        return (bots.bomb_out_of_hand(ent)
                + on_trigger(_trigger_payload("check_defuse_bomb_" + site, _bot_defuse_body(planted, pid, True)), now))
    h = S.get("human_defuse")
    if h is not None and now - h[1] < HUMAN_DEFUSE_HOLD:
        return []                      # a player is defusing it
    defend = 1 - attack_team()
    with bots._STATE["lock"]:
        near = [(_bomb_dist(b.get("pos")), ent, b) for ent, b in bots._STATE.get("bots", {}).items()
                if b.get("team") == defend and _can_act(b)]
    near = [x for x in near if x[0] <= BOT_DEFUSE_RADIUS]
    if bots._STATE.get("act_break_on_enemy", False):
        if now < S.get("bot_act_retry", 0.0):
            return []
        near = [x for x in near if x[2].get("target") is None]     # fighting first
    if not near:
        return []
    dist, ent, bot = min(near, key=lambda x: x[0])
    pid = bytes(bot["id"])
    if dist > BOT_DEFUSE_AT:
        bp, pos = S["bomb_pos"], bot["pos"]
        k = BOT_DEFUSE_AT / dist
        bot["pos"] = _off_desks([bp[0] + (pos[0] - bp[0]) * k, bp[1], bp[2] + (pos[2] - bp[2]) * k])
    else:
        bot["pos"] = _off_desks(list(bot["pos"]))
    S["bot_defuser"] = (ent, pid, now)
    bot["hold_until"] = now + 0.5
    bot["path"] = []
    note(f"bot {ent} starts defusing at {site}")
    return (on_trigger(_trigger_payload("check_start_defuse_bomb_" + site, _bot_defuse_body(planted, pid, False)), now)
            + bots.bomb_in_hand(ent, defuse=True))


def _guarded(what: str, fn, *args) -> list[bytes]:
    """fn(*args)'s messages; an error in it is noted (event log "snd") and costs that step alone. One in the bots'
    part of a tick kept the round's clock from ever being read, one bringing a single player back lost the whole
    round start (3b 0b, everyone's respawn): the round over, the next one never seen to begin."""
    try:
        return list(fn(*args) or [])
    except Exception as exc:
        t = time.monotonic()
        if t - _GUARD_NOTED.get(what, -1e9) >= 10.0:       # (a step that fails every tick: once per 10 s)
            _GUARD_NOTED[what] = t
            note(f"{what} failed: {type(exc).__name__} {exc}")
            hook = ERROR_HOOK
            if hook is not None:
                try:
                    hook("snd " + what, exc)
                except Exception:
                    pass
        return []


_GUARD_NOTED: dict = {}
ERROR_HOOK = None            # login_flow: _log_error, so a failed step is in the event log (server_error)


def _human_defuser_gone(players, now: float) -> list[bytes]:
    """The player who was defusing left the match, or died and their game hasn't let go of the bomb: the defuse is
    given up for them, so the others' games (and the bots) can defuse it."""
    from . import bots
    h = S.get("human_defuse")
    if h is None or S.get("planted_body") is None:
        return []
    pid = struct.unpack("<I", h[0])[0]
    ents = [e for e, q in list(bots._PIDS.items()) if q == pid]
    if not ents:
        return []                     # not known here: HUMAN_DEFUSE_HOLD lets it go
    cur = {bots.current_entity(e) for e in ents} | set(ents)
    here = [e for e in cur if e in {p.entity for p in players}]
    if here and not all((bots._PLAYERS.get(e) or {}).get("dead") for e in here):
        S.pop("human_defuse_dead", None)
        return []
    if here:
        first = S.setdefault("human_defuse_dead", now)
        if now - first < 1.0:         # (their own game's cancel comes first)
            return []
    S.pop("human_defuse_dead", None)
    note(f"defuser {pid} {'dead' if here else 'gone'}: defuse given up")
    return _on_trigger(_trigger_payload("check_cancel_defuse_bomb_" + (S.get("site") or "a"),
                                        h[0] + S["planted_body"]), now)


def tick(players, revive_player, broadcast, now: float | None = None) -> list[bytes]:
    """Called many times a second from the match loop. revive_player(entity, pos)
    returns the messages that bring a player back at a spawn;
    broadcast(msgs) sends to everyone (bots' resurrections use it)."""
    with _ROUND_LOCK:
        return _tick(players, revive_player, broadcast, now)


def _tick(players, revive_player, broadcast, now: float | None = None) -> list[bytes]:
    from . import bots
    if not active():
        return []
    now = time.monotonic() if now is None else now
    phase = S["phase"]
    out: list[bytes] = []
    if phase == "live":
        if not bots.is_live():
            S["t0"] = now          # the round clock starts when the bots go
            return out
        if not has_bomb():
            return out + _elimination_tick(now)
        _guarded("roles", _roles)
        _guarded("near", _note_near, players, now)
        att = attack_team()
        planted = S.get("planted_at")
        c = S.get("carrier")
        if c is not None and planted is None:
            with bots._STATE["lock"]:
                cur = bots.current_entity(c)
                if (cur not in {p.entity for p in players} and cur not in bots._STATE.get("bots", {})
                        and S.get("carrier") == c):
                    out += _drop_bomb(cur)     # the carrier left the match
        if S.get("loop_at") is not None and now >= S["loop_at"]:
            S["loop_at"] = None
            for tname, tbody in _site_triggers(S.get("site") or "a", "loop"):
                out.append(_trigger(tname, bytes(4) + tbody))
        if planted is not None and now - planted >= S.get("bomb_ms", BOMB_MS) / 1000.0:
            body = _with_state(S.get("bomb_body") or (b"\x00" + BOMB_OBJECT + bytes(30)), STATE_DEMOLITION)
            out.append(_trigger("check_demolition_dem_" + (S.get("site") or "a"), bytes(4) + body))
            return out + _demolition_points(S.get("planter_pid")) + _end_round(att, REASON_INSTALL, now)
        if planted is None and now - S["t0"] >= S.get("round_ms", ROUND_MS) / 1000.0:
            return out + _end_round(1 - att, REASON_TIMEOUT, now)
        if planted is not None:
            out += _guarded("defuser gone", _human_defuser_gone, players, now)
            out += _guarded("early defuse", _early_defuse, players, now)
            if S.get("phase") == "live":
                out += _guarded("bot defuse", _bot_defuse, now)
            if S.get("phase") != "live":
                return out             # defused: the round is over
        else:
            out += _guarded("early plant", _early_plant, players, now)
            if S.get("planted_at") is None:
                out += _guarded("bot plant", _bot_plant, now)
        att_alive, att_n = _alive(att)
        def_alive, def_n = _alive(1 - att)
        if def_n and def_alive == 0:
            return out + _end_round(att, REASON_KILL, now)
        if att_n and att_alive == 0 and planted is None:
            return out + _end_round(1 - att, REASON_KILL, now)
        return out
    if phase == "ended":
        last = match_won()
        gap = (final_result_seconds() if (last and S.get("final_result"))
               else round_gap(ROUND_RESTART_SECONDS, not last and _side_changes_next()))
        if now - S["ended_at"] < gap:
            return out
        if match_won():
            S["phase"] = "finishing"
            S["finish_at"] = now + (FINAL_SCREEN_SECONDS if S.pop("final_result", False)
                                    else FINISH_DELAY_SECONDS)
            return [b"\x3b\x0e"]
        # a PUG pause (login_flow.pug_pause_lines): the next round waits, at most pause_s, or until !unpause
        if S.get("pause_next") is not None and not S.get("pause_until"):
            S["pause_until"] = now + float(S.get("pause_s") or 120.0)
            S["pause_next"] = None
            note(f"paused until {S['pause_until']:.0f}")
        if S.get("pause_until") and now < S["pause_until"]:
            return out
        S.pop("pause_until", None)
        return out + _next_round(players, revive_player, broadcast, now)
    if phase == "prepare":
        if now - S["prepare_at"] < prepare_seconds():
            return out
        S["phase"] = "live"
        S["t0"] = now
        bots._STATE["paused"] = False
        if S.get("round") == 1 and _setting("round_start_countdown", False) is True:
            return [b"\x3b\x0a", mode_info(now)] + _bomb_for(players)          # (official: no c5 0a in round 1)
        return [b"\x3b\x0a", mode_info(now), b"\xc5\x0a"] + _bomb_for(players)
    if phase == "finishing":
        if now < S["finish_at"]:
            return out
        S["phase"] = "done"
        bots._STATE["finished"] = True
        return [b"\x3b\x10"]
    return out


def _elimination_tick(now: float) -> list[bytes]:
    """A live round without the bomb: a side wiped out loses it; at the round
    clock the side with more alive wins (gamemode_rdm.lua round_time_out),
    equal is a draw."""
    a_alive, a_n = _alive(0)
    b_alive, b_n = _alive(1)
    if a_n and b_n and a_alive == 0 and b_alive == 0:
        return _end_round(DRAW, REASON_KILL, now)
    if a_n and a_alive == 0:
        return _end_round(1, REASON_KILL, now)
    if b_n and b_alive == 0:
        return _end_round(0, REASON_KILL, now)
    if now - S["t0"] >= S.get("round_ms", ROUND_MS) / 1000.0:
        winner = 0 if a_alive > b_alive else 1 if b_alive > a_alive else DRAW
        return _end_round(winner, REASON_TIMEOUT, now)
    return []


def _remember_spawns(players) -> None:
    """Spawn points per side at the start of the match. The recorded bots'
    own spawns can sit on the wrong side (they came from another team in the
    replay), so all points (the player's start and every bot's) are split
    into two groups by distance; the group with the player's start is
    team 1's side. When the sides swap (rounds 5-8, 13-16, ...) each team
    spawns at the other side's points; the bomb's spot stays."""
    from . import bots
    pts = []
    anchor = None
    for p in players:
        pl = bots._PLAYERS.get(p.entity, {})
        pos = pl.get("start") or pl.get("pos")
        if pos is not None:
            anchor = list(pos)
            pts.append(list(pos))
    for ent, b in sorted(bots._STATE.get("bots", {}).items()):
        if b.get("spawn") is not None:
            b.setdefault("home_spawn", list(b["spawn"]))
            pts.append(list(b["home_spawn"]))
    S["spawn_pools"] = _split(pts, anchor)
    note(f"spawn pools: team 1 side {S['spawn_pools'][1]}, team 0 side {S['spawn_pools'][0]}")


def _split(pts, anchor) -> dict:
    """Two-means on x/z: {1: points near the anchor's group, 0: the rest}."""
    if len(pts) < 2:
        return {0: list(pts), 1: list(pts)}
    def d2(a, b):
        return (a[0] - b[0]) ** 2 + (a[2] - b[2]) ** 2
    c1 = anchor or pts[0]
    c0 = max(pts, key=lambda p: d2(p, c1))
    for _ in range(10):
        g1 = [p for p in pts if d2(p, c1) <= d2(p, c0)]
        g0 = [p for p in pts if d2(p, c1) > d2(p, c0)]
        if not g0 or not g1:
            break
        c1 = [sum(p[i] for p in g1) / len(g1) for i in range(3)]
        c0 = [sum(p[i] for p in g0) / len(g0) for i in range(3)]
    if anchor is not None and anchor not in g1:
        g0, g1 = g1, g0
    return {1: g1 or list(pts), 0: g0 or list(pts)}


def _spawn_for(team: int, index: int):
    official = official_spawns(side(), team)
    if official:
        x, y, z = official[index % len(official)]
        lap = index // len(official)
        return [x + 60 * lap, y, z + 60 * lap]
    pools = S.get("spawn_pools") or {}
    use = team if side() == 0 else 1 - team
    pool = pools.get(use) or pools.get(team) or []
    if not pool:
        return None
    x, y, z = pool[index % len(pool)]
    lap = index // len(pool)                 # more players than points: step aside
    return [x + 60 * lap, y, z + 60 * lap]


def _next_round(players, revive_player, broadcast, now: float) -> list[bytes]:
    from . import bots
    from . import login_flow
    _guarded("map", login_flow.map_new_round, now)
    _guarded("breakables", login_flow.reset_breakables)
    if "spawn_pools" not in S:
        _guarded("spawn pools", _remember_spawns, players)
    prev_side = side()
    S["round"] += 1
    S["phase"] = "prepare"
    S["prepare_at"] = now
    S["planted_at"] = None
    S.pop("dropped_at", None)
    S["site"] = None
    S["bomb_body"] = None
    # nothing of the last round's bomb goes into this one
    for key in ("planted_body", "planter_pid", "human_defuse", "human_defuse_dead", "bot_defuser", "bomb_pos", "loop_at",
                "defuse_starts", "early_defuse", "plant_starts", "early_plant", "near"):
        S[key] = None
    S.pop("human_defuse_dead", None)
    swapped = 1 if side() != prev_side else 0
    note(f"round {S['round']} prepare: side {side()} swapped {swapped}")
    out = ([b"\x3b\x0b", b"\xc5" + bytes([side(), swapped])] + ([BOMB_RESET] if has_bomb() else [])
           + round_rows())
    counts = {0: 0, 1: 0}
    for p in players:
        team = bots._PLAYERS.get(p.entity, {}).get("team", 1)
        if team not in counts:
            # a room's spectator (team 5): in no team and nobody else's game, their camera goes on. counts[5] was a
            # KeyError that lost the whole round start for everyone, so no round ever followed one that ended with a
            # spectator in the match ("room_spectators" is on in the original settings)
            continue
        pos = _spawn_for(team, counts[team])
        counts[team] += 1
        out += _guarded("player back", _player_back, bots, p, pos, revive_player)
    for ent in sorted(bots._STATE.get("bots", {})):
        team = (bots._STATE["bots"].get(ent) or {}).get("team", 0)
        team = team if team in counts else 0
        spot = _spawn_for(team, counts[team])
        counts[team] += 1
        out += _guarded("bot back", _bot_back, bots, ent, spot, broadcast)
    _restart_map_chain(out, broadcast, now)
    return out


def _player_back(bots, p, pos, revive_player) -> list[bytes]:
    bots.reset_player(p.entity)
    return revive_player(p.entity, pos)


def _bot_back(bots, ent: int, spot, broadcast) -> list[bytes]:
    got: list[bytes] = []
    bots.set_spawn(ent, spot)
    bots.revive_bot(ent, got.extend, later=broadcast)
    return got


def _restart_map_chain(sent, broadcast, now: float) -> None:
    """The rest of the map's start chain after this round's reset rows
    (map_triggers.round_restart: Cruise's bar)."""
    from . import login_flow, map_triggers
    try:
        login_flow.map_round_rows(sent, now)
        st = login_flow.match_settings()
        if not (st.get("map_ambient", True) and st.get("map_triggers", True)):
            return              # as round_tick: the map's chains are off
        map_triggers.round_restart(map_triggers._S.get("map"), sent, login_flow._schedule, broadcast,
                                   login_flow.server_ms, now)
    except Exception as exc:
        note(f"round_restart: {exc!r}")


def final_scores() -> tuple[int, int]:
    sc = S.get("score", {})
    return sc.get(0, 0), sc.get(1, 0)


def decided() -> bool:
    """The match's last round is over: its victory screen is up, or its round
    result is (snd_last_round_result)."""
    ph, sc = S.get("phase"), S.get("score") or {}
    return ph == "finishing" or (ph == "ended" and bool(sc) and match_won(sc))
