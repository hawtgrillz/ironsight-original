# SPDX-License-Identifier: AGPL-3.0-only
"""Front Line (mode 3, gamemode_frn.lua / gamemode_frn.trg), on Downtown
(1021, the mode's only map), built on the Secure Point code (scp.py: the
same zone messages, scp.S for the match state).

No recording shows Front Line, so this follows the mode's own script:

  attack / defence  NAF (team 0) attacks, EDEN (team 1) defends
                    (E_TEMP_ATTACK_TEAM_ID / E_TEMP_DEFENCE_TEAM_ID)
  start             start_scp (the mode's logic object): its score is when
                    the next point started opening (round_time = never yet),
                    user_index the stage (0 point A, 1 point B), user_data
                    the time limit (300 s); the ready marker of point A on
  +20 s             point A opens (ck_complete_gen_trigger): its marker
                    target_a on, dom_a switched on, init_dom_a
  capture           an attacker coming in starts it (start_dom_a, state 1);
                    while attackers are in and no defender, check_dom_a
                    every 500 ms: score += 500 ms x 1 / 1.5 / 2 (1 / 2 / 3+
                    attackers), up to 40,000; the last attacker leaving
                    cancels it (cancel_dom_a, state 0); 1.5 s after the last
                    progress the score goes back 250 every 500 ms
                    (check_recovery_score_dom_a); +10 points a second to each
                    attacker inside while it fills (add_drone_point)
  taken             40,000: check_complete_dom_a (team id NAF), +200 to every
                    attacker (team_add_point_by_domination), then point B
                    starts opening (start_regen_dom_trg: the limit + 300 s)
  +20 s             point B opens (ck_complete_regen_trg, stage 1: the
                    attackers now respawn around point A), init_dom_b
  end               point B taken: NAF wins (check_complete_dom_b ->
                    finish_round). The time limit passed with nothing on the
                    point being taken: EDEN wins (ck_timeout_game_trg); while
                    the attackers keep some score on it the match goes on
                    (the game shows its "extra time" line).
                    First to 1 (gamemode_info.xml score 1): one round.

Map data (Downtown's level file, notes Nov 4): dom_a / dom_b are
6 x 2.25 x 6 m boxes (half extents) at (-2850, 100, -3850) / (3900, 75,
-4800); start_scp is the same object as Secure Point's (c02348e414019394,
off the map with the mode's other logic objects); the markers: scp_rdy_a /
scp_rdy_b (the same ids as Secure Point's), target_a / target_b (the HUD
icons above the points), dom_eff_a / a1-a3 and dom_eff_b / b1-b3 (front_mark
w / b / r / g). Spawns (spawn_groups.json 1021): NAF's 16 start points
(attack_a1-16) then the 16 around point A (attack_b1-16), EDEN's 16.
"""
from __future__ import annotations

import math
import struct
import time

from . import map_tables, scp

MODE = 3
MAPS = (1021,)
ROUND_MS = 3000000                # round_time = DEF_VALUE_GAME_TIME_LIMIT * 5
GEN_MS = 20000                    # DEF_VALUE_GEN_DOMINATION_TIME
STAGE_MS = 300000                 # DEF_VALUE_1ST_TIME_LIMIT / 2ND
OBJECT_SCORE = 40000              # DEF_VALUE_OBJECT_SCORE
RECOVERY_DELAY_MS = 1500          # DEF_VALUE_DELAY_DOM_SCORE_TIME
RECOVERY_PER_TICK = 250           # DEF_VALUE_AUTO_RECOVERY_DOM_SCORE
UPDATE_SECONDS = 0.5              # the zone triggers' update_time
DRONE_TICK_MS = 1000
DRONE_TICK_POINTS = 10            # DEF_VALUE_ADD_DRONE_POINT
TEAM_POINTS = 200                 # DEF_VALUE_TEAM_POINT_DOMINATION
END_SECONDS = 5.0                 # round_restart_delay: the round result, then the victory screen
FINAL_SECONDS = 0.4               # 3b 0e -> 3b 10 (as Secure Point)
ATTACK, DEFENCE = 0, 1
TEAM_NONE = 6
SITES = ("a", "b")

KEYS = {"a": bytes.fromhex("000000004032ce50"), "b": bytes.fromhex("000000404032ce50")}
START_SCP_KEY = scp.START_SCP_KEY
START_ENTITIES = (("scp_rdy_a", bytes.fromhex("00406243443e8294")),
                  ("scp_rdy_b", bytes.fromhex("40406243443e8294")),
                  ("target_a", bytes.fromhex("000090136144c084")),
                  ("target_b", bytes.fromhex("001090136144c084")))
