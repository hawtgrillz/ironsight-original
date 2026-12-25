# SPDX-License-Identifier: AGPL-3.0-only
"""The original Demolition (Nov 14, the owner),
from its 2019 script: gamemode_dem.lua / .trg in the Aeria build, today's
mode.wpg gamemode_dem_b.lua / .trg (the same plus three effects). No build
ever had it in its mode list and no recording shows it, so this follows the
script, on the Secure Point code (scp.py: the zone objects scp_a/b/c, the
messages, scp.S for the match state) as Front Line does (frn.py).

  start           every site off; start_scp's ready markers scp_rdy_a/b/c on
                  (start_gen_domination_point)
  +10 s           the three sites come up at once (ck_complete_gen_trigger,
                  complete_gen_domination_point), then init_start_scp_trg
                  and init_dom_a/b/c
  capture         a site nobody holds: whoever comes in alone starts it
                  (start_dom_X, state 1; restart_user_dom_X when the other
                  side is the only one left in it); a held site: its
                  enemies alone in it. Every 500 ms while that holds,
                  check_dom_X: score += 500 ms x the capturers inside (x2 in
                  the capturing team's final stage), up for NAF (team 0),
                  down for EDEN (team 1); at +/-20,000 the site is theirs
                  (check_complete_dom_X: team id set, score and state 0;
                  init_final_score_trg). Nobody of the capturing side left:
                  cancel_dom_X. 1.5 s after the last progress, an idle
                  site's score goes back to 0 (check_recovery_score_dom_X,
                  20,000 a tick). Capturers get 20 points a second
                  (add_drone_point_by_domination).
  scoring         every second each held site nobody is taking scores 3 for
                  its team, 6 while one team holds all three (do_dom_X,
                  add_score), never past the goal - 1
  final stage     a team at the goal - 1 enters its final stage
                  (ck_complete_half_goal_trg_naf / _eden): its captures go
                  twice as fast. Once both teams are there respawns wait
                  20 s (ck_complete_all_half_goal_trg). A team in its final
                  stage holding all three sites, with no site's score moving,
                  counts down 10 ticks of 500 ms (start_scp's score,
                  ck_sub_final_score_trg); at 0 its last point wins the match
                  (ck_finish_game_trg_naf / _eden, add_finish_score).

start_scp's fields: user_index NAF's stage, user_data EDEN's stage (0 first,
1 final), score the final countdown. No rounds; the goal is the room's
score (gamemode_info score); the match also ends at game_limit_time (60
min) with the higher score winning.

Reached with !mode demolition2019 where match_settings "demolition_mode" is
on (login_flow DEM_MODE): the game only runs it with the launcher that adds
its gamemode_info entry (mode 72, gamemode_rule gamemode_dem_b) and an
English copy of the script's HUD text (tools/make_client_patches).
Both teams in their final stage: respawns wait 20 s (_respawn_penalty).
"""
from __future__ import annotations

import struct
import time

from . import scp

MODE = 72
GEN_MS = 10000                    # DEF_VALUE_GEN_DOMINATION_TIME
OBJECT_SCORE = 20000              # DEF_VALUE_OBJECT_SCORE
RECOVERY_DELAY_MS = 1500          # DEF_VALUE_DELAY_DOM_SCORE_TIME
RECOVERY_PER_TICK = 20000         # DEF_VALUE_AUTO_RECOVERY_DOM_SCORE
FINAL_RATE = 2                    # DEF_VALUE_ADD_DOM_SCORE_RATE
ADD_SCORE, ADD_SCORE_ALL = 3, 6   # DEF_VALUE_ADD_SCORE / _ALL_DOM, a second
DRONE_POINTS = 20                 # DEF_VALUE_ADD_DRONE_POINT, a second
HALF_GAP = 1                      # DEF_VALUE_HALF_GOAL_SCORE_GAP
FINAL_KEEP = 10                   # DEF_VALUE_FINAL_GOAL_KEEP_CNT (500 ms ticks)
RESPAWN_PENALTY_MS = 20000        # DEF_VALUE_RESPAWN_DELAY_PENALTY
LIMIT_MS = 3600000                # game_limit_time
GOAL = 500                        # the comment by DEF_VALUE_HALF_GOAL_SCORE_GAP: "500 - 1 = 499"
UPDATE_SECONDS = 0.5
SCORE_SECONDS = 1.0               # do_dom / reward_drone_point update_time
END_SECONDS = 5.0
FINAL_SECONDS = 0.4
NAF, EDEN, NONE = 0, 1, scp.TEAM_NONE
FIRST, SECOND = 0, 1
SITES = scp.SITES

S = scp.S


