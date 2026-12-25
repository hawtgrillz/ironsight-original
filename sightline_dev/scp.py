# SPDX-License-Identifier: AGPL-3.0-only
"""Secure Point (mode 14, gamemode_scp.lua / gamemode_scp.trg), and Pistol
Match (64, gamemode_pst.lua: the same rounds and zone, first to 2 round wins,
pistols only, no drones; its 12 official replays: 3b 0a / 0c rounds of 180 s,
the dom triggers, d0 with mode 64, FinishGame 2-0 / 2-1).

Traced from two players' 32 Secure Point replays:

  round live      3b 0a, d0 (round clock 180 s), c5 0a
  +20 s           the round's zone (one of scp_a/b/c, never the previous
                  round's) is switched on: TriggerObject c4 with the enable
                  word set, then ActTrigger 98 gen_domination_point (body 0)
  capture         the server tracks who stands in the zone (server-stand
                  triggers, update_time 500 ms) and sends ActTriggers
                  start_dom_X / conflict_dom_X / cancel_conflict_dom_X /
                  intercept_dom_X / leave_user_dom_X / cancel_dom_X when
                  people come and go, and check_dom_X every 500 ms while one
                  team holds it: score += 500 ms x rate (1 / 2 / 4 for 1 / 2 /
                  3+ of that team inside), positive for team 0 (NAF),
                  negative for team 1 (EDEN). The score stays when the zone
                  empties; the other team has to push it back.
  captured        |score| >= 100000: UpdateTeamScore 3e, check_complete_dom_X
                  (team id set, state 2), 3b 0c, do_dom_X every second
  time out        180 s: the team the score leans to wins the round (none
                  when it is 0), 3b 0c
  next round      5 s later: 3b 0b, c5 <side> <swapped> (sides alternate
                  every 2 rounds: 00 00, 01 01, 01 00, 00 01, ...), the three
                  zones reset, map reset, everyone back at a spawn, 3b 0a
  match end       first to 3 round wins: 3b 0c, 3b 0e, 3b 10, FinishGame 51
                  (u32 team 0 wins, u32 team 1 wins, u8 own team, u32 0,
                  u8 winning team)

Zone object state (38 bytes, the body of c4 and of every 98 after its u32
actor): u8 0, 7-byte object id, u8 team id (6 = none), u32 owner (player id
of user_index), u32 0, u32 state (0 free, 1 being taken, 2 taken), u32 flag,
i32 score, u32 owner team (user_data), u32 enabled, u8 0.
Respawn is on (5 s); kill drops and drones stay as in Team Deathmatch.
"""
from __future__ import annotations

import json as _json
import math
import os as _os
import random
import struct
import time

from . import matchstate

MODE = 14
FRN_MODE = 3                      # Front Line (frn.py) runs on this state too
DEM_MODE = 72                     # and the original Demolition (dem.py)
ROUND_MS = 180000                 # round_time
GEN_SECONDS = 20.0                # VALUE_GEN_DOMINATION_TIME
WIN_SCORE = 100000                # domination score in gamemode_scp.trg
UPDATE_SECONDS = 0.5              # update_time of the zone triggers
DO_DOM_SECONDS = 1.0
ROUND_RESTART_SECONDS = 5.0       # round_restart_delay
PREPARE_SECONDS = 1.5
FINISH_DELAY_SECONDS = 4.0
FINAL_SCREEN_SECONDS = 0.4      # the winning round: 3b 0e -> 3b 10 (official)
FINAL_CAPTURE_SECONDS = 0.5     # a capture that wins the match: it -> 3b 0c, 3b 0e (official 515 ms)


# A custom room's capture Options for the match (Dec 6; login_flow._room_dom_values, set by
# login_flow._room_respawn_regen_hp): "points" a capture tick (DEF_VALUE_ADD_DRONE_POINT), "speed" (domination_speed_rate,
# x the capture rate), Front Line's "stage1_ms" / "stage2_ms". Empty = the mode's own. Read by frn too.
ROOM: dict = matchstate.__dict__.setdefault("SCP_ROOM", {})


def room_speed() -> float:
    try:
        return max(0.5, min(3.0, float(ROOM.get("speed") or 1.0)))
    except (TypeError, ValueError):
        return 1.0


def final_screen_seconds() -> float:
    """The winning round's victory screen to 3b 10 + FinishGame: official
    0.4 s, or the "scp_final_seconds" setting (0-15). A trial (Nov 2): their clip shows
    the 3-1 score ~3 s after Victory and the highlight 0.5 s after the
    score. Whether a later FinishGame moves the highlight alone or the
    score with it is what the setting tests."""
    try:
        from . import login_flow
        v = login_flow.match_settings().get("scp_final_seconds")
        return FINAL_SCREEN_SECONDS if v is None else max(0.0, min(15.0, float(v)))
    except Exception:
        return FINAL_SCREEN_SECONDS
WIN_ROUNDS = 3                    # gamemode_info.xml score
TEAM_NONE = 6
SITES = ("a", "b", "c")
OBJECTS = {"a": bytes.fromhex("000000403e8254"),
           "b": bytes.fromhex("000040403e8254"),
           "c": bytes.fromhex("000080403e8254")}

S: dict = matchstate.__dict__.setdefault("SCP_STATE", {"phase": "off"})

try:
    with open(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "scp_maps.json"),
              encoding="utf-8") as _fh:
        SCP_MAPS = _json.load(_fh).get("maps", {})
except (OSError, ValueError):
    SCP_MAPS = {}

LOG_PATH: str | None = None