DOM_ENTITIES = {"a": [bytes.fromhex(h) for h in ("004016054132ce90", "1b4016054132cea0",
                                                  "1c4016054132cea0", "1d4016054132cea0")],
                "b": [bytes.fromhex(h) for h in ("404016054132ce90", "5b4016054132cea0",
                                                  "5c4016054132cea0", "5d4016054132cea0")]}
ZONES = {1021: {"a": {"pos": [-2850.0, 100.0, -3850.0], "yaw": -90.0, "half": [600.0, 225.0, 600.0]},
                "b": {"pos": [3900.0, 75.0, -4800.0], "yaw": -90.0, "half": [600.0, 225.0, 600.0]}}}

S = scp.S

def _bsn(map_id) -> dict:
    return map_tables.spawns().get(str(map_id), {})


def has_map(map_id) -> bool:
    try:
        m = int(map_id or 0)
    except (TypeError, ValueError):
        return False
    if m not in MAPS or m not in ZONES:
        return False
    b = _bsn(m)
    return bool((b.get("base") or {}).get("0") and (b.get("base") or {}).get("1")
                and (b.get("base_extra") or {}).get("0"))


def active() -> bool:
    return scp.active() and S.get("mode") == MODE


def stage() -> int:
    return int(S.get("game_state", 0))


def team_spawns(map_id=None) -> dict | None:
    """Where each team (re)spawns: EDEN (team_a) at its own 16 points, NAF
    (team_b) at its start points, and around point A once point B is the
    target (set_spawn_pos_by_game_progress_state). No shared points: the
    mode's spawns are fixed (gamemode_info spawntype "fixed")."""
    m = S.get("map") if map_id is None else map_id
    if not has_map(m):
        return None
    b = _bsn(m)
    attack = (b["base_extra"]["0"] if active() and stage() == 1 else b["base"]["0"])
    out = {"team_a": [list(p) for p in b["base"]["1"]], "team_b": [list(p) for p in attack]}
    # Each set is 16 points about 10 m across: an enemy standing on it got
    # every respawn of that team (Nov 7, after the same trap in CTF
    # on Gas Station). While a set is camped (bots.pick_respawn), its team
    # respawns on the map's other points nearer its own set than the
    # enemy's.
    others = [list(p) for p in b.get("respawn") or []]
    if others:
        def centre(pts):
            return (sum(p[0] for p in pts) / len(pts), sum(p[2] for p in pts) / len(pts))
        ca, cb = centre(out["team_a"]), centre(out["team_b"])
        da = [p for p in others if math.hypot(p[0] - ca[0], p[2] - ca[1]) < math.hypot(p[0] - cb[0], p[2] - cb[1])]
        db = [p for p in others if p not in da]
        if da:
            out["fb_a"] = da
        if db:
            out["fb_b"] = db
    return out


# ---------------------------------------------------------------------------
# messages

def _state(key: bytes, team: int, owner: int, state: int, score: int, user_data: int,
           enabled: bool, ents=()) -> bytes:
    """A trigger object's state as in scp.obj_state: 8-byte id, u8 team,
    u32 user_index, u32 0, u32 state, u32 0, i32 score, u32 user_data, u8
    enabled, u32 entity count, (8-byte entity id, u8 on) each."""
    return (key + bytes([team & 0xFF])
            + struct.pack("<IIIIiI", owner & 0xFFFFFFFF, 0, state, 0, int(score), user_data & 0xFFFFFFFF)
            + bytes([1 if enabled else 0]) + struct.pack("<I", len(ents))
            + b"".join(k + bytes([1 if on else 0]) for k, on in ents))


def zone_state(site: str, with_entities: bool = False) -> bytes:
    z = S.get("zones", {}).get(site) or _new_zone()
    ents = [(k, False) for k in DOM_ENTITIES[site]] if with_entities else ()
    return _state(KEYS[site], z["team_id"], z["owner"], z["state"], z["score"], z["user_data"],
                  z["enabled"], ents)


def start_state(with_entities: bool = False) -> bytes:
    on = S.get("start_on", {})
    ents = [(k, bool(on.get(n))) for n, k in START_ENTITIES] if with_entities else ()
    return _state(START_SCP_KEY, DEFENCE, stage(), 0, S.get("regen_ms", ROUND_MS),
                  S.get("limit_ms", STAGE_MS), True, ents)


def zone_c4(site: str) -> bytes:
    return b"\xc4" + zone_state(site, True)


def start_c4() -> bytes:
    return b"\xc4" + start_state(True)