def active() -> bool:
    return scp.active() and S.get("mode") == MODE


def has_map(map_id) -> bool:
    return scp.has_map(map_id)


# ---------------------------------------------------------------------------
# messages

def _new_zone() -> dict:
    return {"team_id": NONE, "owner": 0, "state": 0, "flag": 0, "score": 0, "user_data": NONE,
            "enabled": False, "touch": 0}


def zone_body(site: str) -> bytes:
    z = S.get("zones", {}).get(site) or _new_zone()
    # scp.obj_state: its "flag" word is the object's hp, where the script
    # keeps the last progress time (proc_domination_score's out hp)
    return scp.obj_state(site, dict(z, flag=int(z.get("touch", 0)) & 0xFFFFFFFF))


def zone_c4(site: str) -> bytes:
    return b"\xc4" + zone_body(site)


def start_body(with_entities: bool = False) -> bytes:
    """start_scp (scp.START_SCP_KEY), as frn._state: user_index NAF's
    stage, user_data EDEN's, score the final countdown; with_entities (its
    c4): the ready markers lit while the sites come up. A 98 carries no
    entity list."""
    st = S.get("stage", {})
    lit = {scp.RDY[s] for s in SITES} if S.get("rdy_on") else set()
    ents = ([(e, i in lit) for i, e in enumerate(scp.START_SCP_ENTITIES)] if with_entities else ())
    return (scp.START_SCP_KEY + bytes([NONE])
            + struct.pack("<IIIIiI", st.get(NAF, FIRST), 0, 0, 0, int(S.get("keep", FINAL_KEEP)),
                          st.get(EDEN, FIRST))
            + b"\x01" + struct.pack("<I", len(ents))
            + b"".join(k + bytes([1 if on else 0]) for k, on in ents))


def start_c4() -> bytes:
    return b"\xc4" + start_body(True)


def _t(name: str, actor: int = 0) -> bytes:
    return scp.trigger(name, actor, start_body())


def _zt(name: str, site: str, actor: int = 0) -> bytes:
    return scp.trigger(f"{name}_{site}", actor, zone_body(site))


# ---------------------------------------------------------------------------
# match flow

def _play_ms(now: float) -> int:
    return int((now - S["t0"]) * 1000)


def _objective() -> None:
    """Each team's bots head for a site it doesn't hold: a free one first, else one the other team holds (Dec 12,
    the owner's video: every bot shared one goal, the first free site or A, so once blue held all three the red bots
    all ran to A and never took anything back). NAF from the front of the list, EDEN from the back, so the teams
    don't crowd one site; a team holding all three guards them (any site)."""
    from . import bots
    objectives = {}
    for team in (NAF, EDEN):
        free = [s for s in SITES if S["zones"][s]["team_id"] == NONE]
        theirs = [s for s in SITES if S["zones"][s]["team_id"] not in (NONE, team)]
        pick = free or theirs or list(SITES)
        site = pick[0] if team == NAF else pick[-1]
        objectives[team] = {"pos": scp.zone_centre(site), "bias": bots.OBJECTIVE_BIAS, "radius": bots.OBJECTIVE_RADIUS}
    bots._STATE["objectives"] = objectives
    sites = [s for s in SITES if S["zones"][s]["team_id"] == NONE] or list(SITES)
    bots._STATE["objective"] = scp.zone_centre(sites[0]) if sites else None


def start_match(map_id: int, now: float | None = None, win: int = GOAL, round_ms: int = LIMIT_MS,
                mode: int = MODE) -> list[bytes]:
    from . import bots
    now = time.monotonic() if now is None else now
    S.clear()
    S.update(phase="live", round=1, score={NAF: 0, EDEN: 0}, t0=now, map=int(map_id),
             goal=max(2, int(win or GOAL)), round_ms=int(round_ms or LIMIT_MS), mode=int(mode),
             zones={s: _new_zone() for s in SITES}, inside={s: {} for s in SITES}, opened=False,
             stage={NAF: FIRST, EDEN: FIRST}, keep=FINAL_KEEP, rdy_on=True, both_final=False,
             last_update=now, last_score=now, cap_ms={}, ended_at=None, winner=None)
    bots.RESPAWN = True
    bots._STATE["paused"] = False
    _objective()
    scp.note(f"demolition start on {map_id}, goal {S['goal']}")
    return [zone_c4(s) for s in SITES] + [start_c4()]


def _open(now: float) -> list[bytes]:
    """10 s in: the three sites on (complete_gen_domination_point)."""
    S["opened"] = True
    S["rdy_on"] = False
    for s in SITES:
        S["zones"][s]["enabled"] = True
    S["last_update"] = S["last_score"] = now
    out = [start_c4()] + [zone_c4(s) for s in SITES]
    out += [scp.trigger("ck_complete_gen_trigger", 0, b""), _t("init_start_scp_trg")]
    out += [_zt("init_dom", s) for s in SITES]
    return out