def note(text: str) -> None:
    if not LOG_PATH:
        return
    try:
        from . import snd
        snd.append(LOG_PATH, time.strftime("%H:%M:%S ") + "[scp] " + text + "\n")
    except OSError:
        pass


def map_data(map_id=None) -> dict:
    return SCP_MAPS.get(str(S.get("map") if map_id is None else map_id), {})


# (part of the Revival server, not of this one)
def creator_entry(_doc, _spawns):
    return None


def set_creator(_entry) -> None:
    pass


def has_map(map_id) -> bool:
    return len(map_data(map_id).get("zones", {})) == 3


def active() -> bool:
    return S.get("phase", "off") not in ("off", "done")


def reset() -> None:
    S.clear()
    S["phase"] = "off"


def win_rounds() -> int:
    return S.get("win", WIN_ROUNDS)


def side(round_no: int | None = None) -> int:
    """Sides alternate every two rounds, from round 2 on (official, every
    Secure Point replay: c5 00 00 before round 2, 01 01 before round 3, 01 00
    before round 4, 00 01 before round 5). Ours ran a round early."""
    r = S.get("round", 1) if round_no is None else round_no
    return ((r - 1) // 2) % 2


# ---------------------------------------------------------------------------
# messages

def obj_state(site: str, z: dict | None = None, enabled: bool | None = None) -> bytes:
    z = z or {}
    on = z.get("enabled", False) if enabled is None else enabled
    return (b"\x00" + OBJECTS[site] + bytes([z.get("team_id", TEAM_NONE)])
            + struct.pack("<IIIIiII", z.get("owner", 0), 0, z.get("state", 0), z.get("flag", 0),
                          int(z.get("score", 0)), z.get("user_data", 0), 1 if on else 0)
            + b"\x00")


def trigger(name: str, actor: int, body: bytes) -> bytes:
    n = name.encode("latin1")
    return b"\x98" + bytes([len(n)]) + n + struct.pack("<I", actor & 0xFFFFFFFF) + body


def mode_info(now: float | None = None) -> bytes:
    """GameModeInfo d0 as in the replays: u8 14, (u32 0, i32 0), (u32 round
    ms, i32 elapsed), 28 x 0."""
    now = time.monotonic() if now is None else now
    el = max(0, int((now - S["t0"]) * 1000)) if S.get("phase") == "live" and S.get("t0") else 0
    if S.get("mode") == DEM_MODE:
        # the 2019 Demolition has no rounds (round_mode off): its HUD clock is
        # the match pair, as Team Deathmatch's (login_flow.bot_mode_info: u32
        # match ms, i32 elapsed, 6 x u32 respawn wait, 0 = the mode's own).
        # The round pair left the clock at 0:00 (Dec 12, the owner's video).
        return (b"\xd0" + bytes([DEM_MODE]) + struct.pack("<Ii", S.get("round_ms", ROUND_MS), el)
                + bytes(28))
    return (b"\xd0" + bytes([S.get("mode", MODE)]) + struct.pack("<IiIi", 0, 0, S.get("round_ms", ROUND_MS), el)
            + bytes(28))


def team_score_msg() -> bytes:
    """UpdateTeamScore 3e (25 bytes): u8, u16 0x2600, u8 0, u32 team 0,
    u32 team 1, 12 x 0 (the replays: 3e 38 00 26 00 01000000 02000000 ...)."""
    sc = S.get("score", {})
    return (b"\x3e\x01\x00\x26\x00" + struct.pack("<II", sc.get(0, 0), sc.get(1, 0)) + bytes(12))


def zone_resets() -> list[bytes]:
    return [b"\xc4" + obj_state(s, None, False) for s in SITES]


# The map's "start_scp" trigger object carries the zone markers as entities
# (gamemode_scp.lua: scp_eff_a/b/c the active point's marker, scp_rdy_a/b/c
# the next point's, scp_eff_a1..c4 the capture effects the game plays
# itself). Official (347 states in 65 Secure Point replays, every map the
# same ids): at the round's prepare (3b 0b; round 1: right after its 3b 0a)
# the next zone's rdy entity on, at the zone's start its eff entity on,
# everything else off. Ours sent one fixed state copied from a recording
# (whatever zone that match had next) with the round reset and never
# changed it: a marker kept pointing at a zone that wasn't on, and the
# real one never lit up (Oct 25, the owner).
START_SCP_KEY = bytes.fromhex("c02348e414019394")
START_SCP_ENTITIES = [bytes.fromhex(h) for h in (
    "00401605413e8294", "40401605413e8294", "80401605413e8294",            # scp_eff_a/b/c
    "00406243443e8294", "40406243443e8294", "80406243443e8294",            # scp_rdy_a/b/c
    "c0406243443e8294", "00416243443e8294",
    "1b401605413e82a4", "1c401605413e82a4", "1d401605413e82a4", "1e401605413e82a4",
    "5b401605413e82a4", "5c401605413e82a4", "5d401605413e82a4", "5e401605413e82a4",
    "9b401605413e82a4", "9c401605413e82a4", "9d401605413e82a4", "9e401605413e82a4")]
EFF = {"a": 0, "b": 1, "c": 2}
RDY = {"a": 3, "b": 4, "c": 5}


def markers(on: int | None) -> bytes:
    """TriggerObject c4 for start_scp with entity number `on` (0-based) lit."""
    return (b"\xc4" + START_SCP_KEY + bytes([TEAM_NONE]) + bytes(24) + b"\x01"
            + struct.pack("<I", len(START_SCP_ENTITIES))
            + b"".join(e + bytes([1 if i == on else 0]) for i, e in enumerate(START_SCP_ENTITIES)))


def _next_markers() -> bytes:
    return markers(RDY.get(S.get("next_site"), None))


def _pick_site(prev: str | None) -> str:
    return random.choice([s for s in SITES if s != prev])


# Round results: FinishRound c6 (client 0x1403151a0, the same as Search and
# Destroy): u8 winning team (6 draw), u32 team 0 rounds, u32 team 1 rounds
# (the round score the HUD and the Tab board show), u8 reason (0 none:
# the zone was taken, 4 timeout), u8 0 (no last-kill camera), u8 side,
# u8 2 (the game's default; anything else sets a side-swap flag, and
# Secure Point teams spawn anywhere).
# The game shows round_result_win/defeat/draw_<reason> (mode_string.xml
# has them for Secure Point). Ours never sent it: the top score, the Tab
# board and the round result stayed blank all match (Oct 25, the owner).
REASON_NONE, REASON_TIMEOUT = 0, 4


def finish_round_msg(winner: int | None, reason: int) -> bytes:
    sc = S.get("score", {})
    r = S.get("round", 1)
    return (b"\xc6" + struct.pack("<BII", TEAM_NONE if winner is None else winner,
                                   sc.get(0, 0), sc.get(1, 0))
            + bytes([reason, 0, side(r), 2]))


def _rows(key: str, minimum: int) -> list[bytes]:
    rows = map_data().get(key) or []
    return [bytes.fromhex(h) for h in rows] if len(rows) >= minimum else []


def round_reset() -> list[bytes]:
    # Mart and Factory's whole between-rounds reset is 10 messages (no
    # outline triggers there); the 30 minimum dropped it
    return _rows("round_reset", 1)


def official_spawns() -> list:
    return map_data().get("spawns") or []


def start_points(team: int) -> list:
    """Where a team stands when a round after the first begins (scp_maps.json
    "starts": six points per team in its own base, ~100 m from the other;
    the same base whatever the side)."""
    return map_data().get("starts", {}).get(str(team)) or []


def _start_for(team: int, index: int):
    pts = start_points(team)
    if not pts:
        return None
    x, y, z = pts[index % len(pts)]
    lap = index // len(pts)                  # more people than points: step aside
    return [x + 60 * lap, y, z + 60 * lap]


# ---------------------------------------------------------------------------
# zone geometry

# A turned zone turns the other way (Nov 13: Airport's point in the
# plane stayed taken with nobody in it): the .bsn's yaw goes world = pos +
# rotate(-yaw)(local), as hazards.Box has it, and this used +yaw. The four
# zones not square to the map were turned 2 x yaw off (Airport b 22, Broadcast
# b 50, Observatory c -30, Discovery b -23): someone in a corner of ours but
# outside the game's zone counted as in it, and part of the real zone didn't.
# Official, 25,977 zone entries (start / conflict / intercept_dom with the
# player's position, 300 recordings): inside the box at the entry 76 -> 86%
# (Airport b), 63 -> 74% (Broadcast b), 76 -> 92% (Observatory c), 77 -> 87%
# (Discovery b); the square ones unchanged.
def _inside(site: str, pos) -> bool:
    zd = map_data().get("zones", {}).get(site)
    if not zd or pos is None:
        return False
    cx, cy, cz = zd["pos"]
    hx, hy, hz = zd["half"]
    dx, dy, dz = pos[0] - cx, pos[1] - cy, pos[2] - cz
    a = math.radians(-zd.get("yaw", 0.0))
    c, s = math.cos(a), math.sin(a)
    lx, lz = dx * c - dz * s, dx * s + dz * c
    # positions are the feet: players stand about 1 m under the box centre
    return abs(lx) <= hx and abs(lz) <= hz and -hy <= dy <= hy


def zone_centre(site: str | None = None):
    site = site or S.get("site")
    zd = map_data().get("zones", {}).get(site) if site else None
    return list(zd["pos"]) if zd else None


def _occupants() -> dict:
    """entity -> (team, player id) for everyone alive inside the active zone."""
    from . import bots
    site = S.get("site")
    out = {}
    if not site:
        return out
    for ent, p in list(bots._PLAYERS.items()):
        if not bots.zone_holder(p):
            continue
        if _inside(site, p["pos"]):
            out[ent] = (p.get("team", 1), bots._pid(ent) or ent)
    for ent, b in list(bots._STATE.get("bots", {}).items()):
        if b.get("hp", 0) <= 0 or b.get("pos") is None:
            continue
        if _inside(site, b["pos"]):
            out[ent] = (b.get("team", 0), bots._pid(ent) or ent)
    return out


def _still_alive(ent: int) -> bool:
    """Dec 17, a player (corpses in the zone): someone counted at the start of a zone update who died before its end (the kill runs on the bots'
    thread, its leave_now in between) isn't written back into the zone."""
    from . import bots
    p = bots._PLAYERS.get(ent)
    if p is not None:
        return bots.zone_holder(p)
    b = bots._STATE.get("bots", {}).get(ent)
    return b is not None and b.get("hp", 0) > 0


# ---------------------------------------------------------------------------
# match flow

def start_match(map_id: int, now: float | None = None, win: int = WIN_ROUNDS,
                round_ms: int = ROUND_MS, mode: int = MODE) -> list[bytes]:
    """Round 1 goes live (login_flow.round_start sends 3b 09/0a and d0)."""
    if int(mode) == FRN_MODE:
        from . import frn          # Front Line: its own points on this match state
        return frn.start_match(map_id, now, win=win, mode=mode)
    if int(mode) == DEM_MODE:
        from . import dem          # the original Demolition: three sites at once
        return dem.start_match(map_id, now, win=win, mode=mode)
    from . import bots
    now = time.monotonic() if now is None else now
    S.clear()
    S.update(phase="live", round=1, score={0: 0, 1: 0}, t0=now, map=int(map_id), win=win,
             round_ms=round_ms, site=None, prev_site=None, zone={}, inside={}, last_update=now,
             gen_at=None, ended_at=None, winner=None, next_site=_pick_site(None), mode=int(mode))
    bots.RESPAWN = True
    bots._STATE["paused"] = False
    bots._STATE["objective"] = _early_objective()
    note(f"match start on {map_id}, first to {win}, first zone {S['next_site']}")
    return zone_resets() + [_next_markers()]


# To the next zone before it opens (Nov 9). The bots had no objective until the zone came on, ~20 s into
# the round; now the next zone (shown on the map from the round's start) is
# theirs from the start. match_settings "next_zone_early": false goes back.
def _early_objective():
    from . import bots
    if not bots._STATE.get("next_zone_early", True):
        return None
    return zone_centre(S.get("next_site")) if S.get("next_site") else None


def _gen_zone(now: float) -> list[bytes]:
    from . import bots
    site = S.get("next_site") or _pick_site(S.get("prev_site"))
    S["site"] = site
    S["next_site"] = None
    S["gen_at"] = now
    S["zone"] = {"enabled": True, "state": 0, "flag": 0, "score": 0, "owner": 0, "user_data": 0,
                 "team_id": TEAM_NONE}
    S["inside"] = {}
    S["cap_ms"] = {}
    S["last_update"] = now
    bots._STATE["objective"] = zone_centre(site)
    for b in list(bots._STATE.get("bots", {}).values()):
        b["path"] = []                 # new routes, most of them to the zone
    note(f"round {S['round']}: zone {site} on")
    return [b"\xc4" + obj_state(site, S["zone"]), markers(EFF[site]),
            trigger("gen_domination_point", 0, b"")]


def _t(name: str, actor: int) -> bytes:
    return trigger(f"{name}_{S['site']}", actor, obj_state(S["site"], S["zone"]))


def _leaving(z: dict, before: dict, inside: dict, conflict: bool) -> list[bytes]:
    """The triggers for everyone in `before` no longer in `inside`."""
    out: list[bytes] = []
    for ent, (team, pid) in before.items():
        if ent in inside:
            continue
        if z["state"] == 1 and z.get("conflict") and not conflict:
            z["conflict"] = False
            z.update(state=0, owner=0, user_data=0)
            out.append(_t("cancel_conflict_dom", pid))
        elif z["state"] == 1 and not inside:
            z.update(state=0, flag=0, owner=0, user_data=0)
            out.append(_t("cancel_dom", pid))
        out.append(_t("leave_user_dom", pid))
    return out


# A death in the zone leaves it at once, ahead of the kill message (Nov 12, Broadcast: the zone stayed 'Contesting' until the enemy bot
# they killed in it had gone). Official, at the deaths in a contested zone
# (282 Secure Point recordings): cancel_conflict_dom and leave_user_dom for
# the victim in the same millisecond as the KillPlayer or before it, and
# start_dom / intercept_dom for the side left in it at the next 500 ms
# update. Ours sent all four together up to 500 ms after the kill.
# match_settings "scp_death_leave": false = the old way.
def leave_now(victim: int) -> list[bytes]:
    if not active() or S.get("mode") in (FRN_MODE, DEM_MODE) or S.get("phase") != "live" or not S.get("site"):
        return []
    before = S.get("inside", {})
    if victim not in before:
        return []
    inside = {e: v for e, v in _occupants().items() if e != victim}
    conflict = len({t for t, _pid in inside.values()}) == 2
    out = _leaving(S["zone"], {victim: before[victim]}, inside, conflict)
    S["inside"] = {e: v for e, v in before.items() if e != victim}
    _log_inside(S["inside"], S["zone"], f"death {victim:#x}")
    return out


# Who the server counts in the zone, each time that changes (Nov 26, Dam: the zone showed
# 'Contesting' with only dead enemy bodies in it, and turned only when they were gone). One "scp_zone" line
# (login_flow: EVENT_HOOK) per change: each one counted with team, HP, bot or player and where from the zone's
# centre (cm), the zone's state, owner team and conflict. At most ZONE_LOGGED a match.
EVENT_HOOK = None
ZONE_LOGGED = 400


def _log_inside(inside: dict, z: dict, why: str) -> None:
    hook = EVENT_HOOK
    if hook is None or S.get("zone_logs", 0) >= ZONE_LOGGED:
        return
    key = (tuple(sorted(inside)), z.get("state"), z.get("user_data"), bool(z.get("conflict")))
    if key == S.get("zone_logged"):
        return
    S["zone_logged"] = key
    S["zone_logs"] = S.get("zone_logs", 0) + 1
    try:
        from . import bots
        zd = map_data().get("zones", {}).get(S.get("site")) or {}
        c = zd.get("pos") or (0, 0, 0)
        rows = []
        for ent, (team, pid) in sorted(inside.items()):
            b = bots._STATE.get("bots", {}).get(ent)
            p = bots._PLAYERS.get(ent)
            src = b if b is not None else (p or {})
            pos = src.get("pos") or (0, 0, 0)
            rows.append([int(ent), int(pid), int(team), round(float(src.get("hp", -1) or 0)),
                         "bot" if b is not None else "player", bool(src.get("dead")) or (b is not None and b.get("hp", 0) <= 0),
                         round(pos[0] - c[0]), round(pos[1] - c[1]), round(pos[2] - c[2])])
        hook(why=why, site=S.get("site"), state=z.get("state"), owner_team=z.get("user_data"),
             conflict=bool(z.get("conflict")), inside=rows)
    except Exception:
        pass


def _update_zone(now: float) -> list[bytes]:
    z = S["zone"]
    out: list[bytes] = []
    inside = _occupants()
    before = S.get("inside", {})
    teams = {t for t, _pid in inside.values()}
    conflict = len(teams) == 2
    # people leaving
    out += _leaving(z, before, inside, conflict)
    # people arriving
    for ent, (team, pid) in inside.items():
        if ent in before:
            continue
        if z["state"] == 1 and team != z["user_data"]:
            if not z.get("conflict"):
                z["conflict"] = True
                out.append(_t("conflict_dom", pid))
        elif len(teams) == 1:
            z.update(state=1, flag=1, owner=pid, user_data=team)
            out.append(_t("start_dom", pid))
    # a team left alone in the zone after a fight takes it over
    if z["state"] == 0 and len(teams) == 1 and inside:
        team = next(iter(teams))
        pid = next(p for t, p in inside.values() if t == team)
        z.update(state=1, flag=1, owner=pid, user_data=team, conflict=False)
        out.append(_t("start_dom", pid))
        out.append(_t("intercept_dom", pid))
    # Dec 17, a player (corpses in the zone): someone who died while this update ran (their leave_now has gone out) isn't written back in
    inside = {e: v for e, v in inside.items() if _still_alive(e)}
    S["inside"] = inside
    _log_inside(inside, z, "update")
    # score
    dt_ms = int((now - S.get("last_update", now)) * 1000)
    S["last_update"] = now
    if z["state"] == 1 and not conflict and inside:
        n = sum(1 for t, _p in inside.values() if t == z["user_data"])
        rate = 0 if n == 0 else 1 if n == 1 else 2 if n == 2 else 4
        if rate:
            sign = -1 if z["user_data"] == 1 else 1
            z["score"] = max(-WIN_SCORE, min(WIN_SCORE, z["score"] + int(sign * dt_ms * rate * room_speed())))
            out.append(_t("check_dom", 0))
            out += _capture_ticks(dt_ms, z["user_data"], inside)
            if abs(z["score"]) >= WIN_SCORE:
                out += _captured(z["user_data"], now)
    return out


# Points for taking the zone (Oct 26). Official (179 Secure Point replays):
# RewardInfo cd 38/0x3d to a player every 1.0 s while their team captured
# the zone with them in it (+10, 6,793 of them), and +250 when it was taken
# (176). They counted toward the scoreboard score and the drone points like
# a kill's. Ours gave nothing.
REWARD_CAPTURE = (38, 0x3D)
CAPTURE_TICK_MS = 1000
CAPTURE_TICK_POINTS = 10
# (Dec 8, the original mode scripts: gamemode_pst.lua DEF_VALUE_ADD_CAPTURE_POINT = 20 a second for each player
# capturing; gamemode_scp.lua's DEF_VALUE_ADD_DRONE_POINT = 10) Pistol Match's capture tick
TICK_POINTS_BY_MODE = {64: 20}


# (Dec 17) The capture itself runs as Secure Point's: gamemode_pst.lua and
# gamemode_scp.lua have the same calc_domation_time_rate (1 / 2 / 4 for 1 / 2 / 3+ inside), domination_speed_rate 1
# and 500 ms updates, and ours runs both the same way. The difference is the points: Pistol Match's own script gives
# 20 a second (DEF_VALUE_ADD_CAPTURE_POINT), Secure Point's 10. Match setting "pistol_scp_capture_points" (1-50;
# unset = the game's 20): the test server 10, as Secure Point. A room's own capture points still come first.
def _tick_points() -> int:
    if S.get("mode") == 64:
        try:
            from . import login_flow
            v = login_flow.match_settings().get("pistol_scp_capture_points")
            if v is not None and 1 <= int(v) <= 50:
                return int(v)
        except (TypeError, ValueError, ImportError):
            pass
    return TICK_POINTS_BY_MODE.get(S.get("mode"), CAPTURE_TICK_POINTS)
CAPTURE_POINTS = 250


def _capture_points(ent: int, points: int) -> list[bytes]:
    """Score `points` for someone in the zone: their scoreboard and drone
    points, the "+points" popup for a real player (bots._STATE
    "capture_reward_hook", login_flow), and the new ContributionPoint."""
    from . import bots
    points = bots.room_points(points)        # a room's Battle Points Distribution Ratio
    with bots._STATE["lock"]:
        st = bots._STATS.setdefault(bots._stat_key(ent), {"kills": 0, "deaths": 0, "score": 0})
        st["score"] = st.get("score", 0) + points
        st["objective"] = st.get("objective", 0) + points     # ContributionPoint's objective points
    hook = bots._STATE.get("capture_reward_hook")
    if hook is not None and ent in bots._PLAYERS:
        try:
            hook(ent, bots.reward_msg(REWARD_CAPTURE, points))
        except Exception:
            pass
    # then, as officially after every capture tick (00.rep: ad, cd, then
    # d2 and the capturer's DronePoint c9 within ~30 ms), the drone slots
    # with the new points: ours waited for the next once-a-second c9, and
    # the drone ticker said +0 (Oct 27)
    return bots.contribution(ent) + bots.drone_packet(ent)


def _capture_ticks(dt_ms: int, team: int, inside: dict) -> list[bytes]:
    acc = S.setdefault("cap_ms", {})
    out: list[bytes] = []
    for ent, (t, _pid) in inside.items():
        if t != team:
            continue
        acc[ent] = acc.get(ent, 0) + dt_ms
        while acc[ent] >= CAPTURE_TICK_MS:
            acc[ent] -= CAPTURE_TICK_MS
            out += _capture_points(ent, int(ROOM.get("points") or _tick_points()))
    return out


def _captured(team: int, now: float) -> list[bytes]:
    z = S["zone"]
    z.update(team_id=team, state=2, flag=2)
    taken = []
    for ent, (t, _pid) in S.get("inside", {}).items():
        if t == team:
            taken += _capture_points(ent, CAPTURE_POINTS)
    S["cap_ms"] = {}
    # check_complete first: the game's own trigger for it adds the round to
    # the capturing team (gamemode_scp.trg add_score -> team score + 1), so
    # the UpdateTeamScore after it puts the true totals back (sent before
    # it, as the replays have it, the capturing team showed one too many)
    return [_t("check_complete_dom", 0)] + _end_round(team, now, REASON_NONE) + taken


def last_round_result() -> bool:
    """A capture that wins the match gets the round result too, as a win on
    time does (FinishRound c6, its usual time, then the victory screen).
    The round score the score bar, the result tally and the Tab board show
    (client +0x344/+0x354) is written by FinishRound c6 alone (0x1403151a0;
    no other writer). The capture's own check_complete_dom trigger runs the
    game's add_score -> lua_call_add_team_score (0x1403803a0 ->
    0x140248510), which adds to +0x314 instead, and in Secure Point the
    score bar didn't move: a player's Bio Lab clip (Nov 21) shows
    2-0 for 1.5 s after the bar filled, then "EDEN 2 NAF 0" on a 3-0 win;
    the 0.5 s wait before the victory screen (Nov 3) didn't change that.
    match_settings "scp_last_round_result": true (a trial); false = as before."""
    try:
        from . import login_flow
        return bool(login_flow.match_settings().get("scp_last_round_result", False))
    except Exception:
        return False


# Dec 17, a tester's PC test, Gas Station; a player Dec 16, Airport: with
# "scp_last_round_result" on (the test server and our main settings), the round that wins the match sent FinishRound c6,
# won on time or by capture. In the game c6 (0x1403151a0 -> 0x14030ac80) starts the round result: "Round Victory",
# scene flag 8 and its timer, and the scene update (0x140305a90) brings up the board (0x1402a4900) as soon as the
# timer passes, then waits for the board to end to go on. The match end runs that same cycle again: after the 51 the
# game asks for its results (e1, 0x140310d60), and their arrival (0x1402da810) sets flag 8 again and, a second later,
# the ceremony (0x140310af0), then the board, then the highlight. Two cycles at once: the board up before Victory, and
# the board over the highlight. 3b 0e and 3b 10 don't close the board (the 3b handler 0x14030c1c0 sets the game state
# only). The official recordings here time the end (18 Secure Point match ends: on time 3b 0c and 3b 0e at the
# clock, by capture 0.2-0.7 s after check_complete_dom; then 3b 10, then the 51), but they hold no c6 at all, in any
# round or mode (0 in 118 files, against 220 c5), so they can't say whether the last round had one. Team
# Deathmatch has none. Match setting "scp_official_match_end": true (default) = the official timeline whatever
# "scp_last_round_result" says; false = as before.
def official_match_end() -> bool:
    try:
        from . import login_flow
        return login_flow.match_settings().get("scp_official_match_end", True) is not False
    except Exception:
        return True


# follow-up (Dec 17, a tester's PC retest, Gas Station, 3-0 by capture: the order
# right, but "EDEN 2 : NAF 0" on the tally and EDEN 2 on the board). In a round mode the board, the tally and the score
# bar read the round score at room info +0x344/+0x354 (0x1402a4900, 0x1401a04c0: +0x314 otherwise), and FinishRound c6
# is its only writer (0x1403151a0; every user of room info checked). UpdateTeamScore 3e (0x140309640 case 0x3e) and
# the capture's add_score (0x140248510) write the team score at +0x314, which Secure Point's screens don't read; the 51
# (0x140310d60) and e1 (0x1402da810) write neither. So the last round needs its c6, but one that doesn't start the
# round-result cycle: c6's 5th byte (after the reason) is passed to 0x14030ac80, which sets the board's timer (+0xa0)
# only when that byte is 0. With 1 it sets the round score and flag 8 but no timer, and the scene update (0x140305a90)
# shows no board until the match end's own ceremony (0x140310af0, a second after e1) sets the timer: one board, after
# the tally, before the highlight. Sent with the victory screen. Match setting "scp_last_round_score": true (default);
# false = no c6 on the last round. Only with "scp_official_match_end" on.
def last_round_score() -> bool:
    try:
        from . import login_flow
        return login_flow.match_settings().get("scp_last_round_score", True) is not False
    except Exception:
        return True


def last_round_score_msg() -> list[bytes]:
    """The last round's c6 with its board timer off (byte 11 = 1), or nothing with the setting off."""
    if not (last_round_score() and official_match_end()):
        return []
    m = bytearray(finish_round_msg(S.get("winner"), S.get("end_reason", REASON_TIMEOUT)))
    m[11] = 1
    return [bytes(m)]


def _end_round(winner: int | None, now: float, reason: int = REASON_TIMEOUT) -> list[bytes]:
    from . import bots
    if winner is not None:
        S["score"][winner] = S["score"].get(winner, 0) + 1
    S["phase"] = "ended"
    S["ended_at"] = now
    S["winner"] = winner
    S["end_reason"] = reason
    S["do_dom_at"] = now + DO_DOM_SECONDS if S["zone"].get("state") == 2 else None
    bots._STATE["paused"] = True
    bots._STATE["objective"] = None
    note(f"round {S['round']} end: winner {winner}, rounds {S['score']}")
    if S["score"] and max(S["score"].values()) >= win_rounds():
        if official_match_end():
            # see official_match_end: no FinishRound c6 on the round that wins the match
            S["phase"] = "finishing"
            if reason == REASON_TIMEOUT:
                # won on time (or a team out of respawns): 3b 0c and 3b 0e at once, as official (12 of 12)
                S["finish_at"] = now + final_screen_seconds()
                return [team_score_msg(), b"\x3b\x0c"] + last_round_score_msg() + [b"\x3b\x0e"]
            S["final_at"] = now + FINAL_CAPTURE_SECONDS
            S["finish_at"] = S["final_at"] + final_screen_seconds()
            return [team_score_msg()]
        if reason == REASON_TIMEOUT or last_round_result():
            # Won on time: the round result too, before the victory screen.
            # The Tab board's and the podium's team score is the round score
            # only FinishRound c6 sets (client 0x1403151a0 -> scoreboard
            # +0x344); a capture adds its round on the game's side (the
            # check_complete_dom trigger's add_score), a timeout doesn't, so
            # a match won on time ended showing one round short (Oct 27, Mart, next to "3 Wins").
            # The c6 starts the game's round result (the score tally), and
            # the victory screen 0.4 s later cut it off, so the highlight
            # seemed to start at once (Oct 31). So the round result gets
            # its usual time first (as between rounds), then the victory
            # screen, 3b 10 and FinishGame as below ("ended" -> tick).
            S["final_on_time"] = True
            return [team_score_msg(), b"\x3b\x0c", finish_round_msg(winner, reason)]
        # the round that wins the match by a capture: the victory screen at
        # once, no round result (official, 141 Secure Point endings: 3b 0c,
        # 3b 0e, 3b 10 ~0.4 s later, FinishGame; no FinishRound c6 in any of
        # 166 official last rounds; see snd._end_round)
        # The victory screen half a second after the capture, as official
        # (86.rep: check_complete_dom_c, then 3b 0c and 3b 0e 515 ms later).
        # Sent at once, it came before the game had run the capture's
        # check_complete_dom trigger, whose add_score never counted: the
        # result tally and Tab board showed the match one round short
        # (Nov 3, Cloud 9: Victory, then EDEN 2 NAF 0
        # on a 3-0 win).
        S["phase"] = "finishing"
        S["final_at"] = now + FINAL_CAPTURE_SECONDS
        S["finish_at"] = S["final_at"] + final_screen_seconds()
        return [team_score_msg()]
    return [team_score_msg(), b"\x3b\x0c", finish_round_msg(winner, reason)]


# The last round's result before the victory screen (Nov 22, Island Secure Point, next to a Team Deathmatch clip
# with the right order: Victory, the score, the board, the highlight). With the last round's result on (the trial
# above), its FinishRound c6 played the whole round result (Round Victory, the round's board) for the usual gap
# between rounds, then the victory screen and the game's own match end (the score, the board again, the highlight):
# two of each. The c6 sets the round score at once; "scp_final_result_seconds" (seconds, 0-6; unset = the full gap as before) brings the
# victory screen that soon after it.
# (Dec 16, Airport: a match won by a capture showed Victory with the highlight already playing under
# it and the score and board over the highlight; their Team Deathmatch ends in the right order: Victory, the score,
# the board, the highlight). TDM sends 3b 0e then 3b 10 + FinishGame 0.4 s later; a capture win sends the same plus a
# round-end 3b 0c just before the 3b 0e (as the official servers did). The suspect for the stacking: the game starts
# its round-end step and the match end on top of it. Match setting "scp_capture_end_round": false (a trial) leaves the 3b 0c out, as TDM; true (the default) = as before.
def _capture_end_round() -> bool:
    try:
        from . import login_flow
        return bool(login_flow.match_settings().get("scp_capture_end_round", True))
    except Exception:
        return True


def final_result_seconds() -> float:
    try:
        from . import login_flow
        v = login_flow.match_settings().get("scp_final_result_seconds")
        return ROUND_RESTART_SECONDS if v is None else max(0.0, min(6.0, float(v)))
    except Exception:
        return ROUND_RESTART_SECONDS


def tick(players, revive_player, broadcast, now: float | None = None) -> list[bytes]:
    """The round clock and the zone. Called several times a second."""
    from . import bots
    if not active():
        return []
    if S.get("mode") == FRN_MODE:
        from . import frn
        return frn.tick(players, revive_player, broadcast, now)
    if S.get("mode") == DEM_MODE:
        from . import dem
        return dem.tick(players, revive_player, broadcast, now)
    now = time.monotonic() if now is None else now
    phase = S["phase"]
    if phase == "live":
        # the round clock runs from the round start (the client's HUD timer
        # does too); the zone and the bots wait until the player can move
        if not bots.is_live():
            return []
        out: list[bytes] = []
        if S.get("site") is None and now - S["t0"] >= GEN_SECONDS:
            out += _gen_zone(now)
        elapsed = now - S["t0"]
        if S.get("site") and now - S.get("last_update", now) >= UPDATE_SECONDS:
            out += _update_zone(now)
            if S["phase"] != "live":
                return out
        gone = None
        hook = bots._STATE.get("room_team_out")
        if hook is not None:
            try:
                gone = hook()
            except Exception:
                gone = None
        if gone in (0, 1):
            # a whole team down with no respawns left (a custom room's Respawn limit, Nov 26): the round goes to
            # the other side, scored like a round won on time (no capture trigger adds it on the game's side)
            note(f"round {S['round']}: team {gone} out of respawns")
            out += _end_round(1 - gone, now, REASON_TIMEOUT)
            return out
        if elapsed * 1000 >= S.get("round_ms", ROUND_MS):
            score = S.get("zone", {}).get("score", 0)
            winner = 0 if score > 0 else 1 if score < 0 else None
            out += _end_round(winner, now, REASON_TIMEOUT)
        return out
    if phase == "ended":
        out = []
        if S.get("do_dom_at") and now >= S["do_dom_at"]:
            S["do_dom_at"] = now + DO_DOM_SECONDS
            out.append(_t("do_dom", 0))
        last = bool(S["score"]) and max(S["score"].values()) >= win_rounds()
        from . import snd           # (the breaks as the recordings have them: snd.round_gap, "round_break_official")
        gap = (final_result_seconds() if (last and S.get("final_on_time"))
               else snd.round_gap(ROUND_RESTART_SECONDS, not last and side(S["round"] + 1) != side(S["round"])))
        if now - S["ended_at"] < gap:
            return out
        if max(S["score"].values()) >= win_rounds() or not has_map(S.get("map")):
            # (a map without the three zones can't be captured: every round
            # was a draw and the match never ended. Oct 30, Rust)
            S["phase"] = "finishing"
            S["finish_at"] = now + (final_screen_seconds() if S.pop("final_on_time", False)
                                    else FINISH_DELAY_SECONDS)
            return out + [b"\x3b\x0e"]
        return out + _next_round(players, revive_player, broadcast, now)
    if phase == "prepare":
        from . import snd
        if now - S["prepare_at"] < snd.prepare_seconds():
            return []
        S["phase"] = "live"
        S["t0"] = now
        S["last_update"] = now
        bots._STATE["paused"] = False
        bots._STATE["objective"] = _early_objective()
        return [b"\x3b\x0a", mode_info(now), b"\xc5\x0a"]
    if phase == "finishing":
        if S.get("final_at") is not None:
            if now < S["final_at"]:
                return []
            S.pop("final_at", None)
            S["finish_at"] = now + final_screen_seconds()
            if not _capture_end_round():
                return last_round_score_msg() + [b"\x3b\x0e"]
            return [b"\x3b\x0c"] + last_round_score_msg() + [b"\x3b\x0e"]
        if now < S["finish_at"]:
            return []
        S["phase"] = "done"
        bots._STATE["finished"] = True
        return [b"\x3b\x10"]
    return []


def _next_round(players, revive_player, broadcast, now: float) -> list[bytes]:
    from . import bots
    from . import login_flow
    login_flow.map_new_round(now)
    login_flow.reset_breakables()
    # (Nov 25, scp_side_respawns) a new round starts in the bases: each team's respawn half unswapped again
    bots._STATE["swap_on"], bots._STATE["swap_at"] = False, -1e9
    bots._STATE["flip_on"] = {}
    bots._STATE["swap_claim"] = {}
    prev_side = side()
    S["prev_site"] = S.get("site")
    S["round"] += 1
    S.update(phase="prepare", prepare_at=now, site=None, zone={}, inside={}, gen_at=None,
             winner=None, do_dom_at=None, next_site=_pick_site(S.get("prev_site")))
    swapped = 1 if side() != prev_side else 0
    note(f"round {S['round']} prepare: side {side()} swapped {swapped}, next zone {S['next_site']}")
    # the zones off twice, as the official server did, then the map reset
    # and the markers for the round's zone after it
    out = ([b"\x3b\x0b", b"\xc5" + bytes([side(), swapped])] + zone_resets() + zone_resets()
           + login_flow.map_round_batch(round_reset()) + [_next_markers()])
    # Everyone starts the round in their team's base, as on the official
    # servers (421 round starts: each team within 2 m of its six points,
    # the two ~100 m apart). Ours put players anywhere away from the
    # enemies' last positions and every bot back where it last respawned,
    # so enemy bots started the round among the players (Oct 27, Mart and Gas Station).
    counts = {0: 0, 1: 0}
    for p in players:
        team = bots._PLAYERS.get(p.entity, {}).get("team", 1)
        pos = _start_for(team, counts.get(team, 0))
        counts[team] = counts.get(team, 0) + 1
        bots.reset_player(p.entity)
        out.extend(revive_player(p.entity, pos))
    for ent in sorted(bots._STATE.get("bots", {})):
        team = bots._STATE["bots"][ent].get("team", 0)
        pos = _start_for(team, counts.get(team, 0))
        counts[team] = counts.get(team, 0) + 1
        if pos is not None:
            bots.set_spawn(ent, pos)
        bots.revive_bot(ent, out.extend, later=broadcast)
    _restart_map_chain(out, broadcast, now)
    return out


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


def finish_game_msg(own_team: int) -> bytes:
    """FinishGame for one player: their team's score first, result 0 won,
    1 lost, 2 draw, with team 6 in a draw (login_flow.finish_game)."""
    a, b = final_scores()
    mine, theirs = (a, b) if own_team == 0 else (b, a)
    result = 0 if mine > theirs else 1 if mine < theirs else 2
    return b"\x51" + struct.pack("<IIBIB", mine, theirs, 6 if result == 2 else own_team, 0, result)


def join_state(triggers: bool = False) -> list[bytes]:
    """For a player joining a match under way: the zones as they are now.
    triggers: Front Line's stage triggers too (once the joiner's game runs)."""
    if S.get("mode") == FRN_MODE:
        from . import frn
        return frn.join_state(triggers)
    if S.get("mode") == DEM_MODE:
        from . import dem
        return dem.join_state(triggers)
    out = zone_resets()
    if S.get("site") and S.get("phase") == "live":
        out.append(b"\xc4" + obj_state(S["site"], S["zone"]))
        out.append(markers(EFF[S["site"]]))
    else:
        out.append(_next_markers())
    return out