def _t(name: str, actor: int = 0, body: bytes | None = None) -> bytes:
    return scp.trigger(name, actor, start_state() if body is None else body)


def _zt(name: str, site: str, actor: int = 0) -> bytes:
    return scp.trigger(f"{name}_{site}", actor, zone_state(site))


def _new_zone() -> dict:
    return {"team_id": DEFENCE, "owner": 0, "state": 0, "score": 0, "user_data": 0,
            "hp": ROUND_MS, "enabled": False}


# ---------------------------------------------------------------------------
# geometry

def zone_centre(site: str | None = None):
    site = site or S.get("site")
    zd = ZONES.get(int(S.get("map") or 0), {}).get(site) if site else None
    return list(zd["pos"]) if zd else None


def _inside(site: str, pos) -> bool:
    zd = ZONES.get(int(S.get("map") or 0), {}).get(site)
    if not zd or pos is None:
        return False
    cx, cy, cz = zd["pos"]
    hx, hy, hz = zd["half"]
    dx, dy, dz = pos[0] - cx, pos[1] - cy, pos[2] - cz
    a = math.radians(-zd.get("yaw", 0.0))          # the .bsn's turn (scp._inside)
    c, s = math.cos(a), math.sin(a)
    lx, lz = dx * c - dz * s, dx * s + dz * c
    return abs(lx) <= hx and abs(lz) <= hz and -hy <= dy <= hy


def _occupants(site: str) -> dict:
    """entity -> (team, player id) for everyone alive inside the zone."""
    from . import bots
    out = {}
    for ent, p in list(bots._PLAYERS.items()):
        if not bots.zone_holder(p):           # (Dec 17: nor on a corpse's spot after a respawn)
            continue
        if _inside(site, p["pos"]):
            out[ent] = (p.get("team", 1), bots._pid(ent) or ent)
    for ent, b in list(bots._STATE.get("bots", {}).items()):
        if b.get("hp", 0) <= 0 or b.get("pos") is None:
            continue
        if _inside(site, b["pos"]):
            out[ent] = (b.get("team", 0), bots._pid(ent) or ent)
    return out


def _rate(attackers: int) -> float:
    """calc_domation_time_rate."""
    return 0.0 if attackers <= 0 else 1.0 if attackers == 1 else 1.5 if attackers == 2 else 2.0


# ---------------------------------------------------------------------------
# match flow

def _play_ms(now: float) -> int:
    return int((now - S["t0"]) * 1000)


GUARD = {"team": DEFENCE, "near": 750.0, "far": 1600.0, "inside": 1}   # bots.objective_guard


def _objective(site: str | None) -> None:
    from . import bots
    bots._STATE["objective"] = zone_centre(site) if site else None
    # EDEN's bots hold around the point, one of them on it (bots._guard_ring)
    bots._STATE["objective_guard"] = dict(GUARD, at=zone_centre(site)) if site else None
    for b in list(bots._STATE.get("bots", {}).values()):
        b["path"] = []                 # new routes, most of them to the point


def _spawn_pool() -> None:
    from . import bots
    sp = team_spawns()
    if sp:
        bots._STATE["spawn_pool"] = sp


def start_match(map_id: int, now: float | None = None, win: int = 1, round_ms: int = ROUND_MS,
                mode: int = MODE) -> list[bytes]:
    """The match goes live (login_flow.round_start sends 3b 09/0a and d0):
    both points off, start_scp with point A's ready marker
    (prepare_round_server, start_gen_domination_point, init_start_scp)."""
    from . import bots
    now = time.monotonic() if now is None else now
    S.clear()
    S.update(phase="live", round=1, score={0: 0, 1: 0}, t0=now, map=int(map_id), win=max(1, int(win or 1)),
             round_ms=int(round_ms or ROUND_MS), mode=int(mode), game_state=0, regen_ms=int(round_ms or ROUND_MS),
             limit_ms=int(scp.ROOM.get("stage1_ms") or STAGE_MS), site=None, opened=set(),
             zones={s: _new_zone() for s in SITES}, start_on={"scp_rdy_a": True},
             flags={0: False, 1: False}, inside={}, cap_ms={}, last_update=now, ended_at=None, winner=None)
    bots.RESPAWN = True
    bots._STATE["paused"] = False
    _objective("a")                    # the attackers move up while it opens
    _spawn_pool()
    scp.note(f"front line start on {map_id}")
    return [zone_c4("a"), zone_c4("b"), start_c4(), _t("init_start_scp_trg")]