def _count(inside: dict, team: int) -> int:
    return sum(1 for t, _pid in inside.values() if t == team)


def _capturing(z: dict, inside: dict) -> int | None:
    """The side taking the site now (is_now_domination), or None."""
    if z["state"] != 1:
        return None
    if z["team_id"] == NONE:
        naf, eden = _count(inside, NAF), _count(inside, EDEN)
        if naf and not eden:
            return NAF
        if eden and not naf:
            return EDEN
        return None
    attack = EDEN if z["team_id"] == NAF else NAF
    if _count(inside, attack) and not _count(inside, z["team_id"]):
        return attack
    return None


def _update_site(site: str, now: float, dt_ms: int) -> list[bytes]:
    z = S["zones"][site]
    out: list[bytes] = []
    inside = scp_occupants(site)
    before = S["inside"].get(site, {})
    play = _play_ms(now)
    # coming in: start_dom (is_can_domination: not their own site, not being taken)
    for ent, (team, pid) in inside.items():
        if ent in before:
            continue
        if z["team_id"] != team and z["state"] == 0:
            z.update(owner=pid, state=1, user_data=team)
            out.append(_zt("start_dom", site, pid))
    # restart_user_dom: an unheld site, the other side now the only one in it
    if z["state"] == 1 and z["team_id"] == NONE:
        teams = {t for t, _p in inside.values()}
        if len(teams) == 1 and next(iter(teams)) != z["user_data"]:
            team = next(iter(teams))
            pid = next(p for t, p in inside.values() if t == team)
            z.update(owner=pid, user_data=team)
            out.append(_zt("restart_user_dom", site, pid))
    # leaving: cancel_dom (is_can_cancel_domination)
    if z["state"] == 1:
        empty = not inside if z["team_id"] == NONE else not _count(inside, EDEN if z["team_id"] == NAF else NAF)
        if empty:
            gone = next((p for e, (t, p) in before.items() if e not in inside), 0)
            z.update(owner=0, state=0, user_data=NONE)
            out.append(_zt("cancel_dom", site, gone))
    S["inside"][site] = inside
    side = _capturing(z, inside)
    if side is not None:
        # check_dom: proc_domination_score
        rate = _count(inside, side) * (FINAL_RATE if S["stage"].get(side) == SECOND else 1)
        z["score"] += dt_ms * rate * (1 if side == NAF else -1)
        z["touch"] = play
        out.append(_zt("check_dom", site))
    elif z["state"] == 0 and z["score"] != 0 and play - z["touch"] >= RECOVERY_DELAY_MS:
        # check_recovery_score: back towards 0
        step = min(RECOVERY_PER_TICK, abs(z["score"]))
        z["score"] += step if z["score"] < 0 else -step
        out.append(_zt("check_recovery_score_dom", site))
    if z["state"] != 0 and ((z["score"] >= OBJECT_SCORE and z["team_id"] != NAF)
                            or (z["score"] <= -OBJECT_SCORE and z["team_id"] != EDEN)):
        # check_complete_dom: proc_complete_domination
        z.update(team_id=NAF if z["score"] > 0 else EDEN, score=0, state=0, owner=z["owner"],
                 user_data=NONE)
        out.append(_zt("check_complete_dom", site, z["owner"]))
        S["keep"] = FINAL_KEEP
        out.append(_t("init_final_score_trg"))
        scp.note(f"demolition: site {site} taken by {z['team_id']} at {play} ms")
        _objective()
    return out


def scp_occupants(site: str) -> dict:
    """entity -> (team, player id) for everyone alive in the site."""
    from . import bots
    out = {}
    for ent, p in list(bots._PLAYERS.items()):
        if bots.zone_holder(p) and scp._inside(site, p["pos"]):        # (Dec 17: corpses in the zone)
            out[ent] = (p.get("team", 1), bots._pid(ent) or ent)
    for ent, b in list(bots._STATE.get("bots", {}).items()):
        if b.get("hp", 0) > 0 and b.get("pos") is not None and scp._inside(site, b["pos"]):
            out[ent] = (b.get("team", 0), bots._pid(ent) or ent)
    return out


def _held_by(team: int) -> int:
    return sum(1 for s in SITES if S["zones"][s]["team_id"] == team)