def _open(site: str, now: float) -> list[bytes]:
    """Point A 20 s in (complete_gen_domination_point + init_dom_a), point B
    20 s after A was taken (complete_regen_domination_point + init_dom_b)."""
    S["opened"].add(site)
    S["site"] = site
    S["start_on"] = {f"target_{site}": True}
    z = _new_zone()
    z["enabled"] = True
    S["zones"][site] = z
    S["inside"] = {}
    S["cap_ms"] = {}
    S["last_update"] = now
    _objective(site)
    scp.note(f"front line: point {site} open at {_play_ms(now)} ms")
    if site == "a":
        return [start_c4(), zone_c4("a"), scp.trigger("ck_complete_gen_trigger", 0, b""),
                _zt("init_dom", "a")]
    S["game_state"] = 1
    _spawn_pool()                       # attack_b1-16: around point A
    return [start_c4(), zone_c4("b"), _t("ck_complete_regen_trg"), _zt("init_dom", "b")]


def _regen(now: float) -> list[bytes]:
    """Point A taken: everything off, point B's ready marker on, the next
    point's clock (start_regen_domination_point)."""
    play = _play_ms(now)
    limit = S.get("limit_ms", STAGE_MS)
    S["limit_ms"] = (play if play >= limit else limit) + int(scp.ROOM.get("stage2_ms") or STAGE_MS)
    S["regen_ms"] = play
    for s in SITES:
        S["zones"][s]["enabled"] = False
    S["site"] = None
    S["start_on"] = {"scp_rdy_b": True}
    S["inside"] = {}
    _objective("b")
    return [zone_c4("a"), zone_c4("b"), start_c4(), _t("start_regen_dom_trg")]


def _points(ent: int, points: int) -> list[bytes]:
    return scp._capture_points(ent, points)


def _attackers() -> list[int]:
    from . import bots
    ents = [e for e, p in list(bots._PLAYERS.items()) if p.get("team", 1) == ATTACK]
    ents += [e for e, b in list(bots._STATE.get("bots", {}).items()) if b.get("team", 0) == ATTACK]
    return ents


def _update_zone(site: str, now: float) -> list[bytes]:
    z = S["zones"][site]
    out: list[bytes] = []
    inside = _occupants(site)
    before = S.get("inside", {})
    att = sum(1 for t, _p in inside.values() if t == ATTACK)
    dfn = sum(1 for t, _p in inside.values() if t == DEFENCE)
    play = _play_ms(now)
    dt_ms = max(0, int((now - S.get("last_update", now)) * 1000))
    S["last_update"] = now
    # leaving: the last attacker out cancels the capture (cancel_dom)
    for ent, (team, pid) in before.items():
        if ent not in inside and z["state"] == 1 and att == 0:
            z.update(state=0, owner=0)
            out.append(_zt("cancel_dom", site, pid))
    # coming in: an attacker starts it (start_dom; is_can_domination)
    for ent, (team, pid) in inside.items():
        if ent not in before and team == ATTACK and z["state"] == 0:
            z.update(state=1, owner=pid)
            out.append(_zt("start_dom", site, pid))
    S["inside"] = inside
    idx = 0 if site == "a" else 1
    if z["state"] == 1 and att > 0 and dfn == 0:
        # check_dom: proc_domination_score
        add = dt_ms * _rate(att) * scp.room_speed()      # (a custom room's Capture speed)
        z["score"] = min(OBJECT_SCORE, int(z["score"] + add))
        z["hp"] = play
        S["flags"][idx] = True
        out.append(_zt("check_dom", site))
        acc = S.setdefault("cap_ms", {})
        for ent, (t, _pid) in inside.items():
            if t != ATTACK:
                continue
            acc[ent] = acc.get(ent, 0) + dt_ms
            while acc[ent] >= DRONE_TICK_MS:
                acc[ent] -= DRONE_TICK_MS
                out += _points(ent, int(scp.ROOM.get("points") or DRONE_TICK_POINTS))
    elif z["state"] == 0 and z["score"] != 0 and play - z["hp"] >= RECOVERY_DELAY_MS:
        # check_recovery_score: back 250 every tick
        z["score"] = max(0, z["score"] - RECOVERY_PER_TICK)
        if z["score"] == 0:
            S["flags"][idx] = False
        out.append(_zt("check_recovery_score_dom", site))
    if z["state"] != 0 and z["score"] >= OBJECT_SCORE:
        # check_complete_dom: the point is NAF's
        z["team_id"] = ATTACK
        out.append(_zt("check_complete_dom", site))
        S["cap_ms"] = {}
        for ent in _attackers():
            out += _points(ent, TEAM_POINTS)
        scp.note(f"front line: point {site} taken at {play} ms")
        if site == "a":
            out += _regen(now)
        else:
            out += _finish(ATTACK, now, scp.REASON_NONE)
    return out