def _scores(now: float) -> list[bytes]:
    """Every second: do_dom for each held, uncontested site; the capturers'
    points (add_drone_point_by_domination)."""
    out: list[bytes] = []
    half = S["goal"] - HALF_GAP
    all_three = next((t for t in (NAF, EDEN) if _held_by(t) == len(SITES)), None)
    changed = False
    for s in SITES:
        z = S["zones"][s]
        inside = S["inside"].get(s, {})
        side = _capturing(z, inside)
        if side is not None:
            for ent, (t, _pid) in inside.items():
                if t == side:
                    out += scp._capture_points(ent, DRONE_POINTS)
        team = z["team_id"]
        if team == NONE or z["state"] == 1 or S["score"][team] >= half:
            continue
        if _count(inside, EDEN if team == NAF else NAF):
            continue
        add = ADD_SCORE_ALL if all_three == team else ADD_SCORE
        S["score"][team] = min(half, S["score"][team] + add)
        changed = True
        out.append(_zt("do_dom", s))
    if changed:
        out.append(scp.team_score_msg())
    return out


def _stages(now: float) -> list[bytes]:
    out: list[bytes] = []
    half = S["goal"] - HALF_GAP
    for team, name in ((NAF, "naf"), (EDEN, "eden")):
        if S["stage"][team] == FIRST and S["score"][team] == half:
            S["stage"][team] = SECOND
            out.append(_t(f"ck_complete_half_goal_trg_{name}"))
            scp.note(f"demolition: team {team} in its final stage")
    if not S["both_final"] and all(S["stage"][t] == SECOND for t in (NAF, EDEN)):
        S["both_final"] = True
        out.append(_t("ck_complete_all_half_goal_trg"))
        scp.note("demolition: both teams in their final stage, respawns wait 20 s")
    if S["both_final"]:
        _respawn_penalty()
    # the final countdown: a final-stage team holding all three, nothing moving
    holder = next((t for t in (NAF, EDEN) if S["stage"][t] == SECOND and _held_by(t) == len(SITES)), None)
    if holder is not None and S["keep"] > 0 and all(S["zones"][s]["score"] == 0 for s in SITES):
        S["keep"] -= 1
        out.append(_t("ck_sub_final_score_trg"))
    if holder is not None and S["keep"] <= 0:
        S["score"][holder] += HALF_GAP
        out.append(_t("ck_finish_game_trg_" + ("naf" if holder == NAF else "eden")))
        out.append(scp.team_score_msg())
        out += _finish(holder, now, scp.REASON_NONE)
    return out


def _respawn_penalty() -> None:
    """Both teams in their final stage: every respawn waits 20 s
    (set_respawn_delay_penalty, lua_call_respawn_delay(team, 20000, 20000)
    for both teams), players' and bots'. Set again every tick: a player
    joining puts the mode's own times back (bots.apply_rules); the next
    match's rules end it."""
    from . import bots
    wait = RESPAWN_PENALTY_MS / 1000.0
    bots.RESPAWN_DELAY_SECONDS = wait
    bots.PLAYER_RESPAWN_SECONDS = bots.BOT_RESPAWN_SECONDS = wait


def _finish(winner: int | None, now: float, reason: int) -> list[bytes]:
    from . import bots
    S["phase"] = "ended"
    S["ended_at"] = now
    S["winner"] = winner
    bots._STATE["paused"] = True
    bots._STATE["objective"] = None
    bots._STATE["objectives"] = {}
    scp.note(f"demolition end: winner {winner}, reason {reason}, score {S['score']}")
    return [b"\x3b\x0c"]


def tick(players, revive_player, broadcast, now: float | None = None) -> list[bytes]:
    from . import bots
    now = time.monotonic() if now is None else now
    phase = S.get("phase")
    if phase == "live":
        if not bots.is_live():
            return []
        out: list[bytes] = []
        play = _play_ms(now)
        if not S["opened"]:
            if play > GEN_MS:
                out += _open(now)
            return out
        if now - S["last_update"] >= UPDATE_SECONDS:
            dt_ms = max(0, int((now - S["last_update"]) * 1000))
            S["last_update"] = now
            for s in SITES:
                out += _update_site(s, now, dt_ms)
            out += _stages(now)
            if S.get("phase") != "live":
                return out
        if now - S["last_score"] >= SCORE_SECONDS:
            S["last_score"] = now
            out += _scores(now)
        if play >= S["round_ms"]:
            a, b = S["score"][NAF], S["score"][EDEN]
            out += _finish(NAF if a > b else EDEN if b > a else None, now, scp.REASON_TIMEOUT)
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
    """A player joining the match under way: the sites and start_scp as now."""
    out = [zone_c4(s) for s in SITES] + [start_c4()]
    if triggers and S.get("phase") == "live" and S.get("opened"):
        out.append(scp.trigger("ck_complete_gen_trigger", 0, b""))
    return out