def score_end() -> bool:
    """End for Front Line (the score c6 with the victory screen at once): match setting "frn_score_end"
    (default off since Dec 17, the missing highlight)."""
    try:
        from . import login_flow
        return login_flow.match_settings().get("frn_score_end", False) is True
    except Exception:
        return False


def _finish(winner: int, now: float, reason: int) -> list[bytes]:
    """finish_round: the one round decides the match. The round result
    (FinishRound c6 carries the score the Tab board and the podium show),
    then the victory screen, 3b 10 and FinishGame (tick)."""
    from . import bots
    S["score"][winner] = S["score"].get(winner, 0) + 1
    S["phase"] = "ended"
    S["ended_at"] = now
    S["winner"] = winner
    S["site"] = None
    bots._STATE["paused"] = True
    bots._STATE["objective"] = None
    bots._STATE["objective_guard"] = None
    scp.note(f"front line end: winner {winner}, reason {reason}")
    S["end_reason"] = reason
    # Dec 17: the one round is the last round, so its c6 started the round board under the match
    # end's own (as Secure Point's did). With Secure Point's settings on ("scp_official_match_end",
    # "scp_last_round_score"), the score goes in a c6 without the board timer (byte 11 = 1) with the victory screen,
    # 3b 10 FINAL_SECONDS later (tick). No Front Line recording exists to time it by.
    # (Dec 17)
    # Until a test server check shows which part stops the highlight, Front Line's end is the old one again (its round
    # result c6, END_SECONDS, then the victory screen); match setting "frn_score_end": true = an earlier change's end above.
    score = scp.last_round_score_msg() if score_end() else []
    if score:
        S["phase"] = "finishing"
        S["finish_at"] = now + FINAL_SECONDS
        return [scp.team_score_msg(), b"\x3b\x0c"] + score + [b"\x3b\x0e"]
    return [scp.team_score_msg(), b"\x3b\x0c", scp.finish_round_msg(winner, reason)]


def tick(players, revive_player, broadcast, now: float | None = None) -> list[bytes]:
    """The clock and the points. Called several times a second (scp.tick)."""
    from . import bots
    now = time.monotonic() if now is None else now
    phase = S.get("phase")
    if phase == "live":
        if not bots.is_live():
            return []
        out: list[bytes] = []
        play = _play_ms(now)
        if "a" not in S["opened"] and play > GEN_MS:
            out += _open("a", now)
        elif ("a" in S["opened"] and "b" not in S["opened"] and S.get("site") is None
              and play - S.get("regen_ms", ROUND_MS) > GEN_MS):
            out += _open("b", now)
        site = S.get("site")
        if site and now - S.get("last_update", now) >= UPDATE_SECONDS:
            out += _update_zone(site, now)
            if S.get("phase") != "live":
                return out
        # ck_timeout_game_trg: the limit passed, nothing on the point
        flag = S["flags"][stage()]
        if play > GEN_MS and play >= S.get("limit_ms", STAGE_MS) and not flag:
            out.append(_t("ck_timeout_game_trg"))
            out += _finish(DEFENCE, now, scp.REASON_TIMEOUT)
        return out
    if phase == "ended":
        if now - (S.get("ended_at") or now) < END_SECONDS:
            return []
        S["phase"] = "finishing"
        S["finish_at"] = now + FINAL_SECONDS
        return [b"\x3b\x0e"]
    if phase == "finishing":
        if now < S["finish_at"]:
            return []
        S["phase"] = "done"
        bots._STATE["finished"] = True
        return [b"\x3b\x10"]
    return []


def join_state(triggers: bool = False) -> list[bytes]:
    """For a player joining the match under way: the points and start_scp
    as they are now, then the stage triggers already played, in order, so
    the joiner's game shows the right point's flag (the scripts' own
    lua_call_set_visible_object, client side: ck_complete_gen_trigger shows
    point A's, start_regen_dom_trg hides them, ck_complete_regen_trg shows
    point B's). Without them a late joiner saw no flag on the point."""
    out = [zone_c4("a"), zone_c4("b"), start_c4()]
    if not triggers or S.get("phase") != "live":
        return out        # (the triggers once the joiner's game runs: login_flow.map_catch_up)
    opened = S.get("opened") or set()
    if "a" in opened:
        out.append(scp.trigger("ck_complete_gen_trigger", 0, b""))
    if S["zones"]["a"].get("team_id") == ATTACK:
        out.append(_t("start_regen_dom_trg"))
    if "b" in opened:
        out.append(_t("ck_complete_regen_trg"))
    return out
