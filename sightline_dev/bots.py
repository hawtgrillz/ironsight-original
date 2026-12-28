# SPDX-License-Identifier: AGPL-3.0-only
"""Bots: recorded players kept in the match as targets, plus hit, kill,
respawn and grenade handling.

Bots are the players from the recorded match (their AddPlayer, ExecuteSkill
and recorded position). They stand still, take damage from the HitInfo the
client reports, die and come back after BOT_RESPAWN_SECONDS.

Message layouts used here (scene handlers in ironsight.exe):

  HitInfo 90 (client, UDP):   u32 target, u32 attacker, u16 weapon base,
                              f32 distance, 3 x vec3, u8, u8, ...
  Attack bf (0x140311430):    u32 target, u8 part, u32 damage (f32 bits),
                              u32, u32 attacker, u16 weapon, f32 distance,
                              u32 flags, 3 x vec3, u8, u8
  ChangeHP b9 (0x140313A10):  u32 entity, u8, f32 hp
  KillPlayer ae (0x14030FAE0):u8 0, u32 killer, u32 victim, u16 weapon,
                              u16 1, u32, u16 1, u32 killer, u32 object,
                              u32 time, u8 1, u8 0 (no extra u32), u8, u8, u8
  ResurrectionOtherCharacter bd (0x14030E7A0):
                              u32 entity, u8 1, u32 serial, loadout block
  AllCharacterStateInfo c7:   u8 mask, u32 entity, u8 tick, state; with mask
                              02 the state is 21 bytes then u32 time
  UseThrowWeapon 9b (client): u8 0, u32 thrower, u16 weapon, 36 bytes
                              (position, ?, direction), 16 bytes, u32 fuse
                              ms, u8
  UseThrowWeapon 9b (server, 0x140313620):
                              u16 weapon, u32 object, the same 36 + 16 bytes,
                              u8 1, u32 fuse ms, u32 thrower, u8 0, u8 1
  ChangeObjectState 99:       u8 1, u32 object, u32 1, u32 0, u32 time
  ObjectActivate 8f:          u32 object, vec3 position, vec3, f32 (10.0),
                              u8 0
"""

from __future__ import annotations

import bisect
import json
import math
import os
import struct
import sys
import threading
import time

from . import flightrec, matchstate

BOTS_ENABLED = True
BOT_COUNT = 4
BOT_HP = 100.0


def bot_full_hp(b: dict | None = None) -> float:
    """A bot's full health: its own max_hp (a cyborg's), else the custom room's Max HP for bots
    (_STATE["room_bot_hp"], login_flow "room_bot_hp"), else BOT_HP."""
    return float((b or {}).get("max_hp") or _STATE.get("room_bot_hp") or BOT_HP)
BODY_DAMAGE = 34.0
BOT_RESPAWN_SECONDS = 5.0
SEND_ATTACK = True      # Attack bf for player hits on bots: the client shows the hitmarker
                        # (field order fixed Oct 19; the Oct 18 crash was the old order)

# Movement (step 2 of the bot work): bots walk between random points of the
# map's navigation graph (map_nav.json: navmesh polygon centres in cm and
# their neighbours). State record (C7, mask 02) after mask/entity/tick:
#   u8 8, u32 move flags, f32 move speed (0..1), 3 x i16 position,
#   u16 pitch, u16 yaw, u16, u32 time
# Recorded players moving: 0x0800, 0x0900, 0x0a00, 0x0600 (directions) and
# 0x8600/0x8800 (0x8000 = sprint); 0 when standing.
BOTS_MOVE = True
# Gaits, from the official replays' player states (22 .rep files, Oct 21):
# the u32 at record+7 holds the movement code in its second byte (0x06 jog
# at ~460 cm/s, 0x86 sprint at ~716 cm/s) and the f32 at record+11 is the
# speed the animation plays at, about cm/s / 1000. Bots used code 0x08 at
# 260 cm/s with 0.6, so their legs ran more than twice as fast as they moved.
BOT_RUN_SPEED = 460.0        # cm/s
BOT_SPRINT_SPEED = 716.0
RUN_FLAGS = 0x0600
SPRINT_FLAGS = 0x8600
DEAD_STATE_SECONDS = 3.0     # a dead bot's body state keeps going out this long
DEAD_FLAGS = 0x19000300      # move flags of a dead character (most common in the replays)
DEAD_SETTLE_SECONDS = 0.3    # then record+6 goes 8 -> 0x10 (official: ~300 ms after the kill)
DEAD_STATE_BYTE = 0x10
KNOCKED_FLAGS = 3            # move flags of a knocked-down character, with DEAD_STATE_BYTE (their own game's states, Dec 22)
STATE_BYTE = 8               # record+6 of a player on foot (replays: 8 nearly always)
# Aiming (Oct 30: sniper bots "not scoping"). record+6 is 8 on foot,
# 10 aiming down the sights and 14 scoped and steadying (8 + 2, + 4), 16
# dead. Official, every player state around a shot (25 Sniper Match and 25
# Team Deathmatch recordings): a sniper goes 8 -> 10 about 1.5 s before the
# shot -> 14 for the last 0.3-1.2 s -> the shot -> 8 at once (the bolt); in
# Team Deathmatch 10 comes up to a second before the first shot (80% of
# them; the rest from the hip) and goes back to 8 within 0.2 s of the last.
# Bots always sent 8, so nobody ever saw one aim or scope in.
AIM_STATE_BYTE = 10
STEADY_STATE_BYTE = 14
AIM_LEAD = 0.5               # s before a shot that a bot aims in
AIM_HOLD = 0.15              # s it stays aimed after a shot (more shots due: stays)
SCOPE_LEAD = 1.5             # a sniper: scoped this long before its shot ...
STEADY_LEAD = 0.4            # ... steadying for the last part
BOLT_SECONDS = 0.6           # and down for the bolt after it


def aim_state(bot: dict, now: float) -> int:
    """record+6 for a living bot: aiming at its target before and while it
    shoots (see AIM_STATE_BYTE)."""
    if bot.get("target") is None or (bot.get("moving") and bot.get("gait") == "sprint"):
        return STATE_BYTE
    if bot.get("knife") or bot.get("throwing") or bot.get("snowballer") or now < bot.get("draw_until", 0.0):
        return STATE_BYTE        # a knife (or a grenade: bot_throw_hands; a snowball: bot_snowball_throw) in hand, or the gun still coming up: no aiming
    if bot.get("melee_only") or _melee_only() or room_melee_only(bot):
        # a knife and nothing to shoot (Nov 13, a player's test round, Cyborg): a cyborg, a Battle
        # Royale bot before it finds a gun, any bot in Melee. Their shots
        # were skipped, but the shot schedule still put them in the aiming
        # state, so every game drew them aiming empty-handed.
        return STATE_BYTE
    to_shot = bot.get("next_shot", 0.0) - now
    since = now - bot.get("shot_t", float("-inf"))
    if bot.get("scoped_gun"):
        if since < BOLT_SECONDS:
            return STATE_BYTE
        if to_shot <= STEADY_LEAD:
            return STEADY_STATE_BYTE
        return AIM_STATE_BYTE if to_shot <= SCOPE_LEAD else STATE_BYTE
    if to_shot <= AIM_LEAD or since < AIM_HOLD:
        return AIM_STATE_BYTE
    return STATE_BYTE
SPRINT_MIN_PATH = 1200.0     # sprint only for a long way ...
CALM_SECONDS = 4.0           # ... with no enemy seen for this long
HUNT_BIAS = 0.6              # share of new routes that head for an enemy
# Gun Game's pace (Dec 17, a tester's PC test, Paloo, free-for-all bots, 10 minutes: the leading bot reached level 8 of
# 18). The two official Gun Game recordings (82.rep, 6 players; lp 06.rep, 8): the leader reached level 8 at 142 s
# and 166 s and won (level 18, 36 points) at 406 s and 380 s; 17-29 kills a minute in all. Ours: 4 times slower or
# more. Between fights our bots also walk to look-outs and players' hold spots and stop there (HUNT_BIAS: 40% of new
# routes are not after anyone), the way a Team Deathmatch is played, not a Gun Game's run and gun. With _STATE
# "hunt_all" (login_flow: match setting "gungame_bot_rush" in Gun Game and Team Gungame, off by default) every new
# route goes for the nearest living enemy, and no bot stops at a hold spot. Scoring is untouched.
CHASE_SECONDS = 6.0          # go where an enemy was last seen, this long after
# (Nov 25, CTF clip: a bot fighting them lost them each time they ducked
# behind a box or peeked from a wall, took a full reaction time again when they showed, then wandered off to where
# they'd been instead of going for the flag. Match setting "bot_target_hold")
TARGET_HOLD_SECONDS = 2.5      # watches where its enemy went out of sight, and fires again at once if they show
CHASE_WITH_OBJECTIVE_CM = 1500.0   # with a flag / bomb / point to go for, it only chases an enemy lost this near

# Survives hot reloads of this module (matchstate is not reloaded).
_STATE = matchstate.__dict__.setdefault("BOT_STATE", {
    "bots": {},        # entity -> dict(id, af, c3, record, hp, dead_until, block)
    "lock": threading.RLock(),
    "serial": 0x400,
    "object": 0x700,
    "timers": [],      # (due monotonic, callable)
})

# kept in matchstate: a hot reload in the middle of a match emptied these, and
# the bots stopped moving and saw through walls until the next match (Oct 22, every time a fix went live mid-match)
_NAV: dict = _STATE.setdefault("nav", {})


def server_ms() -> int:
    """The match clock every client runs on: milliseconds since the server
    started (+1,000,000), the same in every module and across hot reloads.
    Pingtime AB sets the clients' clocks from it (login_flow.pingtime), so
    every time field we send (KillPlayer, drone states, drops) uses it too."""
    zero = matchstate.__dict__.get("SERVER_CLOCK_ZERO")
    if zero is None:
        # carry on the clock an earlier version of login_flow started
        zero = matchstate.__dict__.get("LOGIN_FLOW_STATE", {}).get("_clock_zero", time.monotonic())
        zero = matchstate.__dict__.setdefault("SERVER_CLOCK_ZERO", zero)
    return int((time.monotonic() - zero) * 1000 + 1_000_000) & 0xFFFFFFFF


def _now_ms() -> int:
    return server_ms()


# Which recorded players become bots, and on which side. The loadout
# block's first byte is the team (the local player is 1); 0x3DE is moved to
# the player's side so each team gets two bots.
BOT_ROSTER = [(0x2C8, 0), (0x353, 0), (0x45F, 1), (0x3DE, 1)]
# 17.rep has only four other players; more bots are copies of a recorded one
# under a new player id and entity: (source entity, team, new entity, new id).
BOT_CLONES = [(0x2C8, 0, 0x1F01, 0x7F0001), (0x45F, 1, 0x1F02, 0x7F0002),
              (0x353, 0, 0x1F03, 0x7F0003), (0x3DE, 1, 0x1F04, 0x7F0004),
              # Oct 27, the owner: rooms filled to 12 with bots (six a side)
              (0x2C8, 0, 0x1F05, 0x7F0005), (0x45F, 1, 0x1F06, 0x7F0006),
              (0x353, 0, 0x1F07, 0x7F0007), (0x3DE, 1, 0x1F08, 0x7F0008)]
BOTS_PER_TEAM = 2
TEAM_BOTS = None         # {team: bots} instead of BOTS_PER_TEAM for each (Duel: {1: 0, 0: 1})


def tail_len(b: bytes, end: int) -> int:
    """Bytes in the tail of a loadout block ending at end (f32 hp, f32, vec3
    position, vec3 rotation, ..., u8 n + role, u8): 35 with no role, 35 + n
    with one (GunGame's "gungame_player", Oct 29). The spawn position is at
    end - tail_len + 8."""
    if end >= 2 and b[end - 2] == 0:
        return 35
    for n in range(1, 33):
        i = end - 2 - n
        if i >= 0 and b[i] == n and all(0x20 < c < 0x7F for c in b[i + 1:end - 1]):
            return 35 + n
    return 35


FFA_TEAM = 2      # Free For All: every character's team byte (login_flow.FFA_TEAM)
OWN_TEAM_BOTS = 18  # Battle Royale's own team bytes for bots (login_flow.OWN_TEAM_FIRST: players 2-17)


SQUAD_SIZE = 3      # Battle Royale's partymax (gamemode_info.xml mode 45)


NPC_BYTE = 3              # gamemode_common.lua E_TEAM_ID_NPC


def squad_byte(key) -> int:
    """Battle Royale's squad (Dec 9): the team byte for key, ("player", slot) or ("bot", entity). The game's
    Battle Royale takes a shared team byte as squad mates and only knows bytes 0-6 (past 6 it crashes going back
    to the room, 6 crashes mid-match): _STATE["squad_bytes"].
    (Dec 24, a tester: a Solo match shown as two teams) The bots are placed before the first player has a byte, so they took
    all of them and the player shared theirs with three bots, squad mates in a match of everyone against everyone. Now the
    bots keep off the first bytes, two of them or as many as there are players, and are each other's mates only in name
    (the server's rules know no sides here). 3 is the game's NPC side and 5 the spectators': it leaves both out of the
    scoreboard (0x1402f15e7), so nobody gets those: four players can be on their own."""
    of = _STATE.setdefault("squad_of", {})
    if key in of:
        return of[key]
    pool = [int(x) for x in (_STATE.get("squad_bytes") or [0, 1, 2, 3, 4])]
    pool = [x for x in pool if x not in (NPC_BYTE, SPECTATOR_TEAM)] or pool
    if key[0] == "player":
        taken = {v for k, v in of.items() if k[0] == "player"}
        free = [x for x in pool if x not in taken]
        pick = free[0] if free else pool[int(key[1]) % len(pool)]
    else:
        players = {v for k, v in of.items() if k[0] == "player"}
        count = {x: sum(1 for v in of.values() if v == x) for x in pool}
        kept = min(len(pool) - 1, max(2, len(players), len(_PLAYERS)))
        open_ = [x for x in pool[kept:] if x not in players]
        pick = min(open_ or [x for x in pool if x not in players] or pool, key=lambda x: count[x])
    of[key] = pick
    return pick


def _place(af: bytes, ent_at: int, end: int, team: int, pos) -> bytes:
    """Set the team byte and, when pos is given, the spawn position (the
    block's tail: f32 hp, f32, vec3 position, ...). In Free For All the
    byte is 2 for everyone, as official (the bot keeps its nominal side
    for where it spawns)."""
    b = bytearray(af)
    b[ent_at + 4] = FFA_TEAM if _STATE.get("ffa") else team
    if team == NPC_BYTE:
        # a mode's NPC (Battle Royale's Drop Bots) stays on the NPC side: everyone's enemy, and not on the scoreboard
        b[ent_at + 4] = NPC_BYTE
    elif _STATE.get("squad_bytes"):
        # Battle Royale's squads (login_flow, match setting brm_squad_bytes): the bots fill squads of up to
        # SQUAD_SIZE on the team bytes the real players don't have
        ent = struct.unpack_from("<I", b, ent_at)[0]
        b[ent_at + 4] = squad_byte(("bot", ent)) & 0xFF
    elif _STATE.get("brm_team_byte") is not None:
        # Battle Royale: everyone on one chosen byte (login_flow, match setting brm_team_byte)
        b[ent_at + 4] = int(_STATE["brm_team_byte"]) & 0xFF
    elif _STATE.get("own_teams"):
        # Battle Royale: a team byte of its own (login_flow.OWN_TEAM_FIRST)
        ent = struct.unpack_from("<I", b, ent_at)[0]
        own = _STATE.setdefault("own_team_of", {})
        if ent not in own:
            own[ent] = int(_STATE.get("own_team_bots", OWN_TEAM_BOTS)) + len(own)
        b[ent_at + 4] = own[ent] & 0xFF
    if pos is not None:
        struct.pack_into("<3f", b, end - tail_len(b, end) + 8, *pos)
        face = spawn_facing(pos)
        if face is not None:
            struct.pack_into("<3f", b, end - tail_len(b, end) + 20, 0.0, face, 0.0)
    return bytes(b)


# Which way a bot faces when it spawns (Oct 31). Their character blocks kept the recording's facing, from
# wherever its player had spawned. Now: the facing the official server gave
# its nearest spawn point (login_flow.spawn_yaw, the same as a player's:
# _STATE["spawn_yaw_hook"]), else towards the middle of the map's spawn
# points. Degrees; the state's u16 yaw is degrees / 360 * 65536 (6,498
# official respawns: the first state after a bd carries the block's yaw).
def spawn_facing(pos):
    if pos is None or not BOT_SPAWN_FACING:
        return None
    hook = _STATE.get("spawn_yaw_hook")
    if hook is not None:
        try:
            yaw = hook(pos)
        except Exception:
            yaw = None
        if yaw is not None:
            return float(yaw)
    pool = _STATE.get("spawn_pool") or {}
    pts = pool.get("all") or ((pool.get("team_a") or []) + (pool.get("team_b") or []))
    if not pts:
        return None
    cx = sum(p[0] for p in pts) / len(pts)
    cz = sum(p[2] for p in pts) / len(pts)
    if (cx - pos[0]) ** 2 + (cz - pos[2]) ** 2 < 1.0:
        return None
    u = _yaw_to(pos, (cx, pos[1], cz))
    return (u / 65536.0 * 360.0 + 180.0) % 360.0 - 180.0


BOT_SPAWN_FACING = True


def _face_u16(deg: float) -> int:
    return int(round(deg / 360.0 * 65536.0)) & 0xFFFF


# NPC bots: AddPlayer with its flag byte (just before the entity) set to 1,
# followed by two u8-length strings, the npc_property and npc_modifier names
# (handler 0x14030DBA0 -> 0x14023D960 builds the character from them). The
# Bot Deathmatch modes spawn these (npc_spawn_group.xml sg_pve_bvp_easy).
NPC_NAMES = {0: ["AI_Bear", "AI_Lucas", "AI_Mason", "AI_Viktor", "AI_Hunter", "AI_Dmitri"],
             1: ["AI_Noah", "AI_Jester", "AI_Riley", "AI_Owen", "AI_Caleb", "AI_Logan"]}


# NPC-type bots (flag 1) get NPC name tags but are not on the scoreboard;
# player-type bots are. The Bot Deathmatch scoreboard listed its bots, so
# player-type bots are used, named after the mode's NPCs.
NPC_FLAG = False
BOT_DISPLAY_NAMES = {"AI_Bear": "Bear", "AI_Lucas": "Lucas", "AI_Noah": "Noah", "AI_Jester": "Jester",
                     "AI_Mason": "Mason", "AI_Viktor": "Viktor", "AI_Riley": "Riley", "AI_Owen": "Owen",
                     "AI_Hunter": "Hunter", "AI_Dmitri": "Dmitri", "AI_Caleb": "Caleb", "AI_Logan": "Logan"}


def _wstr(text: str) -> bytes:
    data = text[:16].encode("utf-16-le")
    return bytes([len(data)]) + data


def _rename(af: bytes, ent_at: int, name: str) -> tuple[bytes, int]:
    """AddPlayer with a new name and an empty clan (u32 id, wstr name, wstr
    clan, u8 flag, u32 entity, ...). Returns it and the new entity offset."""
    return _named(af, ent_at, "[BOT] " + name)


def _named(af: bytes, ent_at: int, name: str) -> tuple[bytes, int]:
    """AddPlayer with exactly this name and an empty clan."""
    head = af[:5] + _wstr(name) + _wstr("")
    rest = af[ent_at - 1:]
    return head + rest, len(head) + 1


def _npc_af(af: bytes, ent_at: int, prop: str, modifier: str) -> tuple[bytes, int]:
    extra = bytes([len(prop)]) + prop.encode() + bytes([len(modifier)]) + modifier.encode()
    return af[:ent_at - 1] + b"\x01" + extra + af[ent_at:], ent_at + len(extra)


def set_nav(graph: dict | None) -> None:
    """Navigation graph for the current map: {"nodes": [[x, y, z]], "edges": [[...]]}."""
    _NAV.clear()
    if graph:
        _NAV.update(graph)


def _sync_nav_heights() -> None:
    """Nodes whose height follows a moving part of the map (Ironwork's press:
    the plate's top while it is down, the floor under it while it is up;
    hazards.press_node_heights through _STATE["nav_heights_hook"]). A bot
    standing on such a node goes with it, and one on its way there walks to
    the new height. Call with _STATE["lock"] held."""
    fix = _STATE.get("bed_height_hook")       # every bot in a moving part's bed (hazards.press_floor_at)
    if fix is not None:
        for bot in _STATE.get("bots", {}).values():
            pos = bot.get("pos")
            if pos is None or bot.get("hp", 1) <= 0:
                continue
            try:
                y = fix(pos)
            except Exception:
                y = None
            if y is not None and abs(y - pos[1]) > 1.0:
                bot["pos"] = [pos[0], y, pos[2]]
                bot["seg_y"] = y
    hook = _STATE.get("nav_heights_hook")
    nodes = _NAV.get("nodes")
    if hook is None or not nodes:
        return
    try:
        want = hook() or {}
    except Exception:
        return
    for i, y in want.items():
        if not 0 <= i < len(nodes) or nodes[i][1] == y:
            continue
        old = nodes[i][1]
        nodes[i] = [nodes[i][0], y, nodes[i][2]]
        for bot in _STATE.get("bots", {}).values():
            pos = bot.get("pos")
            if (pos is not None and abs(pos[1] - old) <= 40.0
                    and math.hypot(pos[0] - nodes[i][0], pos[2] - nodes[i][2]) <= 150.0):
                bot["pos"] = [pos[0], y, pos[2]]
                bot["seg_y"] = y


# The nearest bot-path point (Nov 17, the owner). A scan of every point (Riverside 3,811, Dam 3,247) with a
# Python key for each, several times per bot per think: the second biggest
# holder of the bots' lock at North America's peak (lock_held, Nov 17, when 1,293 hits waited 85-341 ms). The points go into
# NEAREST_CELL squares by x, z (built again when the list is replaced: the
# map, a match's own boxes); a search looks at the squares around the spot,
# ring by ring, until no farther square can hold a nearer point. The same
# answer as the scan, ties to the lowest index; NEAREST_GRID False = the scan.
NEAREST_GRID = True
NEAREST_CELL = 400.0
_NEAREST_IDX: dict = {}


def _nearest_index(nodes) -> dict:
    g = _NEAREST_IDX
    if g.get("nodes") is not nodes or g.get("n") != len(nodes):
        c = NEAREST_CELL
        cells: dict = {}
        for i, n in enumerate(nodes):
            cells.setdefault((int(n[0] // c), int(n[2] // c)), []).append(i)
        keys = list(cells) or [(0, 0)]
        g.clear()
        g.update(nodes=nodes, n=len(nodes), cells=cells, cell=c,
                 i0=min(k[0] for k in keys), i1=max(k[0] for k in keys),
                 k0=min(k[1] for k in keys), k1=max(k[1] for k in keys))
    return g


def _nearest_scan(nodes, pos) -> int:
    return min(range(len(nodes)), key=lambda i: (nodes[i][0] - pos[0]) ** 2 + (nodes[i][2] - pos[2]) ** 2
               + 4 * (nodes[i][1] - pos[1]) ** 2)


def _nearest(pos) -> int | None:
    nodes = _NAV.get("nodes") or []
    if not nodes or pos is None:
        return None
    if not NEAREST_GRID or len(nodes) < 64:
        return _nearest_scan(nodes, pos)
    g = _nearest_index(nodes)
    c, cells = g["cell"], g["cells"]
    px, py, pz = float(pos[0]), float(pos[1]), float(pos[2])
    cx, cz = int(px // c), int(pz // c)
    last = max(abs(cx - g["i0"]), abs(g["i1"] - cx), abs(cz - g["k0"]), abs(g["k1"] - cz))
    best, best_d = None, float("inf")
    r = 0
    while r <= last:
        if r == 0:
            ring = [(cx, cz)]
        else:
            ring = [(i, cz - r) for i in range(cx - r, cx + r + 1)] + [(i, cz + r) for i in range(cx - r, cx + r + 1)]
            ring += [(cx - r, k) for k in range(cz - r + 1, cz + r)] + [(cx + r, k) for k in range(cz - r + 1, cz + r)]
        for key in ring:
            for i in cells.get(key, ()):
                n = nodes[i]
                d = (n[0] - px) ** 2 + (n[2] - pz) ** 2 + 4 * (n[1] - py) ** 2
                if d < best_d or (d == best_d and i < best):
                    best, best_d = i, d
        # every point not looked at yet is at least r squares away in x or z
        if best is not None and (r * c) ** 2 >= best_d:
            break
        r += 1
    return best if best is not None else _nearest_scan(nodes, pos)


# A route's first steps from where the bot stands (Nov 14: on
# Rust a bot ran into a stack of cargo boxes in the yard by the long tank and
# was gone). A route starts at the nav point nearest the bot (_nearest: by
# distance, walls or not) and the bot walked straight from where it stood to
# the point after that one. Between points (after a fight move or a cover
# run) that straight line could cut through boxes or a wall's corner. Now
# the route starts at the nearest point the bot can walk to in a clear
# straight line (of START_CANDIDATES), and the start point is skipped only
# when the next one is in a clear straight line too. Only with a 3D sight
# grid; "walk_clear_start": false = as before.
WALK_CHECK_HEIGHTS = (60.0, 120.0)
START_CANDIDATES = 6
# Up onto the floor above in one step (Dec 27, a server's log, 35 "bot_jump" in 146 matches: 13 of them 3.1 to 4.8 m
# straight up; seen again in simulated matches). Three ways, one match setting, "bot_no_up_jumps" (default off = as before):
#  - a route began at the nearest point even when that one is on the floor above (Rust, on a crate under the stack): now at
#    the nearest one no more than START_RISE higher, unless a ladder or a lift goes up there;
#  - on the way down, under a floor (Station's stairs), the floor looked for from the leg's start was the one overhead
#    (_advance);
#  - a bot riding a lift stands still, so it was let down to the shaft's floor and put back in the car every tick (_settle).
START_RISE = 150.0           # cm


def _start_level(pos, here: int, nodes) -> int:
    """The point to start at instead of here, a point on the floor above; here when there is none."""
    n = nodes[here]
    if (n[1] - pos[1] <= START_RISE or _elevator_for(here) is not None
            or (math.hypot(n[0] - pos[0], n[2] - pos[2]) <= LADDER_XZ
                and _ladder_col(pos[0], pos[2], n[0], n[2], pos[1], n[1]) is not None)):
        return here
    import heapq
    near = heapq.nsmallest(START_CANDIDATES, (i for i, p in enumerate(nodes) if p[1] - pos[1] <= START_RISE),
                           key=lambda i: (nodes[i][0] - pos[0]) ** 2 + (nodes[i][2] - pos[2]) ** 2
                           + 4 * (nodes[i][1] - pos[1]) ** 2)
    return next((i for i in near if _walk_clear(pos, nodes[i])), near[0] if near else here)


def _walk_clear(a, b) -> bool:
    """Can a bot walk straight from a to b (feet positions)? Nothing solid
    at knee and chest height on the way (True without a 3D grid)."""
    grid = _STATE.get("sight3d")
    if grid is None or a is None or b is None:
        return True
    try:
        return all(grid.clear((a[0], a[1] + h, a[2]), (b[0], b[1] + h, b[2]), 20.0, 20.0)
                   for h in WALK_CHECK_HEIGHTS)
    except Exception:
        return True


def _start_node(pos) -> int | None:
    """The nav point a route from pos starts at: the nearest one the bot can
    walk to in a straight line, else the nearest (see WALK_CHECK_HEIGHTS)."""
    here = _nearest(pos)
    if (here is None or not _STATE.get("walk_clear_start", True)
            or _STATE.get("sight3d") is None):
        return here
    nodes = _NAV.get("nodes") or []
    if _STATE.get("no_up_jumps"):
        level = _start_level(pos, here, nodes)
        if level != here:
            return level
    if _walk_clear(pos, nodes[here]):
        return here
    import heapq
    near = heapq.nsmallest(START_CANDIDATES, range(len(nodes)),
                           key=lambda i: (nodes[i][0] - pos[0]) ** 2 + (nodes[i][2] - pos[2]) ** 2
                           + 4 * (nodes[i][1] - pos[1]) ** 2)
    for i in near:
        if i != here and _walk_clear(pos, nodes[i]):
            return i
    return here


# A bot already on its route's first leg goes on along it (Dec 18, the headless smoke sweep:
# Melee and Boxing on Observatory stalled with the last bots frozen for the rest of the round). A knife bot works its
# route out again every tick (_melee_route). On a leg the official players took over a railing (Observatory's
# 238 -> 456: solid from 30 to 90 cm over the walk, a vault), the line from the bot to the leg's end is never "walk
# clear", so the start point stayed in the route and the bot turned back to it; one step on, the same again: it
# stood 45 cm off the point for good. Now a bot on the first leg itself (within FROM_HERE_LEG_CM of its line, past
# its start) leaves the start point out. _STATE "on_leg_start" (match setting "bot_on_leg_start", default off).
FROM_HERE_LEG_CM = 60.0
FROM_HERE_LEG_Y = 120.0


def _on_leg(pos, a, b) -> bool:
    """pos (feet) on the leg a -> b: within FROM_HERE_LEG_CM of its line across, past a and short of b, near its
    height there."""
    dx, dz = b[0] - a[0], b[2] - a[2]
    L2 = dx * dx + dz * dz
    if L2 <= 1.0:
        return False
    k = ((pos[0] - a[0]) * dx + (pos[2] - a[2]) * dz) / L2
    if not 0.0 < k < 1.0:
        return False
    if math.hypot(a[0] + dx * k - pos[0], a[2] + dz * k - pos[2]) > FROM_HERE_LEG_CM:
        return False
    return abs(a[1] + (b[1] - a[1]) * k - pos[1]) <= FROM_HERE_LEG_Y


def _from_here(pos, route: list) -> list:
    """A route (from its start point) as the bot walks it from pos: its
    start point left out only when the point after it is in a clear line
    (or, with "on_leg_start", when the bot is on that first leg already)."""
    if len(route) < 2 or not _STATE.get("walk_clear_start", True):
        return list(route[1:])
    nodes = _NAV.get("nodes") or []
    if _walk_clear(pos, nodes[route[1]]):
        return list(route[1:])
    if _STATE.get("on_leg_start", False) and pos is not None and _on_leg(pos, nodes[route[0]], nodes[route[1]]):
        return list(route[1:])
    return list(route)


def _blocked_links() -> set:
    """(u, v) links a bot can't take right now, both ways: through a window
    that is still whole (login_flow's "link_blocked_hook")."""
    hook = _STATE.get("link_blocked_hook")
    out = set()
    if hook is not None:
        try:
            out = set(hook() or ())
        except Exception:
            out = set()
    if _STATE.get("elevator_closed"):
        out |= elevator_blocked_links()
    return out


STRANDED_SECONDS = 3.0


# (Dec 18, Oceanfront: "the one stuck spot left at the bow after docking") Points
# 726-730 (x 2090-2277, y 518, z -674..80) between the docked bow and the quay: the bow's links to them close when lock
# gate 3 stands (77 s, hazards.gate_blocked_links) and the quay's are closed by the ship (ship_blocked_links). A bot
# that walked in from the docked bow before 77 s is shut in a 5-point pocket for the rest of the round; each point
# still has open links (to the other four), so _unstrand never moved it ("empty grid column": the five have no floor
# in the map's grid, the batch-8 points). "bot_unstrand_pockets" (default off): a point that reaches at most
# POCKET_MAX points over open links counts as stranded too, and the bot steps to the nearest point outside its pocket
# that reaches more.
POCKET_MAX = 8


def _open_reach(start: int, blocked, edges, limit: int) -> set:
    """The points start reaches over open links, up to limit + 1 of them."""
    seen, stack = {start}, [start]
    while stack and len(seen) <= limit:
        u = stack.pop()
        for v in edges[u] if 0 <= u < len(edges) else ():
            if v not in seen and (u, v) not in blocked and 0 <= v < len(edges):
                seen.add(v)
                stack.append(v)
    return seen


def _unstrand(bot: dict, here: int, nodes) -> None:
    """A bot whose point has every link closed (Dam: a lift point with no
    floor under it, lowered while the bot stood there) found no route, tick
    after tick, and hung in the air until the lift came back up (Nov 1
    review of 05db81a3: 22 such points). After STRANDED_SECONDS it steps to
    the nearest point that has an open link."""
    edges = _NAV.get("edges") or []
    if not (0 <= here < len(edges)) or not edges[here]:
        return
    blocked = _blocked_links()
    pocket = None
    if blocked and any((here, v) not in blocked for v in edges[here]) and _STATE.get("unstrand_pockets"):
        reach = _open_reach(here, blocked, edges, POCKET_MAX)
        if len(reach) <= POCKET_MAX:
            pocket = reach                   # shut in a few points (see above)
    if not blocked or (pocket is None and any((here, v) not in blocked for v in edges[here])):
        bot.pop("stranded_at", None)
        return
    now = time.monotonic()
    since = bot.setdefault("stranded_at", now)
    if now - since < STRANDED_SECONDS:
        return
    pos = bot.get("pos")
    best, best_d = None, None
    for i, n in enumerate(nodes):
        if i == here or i >= len(edges) or not any((i, v) not in blocked for v in edges[i]):
            continue
        d = (n[0] - pos[0]) ** 2 + (n[2] - pos[2]) ** 2 + (n[1] - pos[1]) ** 2
        if best_d is not None and d >= best_d:
            continue
        if pocket is not None and (i in pocket or len(_open_reach(i, blocked, edges, POCKET_MAX)) <= POCKET_MAX):
            continue
        best, best_d = i, d
    if best is not None:
        bot["pos"] = list(nodes[best])
        bot["seg_y"] = nodes[best][1]
        bot.pop("stranded_at", None)


def _route(start: int, goal: int, bot: dict | None = None, rng=None) -> list[int]:
    """Breadth-first path over the navigation graph (node indices), not
    through a window that is still whole (_blocked_links), and for a bot
    with "no_climb" (a Takeover Metal Reaper) not up a ladder or a jump
    (_walker_links). With rng (_varied_route), one of the shortest at random."""
    edges = _NAV.get("edges") or []
    if not (0 <= start < len(edges) and 0 <= goal < len(edges)):
        # (Nov 27: bot_pump IndexError at "for v in edges[u]", 552 times in a row) a node index from
        # another map's paths (a bot's route or goal kept across a map change): no route, the bot picks again
        return []
    blocked = _blocked_links()
    if bot is not None and bot.get("no_climb"):
        blocked = blocked | _walker_links()
    if bot is not None and _npc_off_elevators(bot):
        blocked = blocked | _elevator_links()
    prev = {start: None}
    queue = [start]
    for u in queue:
        if u == goal:
            break
        links = edges[u]
        if rng is not None and len(links) > 1:
            links = list(links)
            rng.shuffle(links)
        for v in links:
            if v not in prev and (not blocked or (u, v) not in blocked):
                prev[v] = u
                queue.append(v)
    if goal not in prev:
        return []
    out, u = [], goal
    while u is not None:
        out.append(u)
        u = prev[u]
    return out[::-1]


# No way to where it has to go (Oceanfront before the ship has docked, a round whose bomb site is across it): the bot
# stood where it was, at its spawn for up to 28 s (Dec 22, 30 simulated matches). With "bot_near_goal" it goes as near as
# its paths lead (NEAR_GOAL_CM nearer at least), and on from there once the way is open.
NEAR_GOAL_CM = 300.0
NEAR_GOAL_EVERY = 1.0


def _near_route(start: int, goal: int, bot: dict | None = None) -> list[int]:
    """The path to the point nearest goal that can be reached from start, [] when that is no nearer than start."""
    edges, nodes = _NAV.get("edges") or [], _NAV.get("nodes") or []
    if not (0 <= start < len(edges) and 0 <= goal < len(nodes)):
        return []
    blocked = _blocked_links()
    if bot is not None and bot.get("no_climb"):
        blocked = blocked | _walker_links()
    if bot is not None and _npc_off_elevators(bot):
        blocked = blocked | _elevator_links()
    g, prev, queue = nodes[goal], {start: None}, [start]
    for u in queue:
        for v in edges[u]:
            if v not in prev and 0 <= v < len(nodes) and (not blocked or (u, v) not in blocked):
                prev[v] = u
                queue.append(v)
    best = min(queue, key=lambda i: math.dist(nodes[i][:3], g[:3]))
    if math.dist(nodes[best][:3], g[:3]) > math.dist(nodes[start][:3], g[:3]) - NEAR_GOAL_CM:
        return []
    out, u = [], best
    while u is not None:
        out.append(u)
        u = prev[u]
    return out[::-1]


# Recorded routes walked (Dec 13). The routes players recorded with !route
# (map_nav_routes.json "walks": the spots every 3 m, the team its name gives: EDEN / NAF) are walked as they were
# walked: a bot choosing a goal of its own (not chasing, not an objective's, not a bomber's) takes, at
# _STATE "route_walks" odds (match_settings "bot_route_walks", 0 = off), a route of its team that passes within
# ROUTE_WALK_JOIN_CM, from its point nearest the bot to its end; where the route crosses another, it turns onto
# that one at ROUTE_WALK_TURN odds. At the end it picks a new goal as usual (no standing on the last spot).
ROUTE_WALK_JOIN_CM = 2500.0
ROUTE_WALK_TURN = 0.25
ROUTE_WALK_BRIDGE = 6            # hops allowed between two route spots whose points aren't linked
_WALKS: dict = {"key": None, "walks": [], "at": {}}


def _walk_nodes() -> tuple:
    """([(team, [node, ...]), ...], {node: [(walk, position), ...]}) for the graph's walks (worked out once per graph)"""
    nodes = _NAV.get("nodes")
    key = (id(nodes), id(_NAV.get("walks")))
    if _WALKS["key"] != key:
        walks, at = [], {}
        for w in _NAV.get("walks") or ():
            seq = []
            for p in w.get("pts") or ():
                n = _nearest(p)
                if n is not None and (not seq or seq[-1] != n):
                    seq.append(n)
            if len(seq) >= 3:
                for j, n in enumerate(seq):
                    at.setdefault(n, []).append((len(walks), j))
                walks.append((w.get("team"), seq))
        _WALKS.update(key=key, walks=walks, at=at)
    return _WALKS["walks"], _WALKS["at"]


def _route_walk(bot: dict, here: int, rng) -> list:
    """the path (from here) along a recorded route, or [] (see ROUTE_WALK_JOIN_CM)"""
    chance = float(_STATE.get("route_walks") or 0.0)
    if chance <= 0.0 or bot.get("focus") is not None or bot.get("flag_run") or bot.get("bomber") or rng.random() >= chance:
        return []
    walks, at = _walk_nodes()
    if not walks:
        return []
    nodes, edges = _NAV["nodes"], _NAV.get("edges") or []
    pos, team = bot["pos"], bot.get("team")
    cands = []
    for wi, (wt, seq) in enumerate(walks):
        if wt is not None and team in (0, 1) and wt != team:
            continue
        j = min(range(len(seq) - 1), key=lambda i: math.dist(nodes[seq[i]], pos))
        if math.dist(nodes[seq[j]], pos) <= ROUTE_WALK_JOIN_CM:
            cands.append((wi, j))
    if not cands:
        return []
    wi, j = rng.choice(cands)
    path = _route(here, walks[wi][1][j], bot)
    if not path:
        return []
    seen = set(path)
    while True:
        seq = walks[wi][1]
        if j + 1 >= len(seq):
            break
        u, v = seq[j], seq[j + 1]
        if v in seen:
            break
        n0 = len(path)
        if v in edges[u]:
            path.append(v)
        else:
            bridge = _route(u, v, bot)
            if not bridge or len(bridge) - 1 > ROUTE_WALK_BRIDGE or any(b in seen for b in bridge[1:]):
                break
            path.extend(bridge[1:])
        seen.update(path[n0:])
        j += 1
        other = [(w2, j2) for w2, j2 in at.get(v, ()) if w2 != wi and j2 + 1 < len(walks[w2][1])
                 and (walks[w2][0] is None or team not in (0, 1) or walks[w2][0] == team)]
        if other and rng.random() < ROUTE_WALK_TURN:
            wi, j = rng.choice(other)
    return path if len(path) >= 3 else []


# Some randomness in which way a bot goes (Dec 11). Routes were the fewest hops, the first found in a fixed order, so every bot going from one area to another
# took the very same way, the same doors and the same corridor, match after match. With "route_variety" (match_settings
# "bot_route_variety", off = as before), a bot's own wander, hunt and objective routes take one of the shortest ways at
# random, and ROUTE_DETOUR_CHANCE of the longer ones go by way of a point off the shortest way, near the middle of
# the trip, when that costs at most ROUTE_DETOUR_STRETCH times the hops and doesn't double back. Fights, cover, and a
# bot with an errand of its own (a bomb or flag carrier's site, a bomber) keep the shortest.
ROUTE_DETOUR_CHANCE = 0.35
ROUTE_DETOUR_STRETCH = 1.4
ROUTE_DETOUR_MIN_HOPS = 6
ROUTE_DETOUR_TRIES = 3


def _varied_route(start: int, goal: int, bot: dict, rng) -> list[int]:
    if not _STATE.get("route_variety") or rng is None:
        return _route(start, goal, bot)
    if bot.get("focus") is not None or bot.get("flag_run") or bot.get("bomber"):
        return _route(start, goal, bot)
    direct = _route(start, goal, bot, rng)
    if len(direct) < ROUTE_DETOUR_MIN_HOPS or rng.random() >= ROUTE_DETOUR_CHANCE:
        return direct
    nodes = _NAV.get("nodes") or []
    if not (0 <= start < len(nodes) and 0 <= goal < len(nodes)):
        return direct
    a, b = nodes[start], nodes[goal]
    mid = ((a[0] + b[0]) / 2.0, (a[2] + b[2]) / 2.0)
    reach = max(300.0, math.hypot(b[0] - a[0], b[2] - a[2]) * 0.5)
    on_way = set(direct)
    cands = [i for i, n in enumerate(nodes)
             if i not in on_way and math.hypot(n[0] - mid[0], n[2] - mid[1]) <= reach]
    if not cands:
        return direct
    limit = ROUTE_DETOUR_STRETCH * len(direct)
    for _ in range(ROUTE_DETOUR_TRIES):
        via = rng.choice(cands)
        first = _route(start, via, bot, rng)
        if not first or len(first) > limit:
            continue
        second = _route(via, goal, bot, rng)
        if not second:
            continue
        whole = first + second[1:]
        if len(whole) <= limit and len(set(whole)) == len(whole):
            return whole
    return direct


# Links a walker can't take (Nov 19): a leg rising or falling STEP_JUMP_RISE or more and
# steeper than STEP_JUMP_LAST_SLOPE (up onto a box or a ledge, off one: a
# jump or a fall, not stairs or a ramp), or a ladder leg (more than
# LADDER_RISE within LADDER_XZ, steeper than 45 degrees). Both ways. Worked
# out once per navigation graph.
_WALKER_LINKS: dict = {}


def _walker_links() -> set:
    edges = _NAV.get("edges") or []
    nodes = _NAV.get("nodes") or []
    key = (id(edges), id(nodes), len(edges))
    if _WALKER_LINKS.get("key") == key:
        return _WALKER_LINKS["links"]
    out = set()
    for u, vs in enumerate(edges):
        if u >= len(nodes):
            break
        x, y, z = nodes[u][:3]
        for v in vs:
            if v >= len(nodes):
                continue
            tx, ty, tz = nodes[v][:3]
            dy, d = abs(ty - y), math.hypot(tx - x, tz - z)
            if ((dy >= STEP_JUMP_RISE and dy > STEP_JUMP_LAST_SLOPE * d)
                    or (dy > LADDER_RISE and d <= LADDER_XZ and dy > d)):
                out.add((u, v))
                out.add((v, u))
    _WALKER_LINKS.update(key=key, links=out)
    return out


def drop_paths_through(links, into=None) -> int:
    """Bots whose path takes one of `links` ((u, v), just closed: the barrel
    a climb needed blew up) choose a way again. Call with _STATE["lock"]
    held. Returns how many. into: the points the links lead into, when the
    caller has them already."""
    n = 0
    if not links:
        return 0
    # the bot's nearest node (a scan of every node) only when its first
    # step could be one of them: the cranes' and the ship's ticks call this
    # often, and it was a top holder of the lock (Nov 13)
    if into is None:
        into = {b for _a, b in links}
    for bot in _STATE.get("bots", {}).values():
        path = bot.get("path") or []
        if not path:
            continue
        hit = any((a, b) in links for a, b in zip(path, path[1:]))
        if not hit and path[0] in into:
            here = _nearest(bot.get("pos"))
            hit = here is not None and (here, path[0]) in links
        if hit:
            bot["path"] = []
            n += 1
    return n


# Bots hold still until the round is live: the client still loads the map
# and plays its start countdown after the server's round start, so the bots
# go when the player first moves, or LIVE_FALLBACK_SECONDS after the round
# start (login_flow.round_start) if the player stands still.
INTRO_SECONDS = 3.0
LIVE_FALLBACK_SECONDS = 30.0
# A player is ready once they move, or once their own start countdown is
# over (gamemode_common.lua game_start_countdown = 4 s, counted from their
# round start, plus a little): standing still with a gun in hand doesn't
# hold the bots any more (Oct 29), while a
# player still counting down does.
START_COUNTDOWN_SECONDS = 4.5
_READY_AT: dict = _STATE.setdefault("ready_at", {})     # entity -> monotonic time their countdown ends


def note_round_start(entity: int, now: float | None = None) -> None:
    now = time.monotonic() if now is None else now
    _READY_AT[entity] = now + START_COUNTDOWN_SECONDS


def _ready(entity: int, q: dict, now: float) -> bool:
    return bool(q.get("moved") or q.get("dead")) or now >= _READY_AT.get(entity, float("inf"))


def _not_in_this_match() -> set:
    """Players the bots don't wait for: still on an ended match's results, or
    gone from it (login_flow sets _STATE["ready_skip"]). Nov 8, a player
    (Observatory TDM): they queued as a match ended and got a new one of
    their own, but the two players on the old one's results never counted down
    in it, so the bots stood still (until LIVE_FALLBACK_SECONDS)."""
    skip = _STATE.get("ready_skip")
    if not callable(skip):
        return set()
    try:
        return set(skip())
    except Exception:
        return set()


def check_ready(now: float | None = None) -> None:
    """Every player in the match ready: the bots go."""
    if is_live() or not _PLAYERS:
        return
    now = time.monotonic() if now is None else now
    away = _not_in_this_match()
    waiting = [(e, q) for e, q in list(_PLAYERS.items()) if e not in away and q.get("team") != SPECTATOR_TEAM]
    if waiting and all(_ready(e, q, now) for e, q in waiting):
        go_live(0.0)
        _STATE["live_why"] = "ready"


def go_live(delay: float = INTRO_SECONDS) -> None:
    t = time.monotonic() + delay
    cur = _STATE.get("live_at")
    _STATE["live_at"] = t if cur is None else min(cur, t)


def is_live() -> bool:
    t = _STATE.get("live_at")
    return t is not None and time.monotonic() >= t


OBJECTIVE_BIAS = 0.75      # share of new routes that go to the objective (Secure Point zone)
# Front Line's defenders (frn sets _STATE["objective_guard"]: team, near, far,
# inside): all but the first `inside` live bots of that team hold the ground
# `near`-`far` cm around the point instead of crowding onto it; those few
# stand on it, so the capture is contested (Nov 5).


def _guard_ring(bot: dict, obj, nodes) -> list:
    """Nav nodes in the guard ring for this bot, or [] (no guard set, not
    the guarding team, one of the bots that stand on the point, or no ring
    nodes)."""
    g = _STATE.get("objective_guard")
    if not g or bot.get("team") != g.get("team") or list(g.get("at") or []) != list(obj):
        return []                   # (a guard set for another objective is ignored)
    team = [e for e, b in sorted(_STATE.get("bots", {}).items())
            if b.get("team") == g.get("team") and b.get("hp", 0) > 0]
    me = next((e for e, b in _STATE.get("bots", {}).items() if b is bot), None)
    if me in team[:max(0, int(g.get("inside", 1)))]:
        return []
    near, far = float(g.get("near", 700.0)), float(g.get("far", 1500.0))
    return [i for i, n in enumerate(nodes)
            if near <= math.hypot(n[0] - obj[0], n[2] - obj[2]) <= far and abs(n[1] - obj[1]) <= 300]
OBJECTIVE_RADIUS = 330.0   # nav nodes this close to the zone centre count as inside it


# On the zone's own floor (Dec 12, Cloud9 Secure Point, they take
# the main doors into the middle building). Nodes within 300 cm up or down counted as in the zone, and 4 of the 5
# around Cloud9's underpass zone are on the street above it (y 406 against the zone's 175, half height 225), so most
# bots stood on top of the zone. Now a node counts only inside the zone box's own height when one is there (Broadcast
# b and Island a had the same thing); with none in it, as before. _STATE "zone_in_box": False = as before.
def _zone_half_height(obj):
    try:
        from . import scp
        for zd in (scp.map_data().get("zones") or {}).values():
            p = zd.get("pos") or ()
            if len(p) == 3 and all(abs(float(p[k]) - float(obj[k])) < 1.0 for k in range(3)):
                return float(zd["half"][1])
    except Exception:
        pass
    return None


def _zone_nodes(obj, nodes, radius) -> list:
    near = [i for i, n in enumerate(nodes)
            if math.hypot(n[0] - obj[0], n[2] - obj[2]) <= radius and abs(n[1] - obj[1]) <= 300]
    hy = _zone_half_height(obj) if _STATE.get("zone_in_box", True) else None
    if hy is not None:
        inside = [i for i in near if abs(nodes[i][1] - obj[1]) <= hy]
        if inside:
            return inside
    return near


# Spread at the zone (Nov 28, Mart Secure Point; the zone
# log had 4-5 of their team's bots in it at once). Secure Point counts 3 or more of a team in the zone at the
# fastest rate (scp.py: 1 / 2 / 4), so a 4th one adds nothing there: with ZONE_INSIDE_MAX of its team already in it
# or headed there, a bot holds the ground ZONE_RING_NEAR-ZONE_RING_FAR cm around it instead; inside, it takes a spot
# ZONE_APART from where its teammates stand or are going. match_settings "bot_zone_spread": false = as before.
ZONE_INSIDE_MAX = 3
ZONE_RING_NEAR, ZONE_RING_FAR = 450.0, 1200.0
ZONE_APART = 220.0


def _zone_spread(bot: dict, obj, near: list, nodes) -> list:
    """The zone nodes for this bot spread from its teammates, or ring nodes around the zone when enough of them
    are in it or on their way."""
    spots = []
    for m in _mates(bot):
        for q in (m.get("pos"), _route_end(m)):
            if q is not None and math.hypot(q[0] - obj[0], q[2] - obj[2]) <= OBJECTIVE_RADIUS + 60:
                spots.append(q)
                break
    if len(spots) >= ZONE_INSIDE_MAX:
        ring = [i for i, n in enumerate(nodes)
                if ZONE_RING_NEAR <= math.hypot(n[0] - obj[0], n[2] - obj[2]) <= ZONE_RING_FAR
                and abs(n[1] - obj[1]) <= 300]
        ring = [i for i in ring if all(math.hypot(nodes[i][0] - q[0], nodes[i][2] - q[2]) >= ZONE_APART
                                       for q in (_route_end(m) for m in _mates(bot)) if q is not None)] or ring
        if ring:
            return ring
    free = [i for i in near if all(math.hypot(nodes[i][0] - q[0], nodes[i][2] - q[2]) >= ZONE_APART for q in spots)]
    return free or near


# A mode's NPC keeps near where it came in (Nov 20). With _STATE["npc_home_far"] (cm; login_flow sets it from
# match_settings "takeover_npc_home_m", 0 = off) an NPC whose new route would
# end farther than that from its spawn point (bot["home"], add_npc) goes to a
# nav node within that distance of it instead, at about its height, as Front
# Line's defenders keep to their ring. Its fights are unchanged: it still
# shoots at whoever it sees and turns to chase within the area.
def _home_goal(bot: dict, nodes, goal, random):
    far = float(_STATE.get("npc_home_far") or 0.0)
    home = bot.get("home")
    if far <= 0 or not bot.get("npc") or home is None or goal is None or not nodes:
        return goal
    try:
        n = nodes[goal]
    except (IndexError, TypeError):
        return goal
    if math.hypot(n[0] - home[0], n[2] - home[2]) <= far and abs(n[1] - home[1]) <= 300:
        return goal
    near = [i for i, m in enumerate(nodes)
            if math.hypot(m[0] - home[0], m[2] - home[2]) <= far and abs(m[1] - home[1]) <= 300]
    return random.choice(near) if near else (_nearest(home) or goal)


# (Dec 11, Station Resource Takeover) a bomber only ran once it saw someone; between fights it kept near where it came in
# (_home_goal), and one whose spawn no player passes stood there all match. With nobody in sight it now heads for the
# nearest living enemy player (it runs at you, it doesn't hold ground). match_settings "takeover_bomber_hunt": false
# (bots._STATE "bomber_hunt") = as before.
def _bomber_hunt(bot: dict):
    """the nearest living enemy player's position for an idle bomber, or None"""
    if not _STATE.get("bomber_hunt", True):
        return None
    pos = bot.get("pos")
    if pos is None:
        return None
    found = [p["pos"] for p in _PLAYERS.values()
             if not p.get("dead") and p.get("pos") is not None and p.get("team") != bot.get("team")]
    if not found:
        return None
    return min(found, key=lambda q: math.hypot(q[0] - pos[0], q[2] - pos[2]))


def _leash(bot: dict, path: list) -> list:
    """(Nov 21) with
    _STATE["npc_leash"] a mode NPC's fight, knife and cover routes end at their last node within npc_home_far of
    its home (where it came in); a Bomber's are left alone (it runs at you)."""
    far = float(_STATE.get("npc_home_far") or 0.0)
    home = bot.get("home")
    if (not _STATE.get("npc_leash") or far <= 0 or not bot.get("npc") or home is None or not path
            or bot.get("bomber")):
        return path
    nodes = _NAV.get("nodes") or []
    out = []
    for i in path:
        try:
            n = nodes[i]
        except (IndexError, TypeError):
            break
        if math.hypot(n[0] - home[0], n[2] - home[2]) > far:
            break
        out.append(i)
    return out


# Objectives per bot (Nov 9, a player testing Search and Destroy with one enemy
# bot). One objective was shared by every bot:
# the bomb site while a bot carried the bomb, else none, so the defenders,
# and every bot while a player carried the bomb, hunted the players across
# the map. Now the mode can give a bot its own objective (bot["focus"]: the
# bomb carrier goes to its site on every route) and each team its own
# (_STATE["objectives"]: {team: {"pos", "bias", "radius"}}: S&D's defenders
# hold a bomb site until the bomb is planted); the shared one stays for the
# rest.
# One bot of each team always on the point (Dec 16). Only
# OBJECTIVE_BIAS (75 %) of a bot's new routes went to the zone and _zone_spread kept at most ZONE_INSIDE_MAX of a team in
# it, so nothing made sure anyone stood on it at a given moment, nor that the team which didn't hold it went back for
# it. With _STATE "zone_roles" (login_flow: match setting "bot_zone_roles" in Secure Point, its pistol and ranked
# versions and Front Line; not Demolition's three sites; off by default) each team's bot nearest the
# zone is its pointman: every route of its goes into the zone (ZONE_ROLE_RADIUS) until it dies; the next nearest then
# takes over, and a new zone picks the nearest again. The rest play as before.
ZONE_ROLE_RADIUS = 150.0
ZONE_ROLE_EVERY = 1.0          # s between looks at who is the pointman


def zone_pointmen(now: float | None = None) -> dict:
    """{team: bot entity} of the zone's pointmen, or {}."""
    if not _STATE.get("zone_roles"):
        return {}
    obj = _STATE.get("objective")
    if obj is None or _STATE.get("objectives"):
        return {}
    now = time.monotonic() if now is None else now
    key = tuple(round(float(v)) for v in obj[:3])
    cache = _STATE.get("zone_men")
    if cache and cache[1] == key and now - cache[0] < ZONE_ROLE_EVERY:
        return cache[2]
    prev = cache[2] if cache and cache[1] == key else {}
    men = {}
    all_bots = _STATE.get("bots", {})
    for team in (0, 1):
        alive = [(e, b) for e, b in all_bots.items() if b.get("team") == team and b.get("hp", 0) > 0
                 and b.get("pos") is not None and not b.get("npc")]
        if not alive:
            continue
        keep = prev.get(team)
        if keep is not None and any(e == keep for e, _b in alive):
            men[team] = keep
            continue
        e, b = min(alive, key=lambda eb: math.hypot(eb[1]["pos"][0] - obj[0], eb[1]["pos"][2] - obj[2]))
        men[team] = e
        b["path"] = []                         # its route to the zone now
    _STATE["zone_men"] = (now, key, men)
    return men


# A bot that has reached the point holds it (Dec 24, players on Bio Lab's Secure Point; their server's log: half of the bots' stays on the point were under 2.5 s). A route ended at a path point
# in the zone and the next one began there: one in four led away, a fight's route left the box too (its path points are
# few: 3 or 4), and so did chasing an enemy it had lost sight of. With _STATE "point_hold" (match setting
# "bot_point_hold", default off: true = POINT_HOLD_MAX bots a team, or their number; Secure Point, its pistol and ranked
# versions, not Front Line or Demolition, which place their bots themselves) a bot in the open zone stays in its box: it
# watches from a spot a few seconds, walks straight to another one apart from its teammates', and fights from inside.
# It leaves when it dies, when the zone closes, and for as long as it hides from an attack drone or gets out of a
# hazard's way. More of a team than that go on as before (_zone_spread: the ring around the zone).
POINT_HOLD_MAX = 3
POINT_IN_CM = 40.0             # this far inside the box's sides it has arrived
POINT_SPOT_EDGE = 70.0         # its spots keep this far from the sides
POINT_SPOT_FAR = 130.0         # and a new one is at least this far from where it stands
POINT_SPOT_TRIES = 10
POINT_WATCH_S = (2.5, 6.0)     # at a spot with nobody in sight
POINT_FIGHT_S = (0.8, 2.2)     # between two moves while it shoots
POINT_LOOK_S = (1.2, 2.8)      # between two looks another way


def point_hold_count(value) -> int:
    """Bots a team that hold the point, from match setting "bot_point_hold" (true, false or their number)."""
    if value is True:
        return POINT_HOLD_MAX
    return max(0, min(6, int(value))) if isinstance(value, (int, float)) else 0


def _point_box(pos, edge: float = 0.0):
    """(site, zone entry) when pos is in the open zone's box, edge cm inside its sides, else None."""
    from . import scp
    site = scp.S.get("site")
    if pos is None or not site or scp.S.get("phase") != "live" or _STATE.get("objective") is None:
        return None
    zd = (scp.map_data().get("zones") or {}).get(site)
    if not zd or not scp._inside(site, pos):
        return None
    if edge > 0:
        lx, lz = _box_local(zd, pos)
        if abs(lx) > zd["half"][0] - edge or abs(lz) > zd["half"][2] - edge:
            return None
    return site, zd


def _box_local(zd, pos):
    a = math.radians(-zd.get("yaw", 0.0))
    dx, dz = pos[0] - zd["pos"][0], pos[2] - zd["pos"][2]
    return dx * math.cos(a) - dz * math.sin(a), dx * math.sin(a) + dz * math.cos(a)


def _point_spot(bot: dict, zd, rng):
    """Another spot in the zone's box it can walk to straight, apart from its teammates', or None."""
    pos, g, hook = bot["pos"], _STATE.get("sight3d"), _danger_fn()
    hx, hz = max(0.0, zd["half"][0] - POINT_SPOT_EDGE), max(0.0, zd["half"][2] - POINT_SPOT_EDGE)
    a = math.radians(zd.get("yaw", 0.0))
    taken = [q for m in _mates(bot) for q in (m.get("pos"), (m.get("on_point") or {}).get("spot")) if q is not None]
    spare = None
    for _ in range(POINT_SPOT_TRIES):
        lx, lz = rng.uniform(-hx, hx), rng.uniform(-hz, hz)
        x = zd["pos"][0] + lx * math.cos(a) - lz * math.sin(a)
        z = zd["pos"][2] + lx * math.sin(a) + lz * math.cos(a)
        if math.hypot(x - pos[0], z - pos[2]) < POINT_SPOT_FAR or g is None:
            continue
        try:
            y = g.floor_below(x, pos[1] + KNIFE_RISE, z, 2 * KNIFE_RISE)
        except Exception:                        # noqa: BLE001
            y = None
        if y is None or abs(y - zd["pos"][1]) > zd["half"][1]:
            continue
        spot = [x, y, z]
        if not _knife_leg_ok(pos, spot) or not _walk_clear(pos, spot) or (hook is not None and hook(spot)):
            continue
        if all(math.hypot(x - q[0], z - q[2]) >= ZONE_APART for q in taken):
            return spot
        spare = spare or spot
    return spare


def _point_leave(bot: dict) -> bool:
    if bot.pop("on_point", None) is not None:
        bot["path"] = []
    return False


def _point_hold(bot: dict, now: float, dt: float, rng) -> bool:
    """One tick of a bot that holds the open zone (see above); False: it doesn't, and goes on as before."""
    most = _STATE.get("point_hold")
    if (not most or bot.get("npc") or bot.get("climb") or bot.get("focus") is not None or bot.get("melee_only")
            or bot.get("cover_until", 0.0) > now or bot.get("knife_leg") is not None and not bot.get("path")):
        return _point_leave(bot) if bot.get("on_point") else False
    held = bot.get("on_point")
    at = _point_box(bot.get("pos"), 0.0 if held else POINT_IN_CM)
    if at is None:
        return _point_leave(bot) if held else False
    site, zd = at
    if held is None or held["site"] != site:
        if sum(1 for m in _mates(bot) if (m.get("on_point") or {}).get("site") == site) >= int(most):
            return _point_leave(bot) if held else False
        held = bot["on_point"] = {"site": site, "spot": None, "next": now + rng.uniform(*POINT_FIGHT_S), "look": now}
        bot.pop("lookout", None)
        bot.pop("last_seen", None)
    bot["path"] = []
    spot = held["spot"]
    fights = bot.get("target") is not None
    if spot is None and now >= held["next"]:
        spot = held["spot"] = _point_spot(bot, zd, rng)
        if spot is None:
            held["next"] = now + rng.uniform(*POINT_FIGHT_S)
    if spot is not None:
        _knife_leg_step(bot, spot, dt, stop=5.0, speed=_fight_gait(bot, spot, now))
        if bot["moving"] and math.hypot(spot[0] - bot["pos"][0], spot[2] - bot["pos"][2]) > 10.0:
            return True
        held["spot"], held["look"] = None, now
        held["next"] = now + rng.uniform(*(POINT_FIGHT_S if fights else POINT_WATCH_S))
    bot["moving"] = False
    if not fights and now >= held["look"]:
        held["look"] = now + rng.uniform(*POINT_LOOK_S)
        out = _yaw_to(zd["pos"], bot["pos"])
        g = _STATE.get("sight3d")
        for turn in (rng.uniform(-60, 60), rng.uniform(-120, 120), rng.uniform(-180, 180)):
            yaw = (out + int(turn / 360.0 * 65536)) & 0xFFFF
            if g is None or _clear_ahead(g, bot["pos"], yaw, LOOK_WALL_CM):
                bot["yaw"] = yaw
                break
    return True


def _objective_for(bot: dict):
    """(position, share of new routes that go there, radius) of the
    objective this bot works toward, or (None, 0, 0)."""
    focus = bot.get("focus")
    if focus is not None:
        return focus, 1.0, float(bot.get("focus_radius") or OBJECTIVE_RADIUS)
    if _STATE.get("zone_roles"):
        men = zone_pointmen()
        mine = men.get(bot.get("team", 0))
        if mine is not None and _STATE.get("bots", {}).get(mine) is bot:
            return _STATE["objective"], 1.0, ZONE_ROLE_RADIUS
    own = (_STATE.get("objectives") or {}).get(bot.get("team", 0))
    if own and own.get("pos") is not None:
        return own["pos"], float(own.get("bias", OBJECTIVE_BIAS)), float(own.get("radius", OBJECTIVE_RADIUS))
    obj = _STATE.get("objective")
    if obj is None:
        return None, 0.0, 0.0
    return obj, OBJECTIVE_BIAS, OBJECTIVE_RADIUS


# Stamina (Oct 23).
# Official TDM players sprint in bursts: 0.7 s typical, 90% under 4 s, 99%
# under 7.3 s, then run a second or two before the next one (gaps: 1.2 s
# typical). Bots sprinted for as long as the route was long.
SPRINT_BOUT_SECONDS = (1.0, 4.5)
SPRINT_LONG_BOUT = (4.5, 7.0)     # now and then a longer one
SPRINT_LONG_CHANCE = 0.1
SPRINT_REST_SECONDS = (1.0, 3.5)


def _stamina(bot: dict, now: float, want: bool, random, bouts=None, rest=SPRINT_REST_SECONDS) -> bool:
    """Whether the bot sprints this step: in bouts, with a rest after each."""
    until = bot.get("sprint_until")
    if until is not None:
        if want and now < until:
            return True
        bot["sprint_until"] = None
        bot["sprint_ready"] = now + random.uniform(*rest)
        return False
    if not want or now < bot.get("sprint_ready", 0.0):
        return False
    bout = bouts or (SPRINT_LONG_BOUT if random.random() < SPRINT_LONG_CHANCE else SPRINT_BOUT_SECONDS)
    bot["sprint_until"] = now + random.uniform(*bout)
    return True


# A bot with nothing but a knife (Melee, a cyborg, a melee-only room) moved like one with a rifle: 460 and 716 cm/s, and
# never a sprint while it had an enemy in sight or for CALM_SECONDS after (Dec 27, two players, Cyborg and Melee on Mart:
# "Bots don't run"). The game's own numbers (character_info): 520 running and 780 sprinting, times the weapon's
# movespeedrate, which is 0.92 for the rifles (478 / 718) and 1 for the knives; the first cyborg 442 and 663. A soldier's
# sprint costs 15 of 100 stamina a second and comes back at 30 a second, a cyborg's costs nothing. The players of those two
# matches sprinted at 780 to 819 cm/s, also at their enemies. With match setting "bot_knife_pace" (off unless set) such a
# bot has these speeds and sprints at its enemy until it is KNIFE_SPRINT_NEAR away, a cyborg without a rest.
KNIFE_PACE = (520.0, 780.0)                                # cm/s: running, sprinting
CYBORG_PACE = {197: KNIFE_PACE, 199: (442.0, 663.0)}       # by the cyborg's own weapon (cyborg.MELEE)
KNIFE_SPRINT_NEAR = 300.0                                  # cm from the enemy: the last bit without sprinting
KNIFE_SPRINT_PATH = 600.0                                  # cm: a way at least this long is sprinted with no enemy in sight
KNIFE_SPRINT_BOUT = (4.0, 6.7)                             # s of a soldier's sprint: 100 / 15 at most
KNIFE_SPRINT_REST = (1.0, 3.3)                             # s until the next one: 100 / 30 from empty to full


def _knife_pace(bot: dict):
    """(running, sprinting, tireless) of a bot that has only its knife, or None: moves as always."""
    if not _STATE.get("knife_pace") or bot.get("npc"):
        return None
    if bot.get("melee_only"):
        own = CYBORG_PACE.get(bot.get("gun"))
        return (*(own or KNIFE_PACE), own is not None)
    return (*KNIFE_PACE, False) if _melee_only() or room_melee_only(bot) else None


def _knife_sprints(bot: dict, now: float, tireless: bool, random) -> bool:
    seen = bot.get("last_seen")
    if bot.get("target") is not None and seen is not None:
        want = math.dist(bot["pos"], seen[0]) > KNIFE_SPRINT_NEAR
    else:
        want = _path_length(bot) > KNIFE_SPRINT_PATH
    if tireless:
        return want
    return _stamina(bot, now, want, random, KNIFE_SPRINT_BOUT, KNIFE_SPRINT_REST)


# Moving while fighting (Nov 5). Bots always ran at 460 cm/s with the forward run code,
# facing their target whichever way they went. Official players' states (60
# TDM recordings, the move code's second byte by the way they went against
# the way they faced): 0x06 ahead, 0x07 / 0x08 30-60 degrees to one side /
# the other, 0x09 / 0x0a sideways, 0x0b back, 0x0c back to one side; and
# their speeds: aiming (record+6 10) ahead 355-358 cm/s, sideways 283-286;
# from the hip ahead 472, sideways 373 (103,166 aimed shots fired on the move:
# median 250 cm/s, 90% under 350). "strafe_gaits": false goes back.
BOT_AIM_SPEED = 358.0
BOT_AIM_SIDE_SPEED = 286.0
BOT_SIDE_SPEED = 375.0
# (Nov 28) a fighting bot going sideways or back from the hip took the
# official hip-fire 373-375 cm/s, which on a character facing its target reads as sliding: such steps now go at the
# aimed sideways speed (match_settings "bot_side_speed", cm/s; 375 = as before).
BOT_FIGHT_SIDE_SPEED = 286.0
FORWARD_CODES = (0x06, 0x07, 0x08)


def move_code(move_yaw: int, face_yaw: int) -> int:
    """The state's move code for going `move_yaw` while facing `face_yaw`."""
    rel = (((int(move_yaw) - int(face_yaw)) & 0xFFFF) * 360.0 / 65536.0 + 180.0) % 360.0 - 180.0
    if -22.5 <= rel <= 22.5:
        return 0x06
    if -67.5 <= rel < -22.5:
        return 0x07
    if 22.5 < rel <= 67.5:
        return 0x08
    if -112.5 <= rel < -67.5:
        return 0x09
    if 67.5 < rel <= 112.5:
        return 0x0A
    if -157.5 <= rel < -112.5:
        return 0x0C
    return 0x0B


def _fight_gait(bot: dict, node, now: float, run: float = BOT_RUN_SPEED) -> float:
    """Speed of a bot's next step (not sprinting), and its move code in
    bot["move_code"]: facing its target while it fights, the way it goes
    against the way it aims decides both."""
    face = bot.get("aim_yaw")
    if bot.get("target") is None or face is None:
        bot["move_code"], bot["move_speed"] = RUN_FLAGS >> 8, run
        return run
    code = move_code(_yaw_to(bot["pos"], node), face)
    aiming = aim_state(bot, now) != STATE_BYTE
    ahead = code in FORWARD_CODES
    side = float(_STATE.get("side_speed", BOT_FIGHT_SIDE_SPEED))
    speed = (BOT_AIM_SPEED if ahead else min(BOT_AIM_SIDE_SPEED, side)) if aiming else (run if ahead else side)
    bot["move_code"], bot["move_speed"] = code, speed
    return speed


# Elevators (Nov 11, Island). map_triggers.ELEVATORS gives a car's two stops and the
# path points its riders come from; add_elevators (after the nav graph's
# pruning) puts a path point at each stop, links each to its way out and
# the two to each other: that link is the ride. A bot whose next point is a
# car stop waits outside until the car is there and still (and calls it
# with the floor's button if it is at the other stop), walks in, presses the
# car's button and goes up or down with it (its height follows the car's,
# as official riders' did: a straight line over the ride), and walks out
# when the doors open. A bot in the car when someone else sends it rides
# along. "bot_elevators": false = off (the stops and links stay, unused
# links). _STATE["elevator_state_hook"](cfg) -> map_triggers.elevator_state,
# _STATE["elevator_press_hook"](player id, trigger name) presses for the bot.
ELEVATOR_AT_XZ = 120.0        # cm: a bot this close to a stop (and on its level) is in the car
ELEVATOR_LEVEL_Y = 80.0
ELEVATOR_WAIT_SECONDS = 14.0  # waiting outside longer than this: another way
ELEVATOR_CALL_XZ = 700.0      # the floor's button: pressed from this close to the door


def add_elevators(cfgs) -> int:
    """Path points and links for the map's elevators (map_triggers.ELEVATORS
    entries). Returns how many were added."""
    _STATE["elevators"] = []
    nodes, edges = _NAV.get("nodes"), _NAV.get("edges")
    if not cfgs or not nodes or not edges or len(nodes) != len(edges):
        return 0

    def near(p, reach=200.0, dy=80.0):
        best, bd = None, None
        for i, n in enumerate(nodes):
            d = math.hypot(n[0] - p[0], n[2] - p[2])
            if d <= reach and abs(n[1] - p[1]) <= dy and (bd is None or d < bd):
                best, bd = i, d
        return best

    def stop(p):
        i = near(p, ELEVATOR_AT_XZ, ELEVATOR_LEVEL_Y)
        if i is None:
            nodes.append([float(p[0]), float(p[1]), float(p[2])])
            edges.append([])
            i = len(nodes) - 1
        return i

    added = 0
    for cfg in cfgs:
        bx, tx = near(cfg["bottom_exit"]), near(cfg["top_exit"])
        if bx is None or tx is None:
            continue
        b, t = stop(cfg["bottom"]), stop(cfg["top"])
        if b in (bx, tx) or t in (bx, tx) or b == t:
            continue
        for u, v in ((b, bx), (t, tx), (b, t)):
            if v not in edges[u]:
                edges[u] = sorted(set(edges[u]) | {v})
            if u not in edges[v]:
                edges[v] = sorted(set(edges[v]) | {u})
        _STATE["elevators"].append(dict(cfg, b=b, t=t, bx_node=bx, tx_node=tx))
        added += 1
    return added


ELEVATOR_CLOSED_SECONDS = 20.0


def _elevator_closed(cfg, now: float) -> None:
    """A bot gave up on this elevator: the routes leave it out a while."""
    _STATE.setdefault("elevator_closed", {})[cfg.get("name", "")] = now + ELEVATOR_CLOSED_SECONDS


def elevator_blocked_links(now: float | None = None) -> set:
    """The links of an elevator a bot just gave up on (_elevator_closed)."""
    closed = _STATE.get("elevator_closed") or {}
    if not closed:
        return set()
    now = time.monotonic() if now is None else now
    out = set()
    for cfg in _STATE.get("elevators") or ():
        if closed.get(cfg.get("name", ""), 0.0) > now:
            for u, v in ((cfg["b"], cfg["t"]), (cfg["b"], cfg["bx_node"]), (cfg["t"], cfg["tx_node"])):
                out.add((u, v)); out.add((v, u))
    return out


# (Dec 13, Station Resource Takeover: a Guard Sentinel stood in the lift car and rode up with them,
# then shot them inside it with the doors shut.) A mode's own NPC (Takeover's sentinels, heavies, the Metal Reaper)
# keeps out of elevator cars: its routes leave the car stops out, and one that is in a car anyway (it walked in before
# this, or spawned there) steps out to the floor instead of riding along when someone sends the car.
# match_settings "takeover_npc_elevators": true (bots._STATE "npc_elevators") = they ride as other bots do.
def _npc_off_elevators(bot: dict) -> bool:
    return bool(bot.get("npc")) and not _STATE.get("npc_elevators", False)


def _elevator_links() -> set:
    """Every elevator's links (the ride and the way into each stop), both ways."""
    out = set()
    for cfg in _STATE.get("elevators") or ():
        for u, v in ((cfg["b"], cfg["t"]), (cfg["b"], cfg["bx_node"]), (cfg["t"], cfg["tx_node"])):
            out.add((u, v)); out.add((v, u))
    return out


def _npc_out_of_car(bot: dict, nodes) -> bool:
    """An NPC in an elevator car: out to that floor's way out (True), else False."""
    pos = bot.get("pos")
    if pos is None:
        return False
    for cfg in _STATE.get("elevators") or ():
        for stop, out in ((cfg["b"], cfg.get("bx_node")), (cfg["t"], cfg.get("tx_node"))):
            if stop < len(nodes) and _in_car(pos, nodes[stop]) and out is not None and out < len(nodes):
                bot["pos"] = list(nodes[out])
                bot["seg_y"] = nodes[out][1]
                bot["path"] = []
                bot.pop("elev", None)
                bot.pop("elev_wait", None)
                return True
    return False


def _elevator_for(i: int):
    for cfg in _STATE.get("elevators") or ():
        if i in (cfg["b"], cfg["t"]):
            return cfg
    return None


def _in_car(pos, node) -> bool:
    return (math.hypot(pos[0] - node[0], pos[2] - node[2]) <= ELEVATOR_AT_XZ
            and abs(pos[1] - node[1]) <= ELEVATOR_LEVEL_Y)


def _ride_arrived(cfg, way: str) -> bool:
    """Is the car at the stop this ride goes to (or unknown: True)?"""
    hook = _STATE.get("elevator_state_hook")
    if hook is None:
        return True
    try:
        st = hook(cfg)
    except Exception:
        return True
    if st is None:
        return True
    return bool(st.get("moving")) or st.get("level") == ("top" if way == "up" else "bottom")


def _ride_y(cfg, way: str, t0: float, now: float, nodes) -> float:
    y0, y1 = (nodes[cfg["b"]][1], nodes[cfg["t"]][1]) if way == "up" else (nodes[cfg["t"]][1], nodes[cfg["b"]][1])
    r0, r1 = cfg[way + "_ride"]
    k = min(1.0, max(0.0, (now - t0 - r0) / max(0.1, r1 - r0)))
    return y0 + (y1 - y0) * k


def _ride_car(cfg, ride: dict, pos, now: float) -> list:
    """A cable car's or gondola's rider (cfg "car", hazards.car_elevators): it keeps its place in the car, which
    goes in a straight line at even speed from one end ("path") to the other over the ride's times."""
    r0, r1 = cfg[ride["way"] + "_ride"]
    k = min(1.0, max(0.0, (now - ride["t0"] - r0) / max(0.1, r1 - r0)))
    if "from" not in ride:
        ride["from"], ride["k0"] = list(pos), k
    a, b = cfg["path"]
    frm, to = (a, b) if ride["way"] == "up" else (b, a)
    d = k - ride["k0"]
    return [ride["from"][i] + (to[i] - frm[i]) * d for i in range(3)]


# (Dec 18: Island, 4 bot_air in 28 bots-only runs, bots 7 m up at the lift's top stop
# (1179-1270, 1000, -515) with the car at the bottom.) The car going without a bot in it puts it out to the floor in
# _elevator_step, but only for a bot on the move: one that stopped there to shoot (a target, no push) skips _advance,
# and _settle leaves it up because official players stood on that spot (in the car). "bot_elevator_out_when_stopped"
# default off: a stopped bot gets the same move out, without riding along.
def _out_of_empty_car(bot: dict, nodes) -> bool:
    """A stopped bot at an elevator stop with no car (see above): out to that floor's way out (True), else False."""
    pos = bot.get("pos")
    hook = _STATE.get("elevator_state_hook")
    if pos is None or hook is None or bot.get("elev") is not None or not nodes:
        return False
    for cfg in _STATE.get("elevators") or ():
        if cfg.get("car"):
            continue                     # a cable car or gondola: its own ride (_ride_car)
        for stop, lvl, out in ((cfg["b"], "bottom", cfg.get("bx_node")), (cfg["t"], "top", cfg.get("tx_node"))):
            if stop >= len(nodes) or not _in_car(pos, nodes[stop]) or out is None or out >= len(nodes):
                continue
            try:
                st = hook(cfg)
            except Exception:
                st = None
            if st is None or st["level"] == lvl:
                continue
            way = "up" if lvl == "bottom" else "down"
            if lvl == "top" or (st["moving"] and st["dir"] != way):
                bot["pos"] = list(nodes[out])
                bot["seg_y"] = nodes[out][1]
                bot["path"] = []
                bot.pop("elev_wait", None)
                bot.pop("fall_t", None)
                return True
    return False


def _elevator_step(bot: dict, nodes, now: float) -> bool:
    """The bot's elevator business this tick (see add_elevators). True when
    it took the tick: riding, waiting for the car, or pressing."""
    if _npc_off_elevators(bot):
        return _npc_out_of_car(bot, nodes)
    ride = bot.get("elev")
    if ride is not None:
        cfg = _elevator_for(ride["to"])
        if cfg is None or ride["to"] >= len(nodes):
            bot.pop("elev", None)
            return False
        node = nodes[ride["to"]]
        if cfg.get("car"):
            bot["pos"] = _ride_car(cfg, ride, bot["pos"], now)     # a cable car or gondola: across too
            x, _y, z = bot["pos"]
        else:
            x, _y, z = bot["pos"]
            bot["pos"] = [x, _ride_y(cfg, ride["way"], ride["t0"], now, nodes), z]
        bot["seg_y"] = bot["pos"][1]
        bot["moving"] = False
        if now >= ride["t0"] + float(cfg[ride["way"] + "_open"]):
            # (Nov 22, Island S&D: two bots stood in the car, pressing its button every ~5 s; a ride
            # ran on the clock alone, so a car that never went still "carried" them.) With "bot_elevator_check_ride": the car has to be at the far stop when its doors open, else the bot stays where it
            # is, leaves this elevator out a while and plans another way
            if _STATE.get("elevator_check_ride") and not _ride_arrived(cfg, ride["way"]):
                back = cfg["b"] if ride["way"] == "up" else cfg["t"]
                if cfg.get("car") and back < len(nodes):
                    bot["pos"] = list(nodes[back])       # a car's rider: back at its own station, not in the air
                else:
                    bot["pos"] = [x, nodes[back][1], z] if back < len(nodes) else [x, _y, z]
                bot["seg_y"] = bot["pos"][1]
                bot.pop("elev", None)
                bot["path"] = []
                _elevator_closed(cfg, now)
                hook = _STATE.get("elevator_log_hook")
                if hook is not None:
                    try:
                        hook(what="no_ride", name=cfg.get("name", ""), way=ride["way"])
                    except Exception:
                        pass
                return True
            # the doors are open: it walks out from the stop
            bot["pos"] = [x, node[1], z]
            bot["seg_y"] = node[1]
            bot.pop("elev", None)
            if bot["path"] and bot["path"][0] == ride["to"]:
                bot["path"].pop(0)
            else:
                bot["path"] = []         # it came along: a way on from up / down here
        return True
    hook = _STATE.get("elevator_state_hook")
    pos = bot["pos"]
    for cfg in _STATE.get("elevators") or ():
        for stop, lvl, other in ((cfg["b"], "bottom", cfg["t"]), (cfg["t"], "top", cfg["b"])):
            if stop >= len(nodes) or not _in_car(pos, nodes[stop]):
                continue
            if bot["path"] and bot["path"][0] == other:
                continue                 # its own ride (below)
            try:
                st = hook(cfg) if hook is not None else None
            except Exception:
                st = None
            if st is None or st["level"] == lvl:
                continue
            way = "up" if lvl == "bottom" else "down"
            if st["moving"] and st["dir"] == way and st["t0"] is not None and now - st["t0"] < cfg[way + "_ride"][0]:
                # in the car as someone sends it: it goes along
                bot["elev"] = {"to": other, "way": way, "t0": st["t0"]}
                return _elevator_step(bot, nodes, now)
            if lvl == "top" or (st["moving"] and st["dir"] != way):
                # the car went without it (or comes down on it): out to the floor
                out = cfg.get("tx_node") if lvl == "top" else cfg.get("bx_node")
                if out is not None and out < len(nodes):
                    bot["pos"] = list(nodes[out])
                    bot["seg_y"] = nodes[out][1]
                    bot["path"] = []
                    return True
    if not bot["path"]:
        return False
    nxt = bot["path"][0]
    cfg = _elevator_for(nxt)
    if cfg is None:
        bot.pop("elev_wait", None)
        return False
    hook = _STATE.get("elevator_state_hook")
    press = _STATE.get("elevator_press_hook")
    if hook is None or press is None:
        return False
    try:
        st = hook(cfg)
    except Exception:
        return False
    level = "bottom" if nxt == cfg["b"] else "top"
    other = cfg["t"] if nxt == cfg["b"] else cfg["b"]
    pos = bot["pos"]
    if _in_car(pos, nodes[other]):
        # in the car at the other stop: this leg is the ride
        way = "up" if level == "top" else "down"
        if st["moving"]:
            if st["dir"] == way and st["t0"] is not None:
                bot["elev"] = {"to": nxt, "way": way, "t0": st["t0"]}    # someone sent it: along
                return _elevator_step(bot, nodes, now)
            bot["moving"] = False
            return True
        if st["level"] != ("bottom" if other == cfg["b"] else "top"):
            _elevator_closed(cfg, now)
            bot["path"] = []             # no car here: another way (the next tick plans one)
            return True
        try:
            went = press(bot.get("id"), cfg[way][0])
        except Exception:
            bot["path"] = []
            return True
        if went is False:
            # the car ignored the button (its doors still play): the bot
            # waits in it and presses again, it doesn't ride up the empty
            # shaft (Nov 12)
            bot["moving"] = False
            since = bot.setdefault("elev_wait", now)
            if now - since > float(cfg.get("wait", ELEVATOR_WAIT_SECONDS)):
                bot.pop("elev_wait", None)
                _elevator_closed(cfg, now)
                bot["path"] = []
            return True
        bot["elev"] = {"to": nxt, "way": way, "t0": now}
        bot["moving"] = False
        bot.pop("elev_wait", None)
        return True
    # on its way to a stop: the car has to be there, its doors open
    if not st["moving"] and st["level"] == level:
        bot.pop("elev_wait", None)
        return False                     # in it walks
    since = bot.setdefault("elev_wait", now)
    if now - since > float(cfg.get("wait", ELEVATOR_WAIT_SECONDS)):    # (a car called from the far end: its run)
        bot.pop("elev_wait", None)
        _elevator_closed(cfg, now)
        bot["path"] = []                 # another way, or somewhere else
        return True
    node = nodes[nxt]
    if math.hypot(pos[0] - node[0], pos[2] - node[2]) > ELEVATOR_CALL_XZ:
        return False                     # still on the way there
    if not st["moving"] and st["level"] != level:
        try:
            press(bot.get("id"), cfg["down" if level == "bottom" else "up"][1])   # the floor's button
        except Exception:
            pass
    bot["moving"] = False
    return True


# Battle Royale's barrier (Dec 24, a tester): they knew nothing of it.
# _STATE["goal_keep_in"] = (x, z, radius), login_flow._brm_keep_in: a goal outside it is swapped for a point inside, the
# nearest one for a bot that is outside itself.
def _kept_in(bot: dict, goal, nodes, rng):
    """The goal to take instead, or None when this one will do."""
    keep = _STATE.get("goal_keep_in")
    if not keep or bot.get("npc") or goal is None:
        return None
    x, z, r = keep
    out = math.hypot(bot["pos"][0] - x, bot["pos"][2] - z) > r
    if not out and math.hypot(nodes[goal][0] - x, nodes[goal][2] - z) <= r:
        return None
    memo = _STATE.get("keep_memo")
    if memo is None or memo[0] != (keep, id(nodes), len(nodes)):
        pts = [i for i, n in enumerate(nodes) if math.hypot(n[0] - x, n[2] - z) <= r]
        memo = _STATE["keep_memo"] = ((keep, id(nodes), len(nodes)), pts)
    if not memo[1]:
        return _nearest([x, bot["pos"][1], z])
    if out:
        return min(memo[1], key=lambda i: math.dist(nodes[i][:3], bot["pos"][:3]))
    return rng.choice(memo[1])


def _advance(bot: dict, now: float) -> None:
    dt = min(now - bot.get("last", now), 0.5)
    bot["last"] = now
    nodes = _NAV.get("nodes")
    if bot.get("falling") is not None and _falling(bot, now):
        return
    _holding_spot(bot, now)
    if (not BOTS_MOVE or not nodes or bot.get("pos") is None or not is_live()
            or bot.get("hold_until", 0.0) > now
            # the match is over: everyone stands for the end screen and the
            # winners' showcase (Oct 26)
            or _STATE.get("finished")
            # nor between rounds (Search and Destroy, Secure Point): from the
            # round's result to the next round going live, players are held
            # too (Oct 29: bots walked on under the round result and
            # set off before the players could)
            or _STATE.get("paused")):
        bot["moving"] = False
        if bot.get("hold_until", 0.0) > now and bot.get("pos") is not None and nodes:
            _look_open(bot, now)
        return
    import random
    if _STATE.get("bot_elevators", True) and _STATE.get("elevators") and _elevator_step(bot, nodes, now):
        return
    if (bot.get("climb") and bot.get("climb_to") is not None and _STATE.get("ladders", True)
            and _STATE.get("ladder_finish", True) and (not bot["path"] or bot["path"][0] != bot["climb_to"])):
        # A new route given half way up a ladder (a fight, cover, a broken
        # window) sent the bot off sideways from mid-ladder, in the air
        # (Nov 11, two players, Dam). It finishes the climb first ("ladder_finish": false = off).
        bot["path"] = [bot["climb_to"]] + [i for i in bot["path"] if i != bot["climb_to"]]
    if _STATE.get("point_hold") and _point_hold(bot, now, dt, random):
        return                         # on the open zone: it stays in it
    leg = bot.get("knife_leg")
    if leg is not None and not bot["path"]:
        if _STATE.get("knife_last_leg") and now - leg[1] <= KNIFE_LEG_FRESH_S and bot.get("melee_on") is not None:
            _knife_leg_step(bot, leg[0], dt)   # a knife chase's last bit, off the paths (_knife_swing)
            return
        bot.pop("knife_leg", None)
    if not bot["path"] and _STATE.get("snd_fetch_last_leg") and bomb_leg_ok(bot):
        _knife_leg_step(bot, bot["focus"], dt, stop=BOMB_LEG_STOP_CM)     # the bomb's last bit, off the paths
        return
    if not bot["path"] and bot.get("cover_until", 0.0) > now:
        bot["moving"] = False          # in cover: stay there until it comes out
        return
    if bot["path"] and bot.get("cover_until", 0.0) <= now and _try_hold_spot(bot, now, random):
        bot["moving"] = False          # a players' hold spot: it watches that angle a while
        return
    if not bot["path"]:
        here = _start_node(bot["pos"])
        if here is None:
            return
        if _lookout_arrived(bot, here, now, random):
            bot["moving"] = False      # at a lookout: it holds it a while
            return
        if _hold_goal_arrived(bot, here, now, random):
            bot["moving"] = False      # at the hold spot it came for: it watches the spot's angle
            return
        goal = _wander_goal(random, len(nodes))
        obj, bias, radius = _objective_for(bot)
        seen = bot.pop("last_seen", None)
        avenge = _revenge_goal(bot, now) if obj is None else None
        plain = True                            # a goal of its own choosing (_route_walk may take a recorded route)
        if (seen is not None and now - seen[1] < CHASE_SECONDS
                and (obj is None or not _STATE.get("bot_target_hold")
                     or math.hypot(seen[0][0] - bot["pos"][0], seen[0][2] - bot["pos"][2]) <= CHASE_WITH_OBJECTIVE_CM)):
            # lost sight of an enemy: go where it was (with an objective, only a near one: else on to the objective)
            goal = _nearest(seen[0]) or goal
            plain = False
        elif avenge is not None:
            goal = _nearest(avenge) or goal     # back after dying: after its killer (bot_threat_memory)
            plain = False
        elif obj is None and (_STATE.get("hunt_all") or random.random() < HUNT_BIAS):
            enemy = _enemy_position(bot, nearest=bool(_STATE.get("hunt_all")))
            if enemy is not None:
                plain = False
                goal = _nearest(enemy) or goal
                if _flank_on() and goal is not None:
                    # teammates already head there: a flank of it instead
                    g = nodes[goal]
                    if any(e is not None and math.hypot(e[0] - g[0], e[2] - g[2]) <= FLANK_SAME_GOAL
                           for e in (_route_end(m) for m in _mates(bot))):
                        goal = _flank_goal(bot, enemy, random=random) or goal
        elif obj is None:
            bot.pop("lookout", None)            # one left from a route a fight cut short
            goal = _lookout_goal(bot, random, goal)
            if bot.get("lookout") is None:
                goal = _hold_goal(bot, random, goal)
        if obj is not None and random.random() < bias:
            # Secure Point: head for the zone, then wander around inside it
            near = _zone_nodes(obj, nodes, radius)
            ring = _guard_ring(bot, obj, nodes)
            if ring:
                near = ring
            elif near and _STATE.get("zone_spread", True) and bot.get("focus") is None:
                near = _zone_spread(bot, obj, near, nodes)
            goal = random.choice(near) if near else (_nearest(obj) or goal)
            plain = False
        hunt = _bomber_hunt(bot) if bot.get("bomber") else None
        if hunt is not None:
            goal = _nearest(hunt) or goal
            plain = False
        else:
            goal = _home_goal(bot, nodes, goal, random)
        inside = _kept_in(bot, goal, nodes, random)
        if inside is not None:
            goal, plain = inside, False
        walk = _route_walk(bot, here, random) if plain else None
        if walk:
            bot.pop("lookout", None)
            bot["path"] = _from_here(bot["pos"], walk)
        else:
            bot["path"] = _from_here(bot["pos"], _varied_route(here, goal, bot, random))
        if not bot["path"] and _STATE.get("near_goal") and now >= bot.get("near_next", 0.0):
            bot["near_next"] = now + NEAR_GOAL_EVERY
            bot["path"] = _from_here(bot["pos"], _near_route(here, goal, bot))
        if not bot["path"]:
            bot["moving"] = False
            _unstrand(bot, here, nodes)
            return
        # (Dec 27, the logs: Island's lift, 7 m up in one step) a way that begins with the ride: the lift's business first, as
        # on every other tick, or this one walks that leg, straight up the shaft
        if (_STATE.get("no_up_jumps") and _STATE.get("bot_elevators", True) and _STATE.get("elevators")
                and _elevator_step(bot, nodes, now)):
            return
        if not bot["path"]:
            return
    calm = now - bot.get("seen_t", -1e9) > CALM_SECONDS
    pace = _knife_pace(bot)
    if pace is not None:
        run, fast = pace[:2]
        sprint = _knife_sprints(bot, now, pace[2], random)
    else:
        run, fast = BOT_RUN_SPEED, BOT_SPRINT_SPEED
        sprint = _stamina(bot, now, calm and _path_length(bot) > SPRINT_MIN_PATH, random)
    if bot.get("no_sprint"):
        # a Takeover Metal Reaper (Nov 19): login_flow sets it with "takeover_reaper_walk"
        sprint = False
    bot["gait"] = "sprint" if sprint else "run"
    speed = fast if sprint else run
    bot["move_code"], bot["move_speed"] = (SPRINT_FLAGS >> 8, speed) if sprint else (RUN_FLAGS >> 8, speed)
    if not sprint and bot["path"] and _STATE.get("strafe_gaits", True):
        speed = _fight_gait(bot, nodes[bot["path"][0]], now, run)
    slow = bot.get("slow")
    if slow is not None:
        if now < slow[1]:
            speed *= slow[0]          # hit in a leg or arm by a soft point bolt (login_flow._bolt_damage)
        else:
            bot.pop("slow", None)
    step = speed * dt
    prev = list(bot["pos"])
    if _danger_ahead(bot, prev, nodes):
        bot["moving"] = False          # a train coming: wait at the edge
        return
    x, y, z = bot["pos"]
    seg_y = bot.get("seg_y", y)       # the height the bot started this leg at
    if _STATE.get("ladders", True) and bot["path"]:
        tx, ty, tz = nodes[bot["path"][0]]
        rise, across = ty - y, math.hypot(tx - x, tz - z)
        climbing = bot.get("climb") and bot.get("climb_to") == bot["path"][0]
        col = bot.get("climb_col") if climbing else None
        if not climbing and across <= LADDER_XZ and rise > LADDER_RISE:
            col = _ladder_col(x, z, tx, tz, y, ty)
        # The last few cm of a climb finish it too (Nov 16, two players, Dam: a bot bobbing at the top of a ladder for good; 50-70 s
        # on one ladder in the bot samples). A climb used to end with up to
        # 5 cm to go and no step off: the walk to the top point (up to 1 m
        # across) still had the foot as its start height, the floor check put
        # the bot back at the foot, and it climbed again. "ladder_top_finish":
        # false = as before.
        top_left = 0.0 if _STATE.get("ladder_top_finish", True) else 5.0
        if (rise > top_left and climbing) or (not climbing and col is not None and across <= LADDER_XZ):
            up = LADDER_SPEED * dt
            k = 1.0 if up >= rise else up / rise
            snap = col is not None and _STATE.get("ladder_snap", True)
            # to the foot of the ladder first, then up it (Nov 11: bots climbed in the air beside the ladder while they
            # slid across to it, up to 1 m off; players walk on, then climb)
            approach = (snap and _STATE.get("ladder_walk_on", True) and y - seg_y < 5.0
                        and math.hypot(col[0] - x, col[1] - z) > LADDER_ON_XZ)
            if approach:
                k = 0.0
            elif col is not None and y - seg_y < 5.0 and _ladder_busy(bot, col, y, now):
                bot["moving"] = False          # at the foot: the one ahead climbs first
                return
            if (not climbing and _STATE.get("bot_trigger_stops", True)
                    and (bot.get("trigger") or now - bot.get("let_go_at", -1e9) < LADDER_LET_GO)):
                bot["ladder_hold"] = now       # still firing, or only just not: it lets go first (combat_tick)
                bot["moving"] = False
                return
            bot.pop("ladder_wait", None)
            nxt = None
            if k >= 1.0 and col is not None and _STATE.get("ladder_chain", True):
                nxt = _ladder_next(col, (tx, ty, tz), bot["path"][1:], nodes)
            if snap and (k < 1.0 or nxt is not None or _STATE.get("ladder_step_off", True)):
                # onto the ladder's column, then straight up it
                hx, hz = col[0] - x, col[1] - z
                hd, s = math.hypot(hx, hz), LADDER_SNAP_SPEED * dt
                if hd <= s:
                    x, z = float(col[0]), float(col[1])
                else:
                    x, z = x + hx / hd * s, z + hz / hd * s
                y = y + rise * k
            else:
                x, y, z = x + (tx - x) * k, y + rise * k, z + (tz - z) * k
            if approach:
                bot["climb"] = True
                bot["climb_col"] = col
                bot["climb_to"] = bot["path"][0]
            elif nxt is not None:
                # the ladder goes on: its next leg climbs the same column, so
                # the bot stays on the rungs (Nov 11, Dam: the
                # path points up a ladder are where players stood in 2 m
                # cells, up to 1 m off it; a bot stepped across to each one
                # in the air and back onto the ladder)
                bot["path"].pop(0)
                y = ty
                seg_y = ty
                bot["climb"] = True
                bot["climb_col"] = col
                bot["climb_to"] = nxt
            elif k >= 1.0:
                if snap and _STATE.get("ladder_step_off", True):
                    # at the top, on the ladder: it walks off to its path point
                    # from there (it was put there at once, up to 1 m across)
                    y = ty
                else:
                    x, y, z = tx, ty, tz              # off at the top, on its path point
                    bot["path"].pop(0)
                seg_y = ty
                if bot.get("climb"):
                    bot["ladder_off"] = True     # its gun comes back (combat_tick)
                bot["climb"] = False
                bot.pop("climb_col", None)
                bot.pop("climb_to", None)
            else:
                bot["climb"] = True
                bot["climb_col"] = col
                bot["climb_to"] = bot["path"][0]
            bot["seg_y"] = seg_y
            bot["pos"] = [x, y, z]
            bot["moving"] = True
            bot["lift"] = 0.0
            bot["vault_code"] = LADDER_CODE if bot["climb"] and not approach else None
            return
    if bot.get("climb"):
        bot["ladder_off"] = True
        if (_STATE.get("ladder_top_finish", True) and bot["path"] and bot.get("climb_to") == bot["path"][0]
                and abs(nodes[bot["path"][0]][1] - y) <= LADDER_TOP_SNAP):
            # off the top of the ladder (at or just past its point's height):
            # the walk off starts up there, not at the foot
            y = seg_y = float(nodes[bot["path"][0]][1])
    bot["climb"] = False
    bot.pop("climb_col", None)
    bot.pop("climb_to", None)
    while step > 0 and bot["path"]:
        tx, ty, tz = nodes[bot["path"][0]]
        dx, dy, dz = tx - x, ty - y, tz - z
        dist = math.hypot(dx, dz)
        if dist <= step:
            if (_STATE.get("step_jumps", True) and abs(ty - seg_y) >= STEP_JUMP_RISE
                    and abs(dy) >= STEP_JUMP_RISE and abs(dy) > STEP_JUMP_LAST_SLOPE * dist):
                # the edge in this last bit of the leg: still on the floor
                # below, the node up on the box (or the other way round)
                bot["step_t"], bot["step_up"] = now, dy > 0
            x, y, z = tx, ty, tz
            seg_y = ty
            step -= dist
            reached = bot["path"].pop(0)
            if _STATE.get("elevators") and _elevator_for(reached) is not None:
                break                    # in the car: the ride is the next tick's (_elevator_step)
        else:
            x += dx / dist * step
            z += dz / dist * step
            y_from = y
            y += dy * (step / dist)
            bot["yaw"] = int(math.atan2(-dx, dz) / (2 * math.pi) * 65536) & 0xFFFF
            y_line = y
            y = _grounded(x, y, z, seg_y, ty)
            if _STATE.get("no_up_jumps") and ty < y_from and y - y_from > LEDGE:
                y = _grounded(x, y_line, z, y_from, ty)      # going down: that was the floor overhead
            if (_STATE.get("step_jumps", True) and abs(ty - seg_y) >= STEP_JUMP_RISE
                    and abs(y - y_line) > STEP_JUMP_OFF_LINE):
                # up onto a box or a ledge, or down off one (the floor under
                # it doesn't follow the leg as on stairs or a ramp): a jump
                # or a fall, not a slide (see STEP_JUMP_RISE)
                bot["step_t"], bot["step_up"] = now, y > y_line
            step = 0
    bot["seg_y"] = seg_y
    bot["pos"] = [x, y, z]
    bot["moving"] = True
    if _STATE.get("fall_time") and prev[1] - y > FALL_TIME_CM:
        bot["falling"] = {"t": now - dt, "from": prev[1], "to": y, "at": (x, z)}
        _falling(bot, now)
        return
    bot.pop("step_code", None)
    t0 = bot.get("step_t")
    if t0 is not None:
        if now - t0 < STEP_JUMP_SECONDS:
            up = bot.get("step_up") and now - t0 < STEP_JUMP_UP_SECONDS
            bot["step_code"] = JUMP_CODE if up else FALL_CODE
        else:
            bot.pop("step_t", None)
    _vault(bot, prev)


# Trains and other moving dangers (Oct 31). A bot whose
# next DANGER_LOOK cm along its path would be inside a hazard now or within
# DANGER_HORIZON (login_flow's "danger_hook": hazards.danger_soon, Station's
# and Bio Lab's trains, Ironwork's press, Outpost's tower, Titan's pit) waits
# where it is, unless it is in the danger already (then it keeps going).
DANGER_LOOK = 250.0
# Out of the way (Nov 10, Bio Lab Secure Point).
# "Keeps going" got a bot off a track it was crossing, but Bio Lab's cutting
# is a corridor: official players walked along it (its path points run
# along the track), so a bot already on the track when the train came on
# (28 m/s as it arrives) kept going along it, and a bot fighting or in cover
# there didn't move at all. Now a bot in a hazard's way (the danger hook at
# its own feet, whatever it is doing) sprints straight for the nearest path
# point within ESCAPE_RADIUS that is out of it, the way clear at waist
# height, one on its own level first; then it plans its way on from there,
# and waits at the edge as before. "bots_hazard_escape": false = the old way.
ESCAPE_RADIUS = 600.0        # cm across
ESCAPE_LEVEL = 60.0          # cm up or down: "its own level"
ESCAPE_RISE = 160.0          # cm: no point further up or down
ESCAPE_ARRIVE = 25.0         # cm


# Fire too (Nov 29, a player Nov 25; the owner's pick,
# every server): a lit incendiary is a danger within FIRE_AVOID_CM across (it hurts within 4 m) and FIRE_AVOID_UP
# up or down, for its 7 s: a bot standing in it runs out (the escape above), one walking at it waits at the edge.
# "bot_fire_escape": false = as before.
FIRE_AVOID_CM = 450.0
FIRE_AVOID_UP = 250.0


def _in_fire(p) -> bool:
    for f in list(_FIRES.values()):
        at = f.get("at") if f.get("lit") is not None else None
        if at is not None and abs(p[1] - at[1]) <= FIRE_AVOID_UP and math.hypot(p[0] - at[0], p[2] - at[2]) <= FIRE_AVOID_CM:
            return True
    return False


def _danger_fn():
    """The danger test for bots now: the map's hazards (danger_hook) and, with bot_fire_escape, lit fires; None
    when there is neither."""
    hook = _STATE.get("danger_hook")
    fires = _STATE.get("fire_escape", True) and any(f.get("lit") is not None for f in _FIRES.values())
    if not fires:
        return hook
    if hook is None:
        return _in_fire
    return lambda p: _in_fire(p) or hook(p)


def _escape_target(pos, hook, nodes):
    g = _STATE.get("sight3d")
    best = None
    for i, n in enumerate(nodes):
        d = math.hypot(n[0] - pos[0], n[2] - pos[2])
        dy = abs(n[1] - pos[1])
        if d > ESCAPE_RADIUS or dy > ESCAPE_RISE:
            continue
        key = (dy > ESCAPE_LEVEL, d)
        if best is not None and key >= best[0]:
            continue
        try:
            if hook(n):
                continue
            if g is not None and not g.clear((pos[0], pos[1] + 100.0, pos[2]), (n[0], n[1] + 100.0, n[2]),
                                             20.0, 20.0):
                continue
        except Exception:
            continue
        best = (key, i)
    return None if best is None else best[1]


def _escape_hazard(bot: dict, now: float) -> bool:
    """A bot in a hazard's way runs for the nearest point out of it (see
    ESCAPE_RADIUS). True while it does (it moved this tick)."""
    hook = _danger_fn()
    nodes = _NAV.get("nodes")
    pos = bot.get("pos")
    if (hook is None or not nodes or pos is None or not BOTS_MOVE or not is_live() or bot.get("climb")
            or _STATE.get("finished") or _STATE.get("paused") or not _STATE.get("hazard_escape", True)):
        bot.pop("escape", None)
        return False
    try:
        in_way = bool(hook(pos))
    except Exception:
        in_way = False
    i = bot.get("escape")
    if not in_way:
        if i is not None:
            bot.pop("escape", None)
        return False
    if i is None or not 0 <= i < len(nodes) or hook(nodes[i]):
        i = _escape_target(pos, hook, nodes)
        if i is None:
            bot.pop("escape", None)
            return False             # nowhere better within reach: carry on as before
        bot["escape"] = i
        bot["path"] = []             # planned again from where it ends up
        bot.pop("cover_until", None)
    dt = min(now - bot.get("last", now), 0.5)
    bot["last"] = now
    tx, ty, tz = nodes[i]
    x, y, z = pos
    dx, dz = tx - x, tz - z
    d = math.hypot(dx, dz)
    step = BOT_SPRINT_SPEED * dt
    if d <= max(step, ESCAPE_ARRIVE):
        bot["pos"] = [tx, ty, tz]
    else:
        k = step / d
        bot["pos"] = [x + dx * k, y + (ty - y) * k, z + dz * k]
        bot["yaw"] = int(math.atan2(-dx, dz) / (2 * math.pi) * 65536) & 0xFFFF
    bot["seg_y"] = bot["pos"][1]
    bot["moving"] = d > ESCAPE_ARRIVE
    bot["gait"] = "sprint"
    bot["move_code"], bot["move_speed"] = SPRINT_FLAGS >> 8, BOT_SPRINT_SPEED
    return True


def _danger_ahead(bot: dict, pos, nodes) -> bool:
    hook = _danger_fn()
    if hook is None or not bot.get("path"):
        return False
    try:
        if hook(pos):
            return False
        tx, ty, tz = nodes[bot["path"][0]]
        d = math.hypot(tx - pos[0], tz - pos[2])
        k = min(1.0, DANGER_LOOK / d) if d > 0 else 1.0
        ahead = [pos[0] + (tx - pos[0]) * k, pos[1] + (ty - pos[1]) * k, pos[2] + (tz - pos[2]) * k]
        return bool(hook(ahead))
    except Exception:
        return False


# Bots walk the straight line between two path points, and where the points
# were a drop (or a jump) apart the line ran through the air: bots floated
# down from ledges and rose up onto them (Oct 25). On such a leg (more than LEDGE cm up or down) a bot with the map's
# 3D grid keeps to the floor under it, between the two heights: it walks to
# the edge, then drops; it walks up to a box, then is on it. Other legs
# (stairs, ramps, wading in Dam's river) keep the path's own heights: the
# grid's floor is up to ~15 cm off, and under water it's the riverbed.
LEDGE = 50.0

# Ladders (Nov 4, players
# can't). Official players climbed at ~167 cm/s straight up with movement
# code 0x23 (2,609 states in 200 recordings) and fired on a ladder 20 times
# in 473k shots. Where they did (map_ladders.json, _STATE["ladder_cols"]:
# [x, z, y low, y high] columns), a nav leg rising more than LADDER_RISE with
# LADDER_XZ or less across is a ladder: ours floated a bot up it in the
# running pose, or (with the 3D grid) left it at the foot and popped it to
# the top, and it stopped half way to shoot. Now it climbs at that speed with
# that code, can't shoot, and doesn't stop until it's off ("bot_ladders").
# Other steep legs (ledges, Dam's lifts: 644 of Dam's 681) are left alone.
LADDER_RISE = 40.0
LADDER_XZ = 120.0
LADDER_COL_RADIUS = 110.0
LADDER_SPEED = 167.0         # cm/s
LADDER_CODE = 0x23


# On the ladder itself (Nov 7): a bot climbed straight up from its path point
# (the average of where players stood in a 2 m cell) towards the next one,
# 0.5-1 m from the rungs. Now it moves onto the ladder's column (where the
# official players hung on it: map_ladders.json, mean x and z) as it starts
# up, climbs there, and steps off to the path point at the top
# ("ladder_snap": false, the old way).
LADDER_SNAP_SPEED = 250.0    # cm/s across, onto the column
LADDER_TOP_SNAP = 10.0       # cm: a climb ending this close to its point's height is at the top
LADDER_ON_XZ = 20.0          # cm: this close to the column it is on the ladder (else it walks to it first)


def _ladder_col(x: float, z: float, tx: float, tz: float, y0: float, y1: float):
    """The ladder column this leg climbs (nearest to its middle), or None."""
    mx, mz = (x + tx) / 2.0, (z + tz) / 2.0
    best, best_d = None, None
    for c in _STATE.get("ladder_cols") or ():
        d = math.hypot(mx - c[0], mz - c[1])
        if d <= LADDER_COL_RADIUS and c[2] - 60.0 <= y1 and y0 <= c[3] + 60.0 and (best_d is None or d < best_d):
            best, best_d = c, d
    return best


# One at a time (Nov 15, a player's clip, Dam's control room: three bots
# up the same ladder at once, inside each other, sliding up and down over
# each other; players can't pass through each other). A bot at the foot of a
# ladder waits while another bot on that ladder is less than LADDER_SPACING
# above it (or level with it and ahead in the queue: the lower id), for
# at most LADDER_WAIT_MAX seconds. "ladder_one_at_a_time": false = as before.
LADDER_SPACING = 220.0       # cm between two bots on one ladder
LADDER_WAIT_MAX = 6.0        # s at the foot at most, then up anyway


def _ladder_busy(bot: dict, col, y: float, now: float) -> bool:
    """(lock held) Should this bot, at the foot of col, wait for another?"""
    if not _STATE.get("ladder_one_at_a_time", True):
        return False
    since = bot.setdefault("ladder_wait", now)
    if now - since >= LADDER_WAIT_MAX:
        return False
    me = bot.get("id", id(bot))
    for other in _STATE.get("bots", {}).values():
        if other is bot or other.get("hp", 0) <= 0 or not other.get("climb"):
            continue
        oc = other.get("climb_col")
        if oc is None or (oc[0], oc[1]) != (col[0], col[1]) or other.get("pos") is None:
            continue
        above = other["pos"][1] - y
        if above >= LADDER_SPACING or above < -5.0:
            continue                       # far enough up, or below this one (it came down)
        if above > 5.0 or other.get("ladder_wait") is None or other.get("id", id(other)) < me:
            return True                    # already on its way up, or ahead in the queue
    return False


def _ladder_next(col, here, rest, nodes):
    """The path point after `here` when the leg to it climbs on up the same
    ladder column (the climb carries on along the rungs), else None."""
    if not rest:
        return None
    j = rest[0]
    if not 0 <= j < len(nodes):
        return None
    nx, ny, nz = nodes[j]
    rise, across = ny - here[1], math.hypot(nx - here[0], nz - here[2])
    if rise <= LADDER_RISE or across > LADDER_XZ:
        return None
    return j if _ladder_col(here[0], here[2], nx, nz, here[1], ny) is col else None


# Vaulting a broken window (Oct 31, Paloo). Official players went through those windows over the sill with
# a jump: their state's movement code (second byte of record+7) 0x10 while
# rising, ~0.9 m up onto the sill, then 0x2C coming down (0x90 / 0xAC
# sprinting). A bot crossing a window (login_flow.vault_panes: the map's
# window panes, the sill's top from the sight grid) now does the same: its
# shown height follows an arc up to VAULT_CLEAR over the sill within
# VAULT_REACH of the pane, with those codes. Only what the others see; its
# path and position stay on the ground.
VAULT_REACH = 90.0           # cm either side of the pane
VAULT_CLEAR = 15.0           # cm over the sill at the top of the jump
VAULT_MIN_RISE = 30.0        # less than this to the sill: no jump (a doorstep)
VAULT_MAX_RISE = 160.0       # more: not a sill it vaults (a window up a wall)
JUMP_CODE = 0x10
FALL_CODE = 0x2C
# Up onto boxes and ledges (Nov 5; a player R). Bots took the official players' own routes, jumps up
# included (map_climbs.json), but went up them in the running pose. A leg
# rising or dropping STEP_JUMP_RISE or more where the floor under the bot
# (the 3D grid, _grounded) is more than STEP_JUMP_OFF_LINE off the leg's own
# line (a box's side, not stairs or a ramp) now shows the players' jump (0x10)
# up and fall (0x2C) down. "step_jumps": false goes back.
# Shown for STEP_JUMP_SECONDS: up, the jump for STEP_JUMP_UP_SECONDS then the
# landing (0x2C), as the players' own jumps went; down, the fall.
STEP_JUMP_RISE = 60.0
STEP_JUMP_OFF_LINE = 25.0
STEP_JUMP_LAST_SLOPE = 1.2   # the leg's last bit: steeper than any stairs
STEP_JUMP_SECONDS = 0.4
STEP_JUMP_UP_SECONDS = 0.2


# Where a bot wanders to (Oct 31). It picked any path point at random, so bots spent as much time
# in corners nobody used as in the lanes fights happen in. Now a point's
# chance goes with how often official players moved into its cell
# (map_heat.json, tools/nav_climbs.py; _STATE["heat"]: cell -> count), by its
# square root so the quieter places still come up. Chasing, hunting and the
# objective work as before.
GOAL_HEAT_POWER = 0.5


def _goal_weights():
    nodes = _NAV.get("nodes") or []
    heat = _STATE.get("heat")
    key = (id(nodes), len(nodes), id(heat))
    memo = _STATE.get("goal_weights")
    if memo is not None and memo[0] == key:
        return memo[1]
    acc, out = 0.0, None
    if heat and nodes:
        out = []
        for n in nodes:
            acc += (heat.get(nav_cell(n), 0) + 1) ** GOAL_HEAT_POWER
            out.append(acc)
    _STATE["goal_weights"] = (key, out)
    return out


# Lookouts (Nov 11, Island, the upper floors official players
# used 3-4x as much as an average spot). Bots could walk there (their routes
# reach it) but never stayed: 60% of their routes head for an enemy, and
# nothing held them anywhere. A lookout is a path point that official
# players used at least as much as the map's median point and that stands
# LOOKOUT_RISE above the median height of the points within LOOKOUT_RADIUS.
# A share of the wandering routes goes to one, and a bot arriving holds it
# for LOOKOUT_HOLD seconds (it still turns and shoots; a fight or a new
# route ends it as before). "bot_lookouts": false turns it off.
LOOKOUT_SHARE = 0.25          # of the wandering (not hunting) routes
LOOKOUT_RISE = 300.0          # cm above the points around it
LOOKOUT_RADIUS = 3000.0       # cm
LOOKOUT_HOLD = (8.0, 15.0)    # s


def _find_lookouts(nodes: list, heat: dict) -> list:
    """The indexes of the lookouts among these path points. (Dec 27, a server's log) The first bot to look for
    one had every point's distances to all the others worked out with the bots' lock held: 1.3 million on Dam, 0.5 to
    1.2 s there, all in one packet; everyone stood still and then the bots moved 3.5 m at once. A point is a lookout
    when more than half of the points around it stand LOOKOUT_RISE below it, so a point with nothing that low in its
    part of the map is out without a single distance, and the low ones are counted first. Same answer
    (test_bot_lookouts_quick)."""
    if not heat or len(nodes) < 20:
        return []
    hs = [heat.get(nav_cell(n), 0) for n in nodes]
    floor = max(sorted(hs)[len(hs) // 2], 1)
    cell, hypot = LOOKOUT_RADIUS, math.hypot
    grid: dict = {}
    for n in nodes:
        grid.setdefault((int(n[0] // cell), int(n[2] // cell)), []).append((n[1] + LOOKOUT_RISE, n[0], n[2]))
    for pts in grid.values():
        pts.sort()
    out = []
    for i, n in enumerate(nodes):
        if hs[i] < floor:
            continue
        x, y, z = n[0], n[1], n[2]
        gx, gz = int(x // cell), int(z // cell)
        parts = []
        for dx in (-1, 0, 1):
            for dz in (-1, 0, 1):
                pts = grid.get((gx + dx, gz + dz))
                if pts:
                    parts.append((pts, bisect.bisect_right(pts, (y, math.inf))))
        if not any(k for _pts, k in parts):
            continue
        low = sum(1 for pts, k in parts for _y, px, pz in pts[:k] if hypot(px - x, pz - z) < cell)
        if not low:
            continue
        high = 0
        for pts, k in parts:
            high += sum(1 for _y, px, pz in pts[k:] if hypot(px - x, pz - z) < cell)
            if high >= low:
                break
        if low > (low + high) // 2 and low + high >= 10:
            out.append(i)
    return out


def lookout_points() -> list:
    """The current map's lookout path points (memoised per nav graph)."""
    nodes = _NAV.get("nodes") or []
    heat = _STATE.get("heat")
    key = (id(nodes), len(nodes), id(heat))
    memo = _STATE.get("lookouts_memo")
    if memo is not None and memo[0] == key:
        return memo[1]
    out = _find_lookouts(nodes, heat)
    _STATE["lookouts_memo"] = (key, out)
    return out


# (Dec 23, Boxing on Station, simulated) With only its fists or a knife a bot stopped at the players' hold spots all the same
# and watched an angle it can't shoot down, 10 to 15 s and again. Match setting "bot_melee_no_watch" (default off = as
# before): with nothing but a knife or fists no hold spot and no lookout.
def _no_watching(bot: dict) -> bool:
    return bool(_STATE.get("melee_no_watch")) and (_melee_only() or bool(bot.get("melee_only")) or room_melee_only(bot))


def _lookout_goal(bot: dict, rng, goal: int) -> int:
    """Now and then a lookout instead of the wandering goal."""
    if _no_watching(bot):
        return goal
    if not _STATE.get("bot_lookouts", True) or rng.random() >= LOOKOUT_SHARE:
        return goal
    pts = lookout_points()
    if not pts:
        return goal
    pick = rng.choice(pts)
    bot["lookout"] = pick
    return pick


def _lookout_arrived(bot: dict, here: int, now: float, rng) -> bool:
    """The bot got to the lookout it was sent to: it holds it a while."""
    target = bot.pop("lookout", None)
    if target is None or target != here or not _STATE.get("bot_lookouts", True) or _by_own_spawn(bot):
        return False
    bot["hold_until"] = now + rng.uniform(*LOOKOUT_HOLD)
    return True


# Hold spots (Nov 26).
# In the official Team Deathmatch recordings a living player stood on one
# spot (within 1.5 m for 3 s or more) about 17 % of the time and moved less
# than 2 m in 10 s about 7 % of the time (Hide 13 %, Gas Station 11 %);
# our bots, sampled every 10 s on one server, 1-5 %: they ran all the time and
# never stopped to watch an angle. map_holds.json
# (tools/hold_spots_from_replays.py) lists per map the spots players held
# and the way they faced there ([x, y, z, yaw, holds, median s]). A bot on a
# quiet route (no enemy, no objective of its own, nobody it just lost
# sight of, not shot at) passing within HOLD_SPOT_NEAR of one stops there
# now and then, faces that way and watches it for about the players'
# median time there; it still turns and fights when it sees someone, and
# being shot at from out of sight ends the hold. Not two teammates on
# one spot. Match setting "bot_hold_spots".
HOLD_SPOT_NEAR = 150.0           # cm (across) from the spot
HOLD_SPOT_DY = 150.0             # cm (height)
HOLD_SPOT_CHANCE = 0.5           # passing a spot
HOLD_SPOT_SCALE = (0.6, 1.4)     # times the spot's median
HOLD_SPOT_SECONDS = (3.0, 12.0)  # s, the hold's bounds
HOLD_SPOT_COOLDOWN = (12.0, 25.0)  # s after a hold (or a pass) before the next
HOLD_SPOT_QUIET = 5.0            # s since it last saw an enemy
HOLD_SPOT_MATE = 400.0           # cm: a teammate holding this close takes the spot
HOLD_SPOT_CELL = 400.0           # cm, lookup grid


# Not right beside its own spawn (Dec 25, a player on Airport's Secure Point): some
# of the players' hold spots lie 1.5 to 15 m from a spawn point, and a bot that had only just set out stopped there for up
# to 12 s. Match setting "bot_hold_spawn_cm" (default 0 = as before): nearer to where its life began than that, a bot
# holds no such spot and no lookout.
def _by_own_spawn(bot: dict) -> bool:
    near, at, pos = _STATE.get("hold_spawn_cm") or 0.0, bot.get("spawn"), bot.get("pos")
    return bool(near and at and pos) and math.hypot(pos[0] - at[0], pos[2] - at[2]) < near


def set_hold_spots(rows) -> None:
    """The current map's hold spots (map_holds.json rows), or None."""
    if not rows:
        _STATE["hold_spots"] = None
        return
    grid: dict = {}
    for r in rows:
        try:
            x, y, z, yaw, n, med = (float(v) for v in r[:6])
        except (TypeError, ValueError):
            continue
        grid.setdefault((int(x // HOLD_SPOT_CELL), int(z // HOLD_SPOT_CELL)), []).append((x, y, z, yaw, n, med))
    _STATE["hold_spots"] = grid


# Hold spots in a lift shaft (Dec 22, bots floating in the air). Official players "held" there because they stood in the
# lift or on a gantry that moves: Station's lift at the top (180 cm over the shaft floor), Island's two (688 cm) and four
# on Ironwork (540 cm) have nothing under them, so a bot stopped there to watch an angle and stayed in the air once the
# car had gone. 7 of 1,155 spots. Match setting "bot_hold_floor" (on): false = as before.
HOLD_FLOOR_GAP = 130.0


def drop_floating_holds(grid) -> int:
    """Leaves out the current map's hold spots with no floor within HOLD_FLOOR_GAP under them. Returns how many."""
    spots = _STATE.get("hold_spots")
    if grid is None or not spots or not _STATE.get("bot_hold_floor", True):
        return 0
    gone = 0
    for cell, rows in list(spots.items()):
        keep = []
        for r in rows:
            try:
                floors = [grid.floor_below(r[0] + dx, r[1] + 40.0, r[2] + dz, 3000.0)
                          for dx in (-40.0, 0.0, 40.0) for dz in (-40.0, 0.0, 40.0)]
            except Exception:
                return gone
            floors = [f for f in floors if f is not None]
            if floors and r[1] - max(floors) > HOLD_FLOOR_GAP:
                gone += 1
            else:
                keep.append(r)
        if len(keep) != len(rows):
            spots[cell] = keep
            _STATE.pop("hold_anchor_memo", None)
    return gone


# Hold spots off the bots' paths (Dec 6). Bots walk from path point to path point, and on many maps
# the nearest point to a spot is 1.5-3 m from it (Ironwork 21 of 42 spots,
# Outpost 21 of 36, Gas Station 35 of 60 within 1.5 m): a bot never came
# within HOLD_SPOT_NEAR of the others, and never held them. And a spot off
# the usual routes (an upper floor, a catwalk) was only held when a route
# happened to pass it. Bot samples Dec 5-6 against the official TDM
# recordings, share of alive time within 2.5 m of a hold spot: bots /
# players Outpost 5 / 18 %, Ironwork 7 / 18, Gas Station 6 / 21, Hide 9 /
# 24, Station 8 / 16, Titan 23 / 37, Rust 18 / 30. Now each spot has an
# anchor, its nearest path point within HOLD_SPOT_ANCHOR at its height; a
# bot at the anchor counts as at the spot ("bot_hold_anchors"), and a share
# of the wandering routes heads for a spot's anchor, picked by how often the
# players held it, and holds it on arrival ("bot_hold_goals").
HOLD_SPOT_ANCHOR = 300.0         # cm: a spot's anchor path point, at most this far across
HOLD_SPOT_AT_NODE = 80.0         # cm from the anchor point counts as there
HOLD_GOAL_SHARE = 0.25           # of the wandering routes that don't go to a lookout


def _hold_anchors():
    """(anchor grid {cell: [(node xyz, spot)]}, [(node, spot)], cumulative
    weights) for the current map's spots and path points (memoised)."""
    grid = _STATE.get("hold_spots")
    nodes = _NAV.get("nodes") or []
    key = (id(grid), id(nodes), len(nodes))
    memo = _STATE.get("hold_anchor_memo")
    if memo is not None and memo[0] == key:
        return memo[1]
    out = ({}, [], [])
    if grid and nodes:
        ng: dict = {}
        for i, n in enumerate(nodes):
            ng.setdefault((int(n[0] // HOLD_SPOT_CELL), int(n[2] // HOLD_SPOT_CELL)), []).append(i)
        acc = 0.0
        for cell_spots in grid.values():
            for s in cell_spots:
                gx, gz = int(s[0] // HOLD_SPOT_CELL), int(s[2] // HOLD_SPOT_CELL)
                best, bd = None, HOLD_SPOT_ANCHOR
                for dx in (-1, 0, 1):
                    for dz in (-1, 0, 1):
                        for i in ng.get((gx + dx, gz + dz), ()):
                            n = nodes[i]
                            if abs(n[1] - s[1]) > HOLD_SPOT_DY:
                                continue
                            d = math.hypot(n[0] - s[0], n[2] - s[2])
                            if d <= bd:
                                best, bd = i, d
                if best is None:
                    continue
                n = nodes[best]
                out[0].setdefault((int(n[0] // HOLD_SPOT_CELL), int(n[2] // HOLD_SPOT_CELL)), []).append((n, s))
                out[1].append((best, s))
                acc += max(float(s[4]), 1.0)
                out[2].append(acc)
    _STATE["hold_anchor_memo"] = (key, out)
    return out


def _hold_spot_near(pos):
    grid = _STATE.get("hold_spots")
    if not grid or pos is None:
        return None
    gx, gz = int(pos[0] // HOLD_SPOT_CELL), int(pos[2] // HOLD_SPOT_CELL)
    best, bd = None, HOLD_SPOT_NEAR
    for dx in (-1, 0, 1):
        for dz in (-1, 0, 1):
            for s in grid.get((gx + dx, gz + dz), ()):
                if abs(s[1] - pos[1]) > HOLD_SPOT_DY:
                    continue
                d = math.hypot(s[0] - pos[0], s[2] - pos[2])
                if d <= bd:
                    best, bd = s, d
    if best is None and _STATE.get("bot_hold_anchors", True):
        # at a spot's anchor path point (a spot 1.5-3 m off the path)
        anchors = _hold_anchors()[0]
        bd = HOLD_SPOT_AT_NODE
        for dx in (-1, 0, 1):
            for dz in (-1, 0, 1):
                for n, s in anchors.get((gx + dx, gz + dz), ()):
                    if abs(n[1] - pos[1]) > HOLD_SPOT_DY:
                        continue
                    d = math.hypot(n[0] - pos[0], n[2] - pos[2])
                    if d <= bd:
                        best, bd = s, d
    return best


def _hold_goal(bot: dict, rng, goal: int) -> int:
    """Now and then a hold spot's anchor point instead of the wandering
    goal, picked by how often the players held the spot (not one a teammate
    holds or heads for)."""
    if _no_watching(bot):
        return goal
    if (not _STATE.get("bot_hold_spots") or not _STATE.get("bot_hold_goals", True)
            or rng.random() >= HOLD_GOAL_SHARE):
        return goal
    _grid, pairs, acc = _hold_anchors()
    if not pairs:
        return goal
    import bisect
    taken = {m.get("hold_goal") for m in _mates(bot)} | {m.get("hold_spot") for m in _mates(bot)}
    for _try in range(4):
        k = min(bisect.bisect_left(acc, rng.random() * acc[-1]), len(pairs) - 1)
        node, s = pairs[k]
        if node not in taken and (s[0], s[2]) not in taken:
            bot["hold_goal"] = node
            return node
    return goal


def _hold_goal_arrived(bot: dict, here: int, now: float, rng) -> bool:
    """The bot got to the hold spot it was sent to: it holds it (as a spot
    passed on a quiet route, without the pass's coin toss)."""
    target = bot.pop("hold_goal", None)
    if target is None or target != here:
        return False
    bot["hold_spot_next"] = 0.0
    return _try_hold_spot(bot, now, rng, sure=True)


def _try_hold_spot(bot: dict, now: float, rng, sure: bool = False) -> bool:
    """The bot just passed a players' hold spot on a quiet route: maybe it
    stops there and watches the spot's angle (bot["hold_yaw"]). sure: it
    came for this spot (_hold_goal_arrived), no coin toss."""
    if not _STATE.get("bot_hold_spots") or not _STATE.get("hold_spots") or _STATE.get("hunt_all"):
        return False
    if _no_watching(bot) or _by_own_spawn(bot):
        return False
    if (bot.get("target") is not None or bot.get("push") or bot.get("climb") or bot.get("focus") is not None
            or bot.get("flag_run") or now < bot.get("hold_spot_next", 0.0)
            or now - bot.get("seen_t", -1e9) < HOLD_SPOT_QUIET):
        return False
    t = bot.get("threat")
    if t is not None and now - t[1] < THREAT_SECONDS:
        return False
    s = _hold_spot_near(bot.get("pos"))
    if s is None:
        return False
    for m in _mates(bot):
        hs = m.get("hold_spot")
        if hs is not None and m.get("hold_until", 0.0) > now and math.hypot(hs[0] - s[0], hs[1] - s[2]) <= HOLD_SPOT_MATE:
            return False
    bot["hold_spot_next"] = now + rng.uniform(*HOLD_SPOT_COOLDOWN)
    if not sure and rng.random() >= HOLD_SPOT_CHANCE:
        return False
    secs = min(max(s[5] * rng.uniform(*HOLD_SPOT_SCALE), HOLD_SPOT_SECONDS[0]), HOLD_SPOT_SECONDS[1])
    bot["hold_until"] = now + secs
    bot["hold_yaw"] = _face_u16(s[3])
    bot["hold_spot"] = (s[0], s[2])
    bot["hold_from"] = now
    bot["hold_spot_next"] = bot["hold_until"] + rng.uniform(*HOLD_SPOT_COOLDOWN)
    return True


# A bot that stops to watch faced where it had been running, or a hold spot's angle from a metre off the spot: 0.5 % of
# all bot time was spent on a wall within 1.5 m, up to 14 s at a time (Dec 22, 30 simulated matches; Oceanfront's and
# Observatory's lookouts most). With "bot_look_open" it turns, once a hold, to the nearest direction with
# LOOK_OPEN_CM clear before its eyes (the most open one where none has that much).
LOOK_WALL_CM = 150.0
LOOK_OPEN_CM = 1200.0
LOOK_EYE_CM = 150.0


def _clear_ahead(grid, pos, yaw_u16: int, cm: float) -> bool:
    a = yaw_u16 / 65536 * 2 * math.pi
    eye = (pos[0], pos[1] + LOOK_EYE_CM, pos[2])
    return grid.clear(eye, (eye[0] - math.sin(a) * cm, eye[1], eye[2] + math.cos(a) * cm), 10.0, 0.0)


def _look_open(bot: dict, now: float) -> None:
    """Standing to watch with a wall before its eyes: the nearest open direction instead (bot["open_yaw"])."""
    if not _STATE.get("look_open") or bot.get("target") is not None or bot.get("climb"):
        return
    key = (round(bot["pos"][0]), round(bot["pos"][2]), bot.get("hold_until"))
    if bot.get("open_for") != key:
        bot["open_for"], bot["open_yaw"] = key, None
        grid = _STATE.get("sight3d")
        yaw = int(bot.get("yaw", 0)) & 0xFFFF
        if grid is None or _clear_ahead(grid, bot["pos"], yaw, LOOK_WALL_CM):
            return
        ways = [(yaw + turn * 4096 * side) & 0xFFFF for turn in range(1, 9) for side in (1, -1)]
        for cm in (LOOK_OPEN_CM, LOOK_OPEN_CM / 2, LOOK_WALL_CM * 2):
            best = next((w for w in ways if _clear_ahead(grid, bot["pos"], w, cm)), None)
            if best is not None:
                bot["open_yaw"] = best
                break
    if bot.get("open_yaw") is not None:
        bot["yaw"] = bot["open_yaw"]


def _holding_spot(bot: dict, now: float) -> None:
    """While a hold spot is held: face its angle; shot at from out of sight ends it."""
    if bot.get("hold_yaw") is None:
        return
    t = bot.get("threat")
    if bot.get("hold_until", 0.0) <= now or (t is not None and t[1] >= bot.get("hold_from", now)):
        bot.pop("hold_yaw", None)
        bot.pop("hold_spot", None)
        if bot.get("hold_until", 0.0) > now:
            bot["hold_until"] = now
        return
    if bot.get("target") is None:
        bot["yaw"] = bot["hold_yaw"]


def _wander_goal(rng, count: int) -> int:
    w = _goal_weights()
    if not w or len(w) != count:
        return rng.randrange(count)
    import bisect
    return min(bisect.bisect_left(w, rng.random() * w[-1]), count - 1)


def _vault(bot: dict, prev) -> None:
    """bot["lift"] (cm shown over its position) and bot["vault_code"] while
    it crosses a window's sill, else 0 / None."""
    bot["lift"] = 0.0
    bot["vault_code"] = bot.pop("step_code", None)     # a box or a ledge (_advance), unless a window
    panes = _STATE.get("vault_panes")
    if not panes or not bot.get("moving") or prev is None or bot.get("pos") is None:
        return
    x, y, z = bot["pos"]
    px, pz = prev[0], prev[2]
    mx, mz = x - px, z - pz
    ml = math.hypot(mx, mz)
    if ml < 1.0:
        return
    for p in panes:
        cx, cz = p["c"]
        nx, nz = p["n"]
        d = (x - cx) * nx + (z - cz) * nz
        if abs(d) >= VAULT_REACH:
            continue
        if abs((x - cx) * nz - (z - cz) * nx) > p["half"]:
            continue
        if abs(mx * nx + mz * nz) < 0.5 * ml:
            continue                                   # walking along the window, not through it
        rise = p["sill"] + VAULT_CLEAR - y
        if not VAULT_MIN_RISE <= rise <= VAULT_MAX_RISE:
            continue
        bot["lift"] = rise * (1.0 - (d / VAULT_REACH) ** 2)
        d_prev = (px - cx) * nx + (pz - cz) * nz
        bot["vault_code"] = JUMP_CODE if abs(d) < abs(d_prev) else FALL_CODE
        return


# Floating where a bot stopped (Nov 11, Dam Gun Game). A bot that stops to fight stays where it is on its
# leg, and a leg from a ledge or a box down to the floor below runs through
# the air (its height follows the line; only a moving bot is put on the floor,
# _grounded). Now a stopped bot (not on a ladder) with no floor within
# SETTLE_FLOAT under it falls to the floor at FALL_SPEED, unless a path point
# is right there at its height: official players stood on it, so something
# holds it up that the sight grid hasn't got (a thin catwalk, a lift).
# "bot_settle": false = the old way.
SETTLE_FLOAT = 45.0          # cm over the floor: more is in the air
SETTLE_NODE_XZ = 60.0        # a path point this near across ...
SETTLE_NODE_Y = 45.0         # ... and at this height: held up
SETTLE_LINK_XZ = 50.0        # or this near a level link between two such points
SETTLE_LINK_REACH = 1500.0   # cm: the points looked at for those links
SETTLE_DEPTH = 1500.0        # cm looked down for a floor
FALL_SPEED = 900.0           # cm/s


def _point_open(n: int) -> bool:
    """A path point that holds a bot up now: not one whose every link is
    closed (Dam's lifts and platforms while they are away, _blocked_links)."""
    edges = _NAV.get("edges") or []
    if not (0 <= n < len(edges)) or not edges[n]:
        return True
    blocked = _blocked_links()
    return any((n, v) not in blocked for v in edges[n])


def _on_walked_floor(pos) -> bool:
    """A spot the official players stood or walked on at this height: within
    SETTLE_NODE_XZ of a path point, or of a level link between two (both
    within SETTLE_NODE_Y of its height), open now."""
    nodes, edges = _NAV.get("nodes") or [], _NAV.get("edges") or []
    if not nodes:
        return False
    x, y, z = pos
    near = [i for i, p in enumerate(nodes)
            if abs(p[1] - y) <= SETTLE_NODE_Y and abs(p[0] - x) <= SETTLE_LINK_REACH and abs(p[2] - z) <= SETTLE_LINK_REACH]
    blocked = None
    for u in near:
        pu = nodes[u]
        if math.hypot(pu[0] - x, pu[2] - z) <= SETTLE_NODE_XZ and _point_open(u):
            return True
        for v in (edges[u] if u < len(edges) else ()):
            pv = nodes[v]
            if abs(pv[1] - y) > SETTLE_NODE_Y:
                continue
            ax, az, bx, bz = pu[0], pu[2], pv[0], pv[2]
            dx, dz = bx - ax, bz - az
            L2 = dx * dx + dz * dz
            k = 0.0 if L2 <= 0 else max(0.0, min(1.0, ((x - ax) * dx + (z - az) * dz) / L2))
            if math.hypot(ax + dx * k - x, az + dz * k - z) <= SETTLE_LINK_XZ:
                if blocked is None:
                    blocked = _blocked_links()
                if (u, v) not in blocked:
                    return True
    return False


# Off a high edge (Dec 24, the logs: "bot_jump" on Dam, 6 in one match, down 3.4 to 7.3 m from one state to the next, 25 cm
# further on). A leg over an edge put the bot on the floor below in the same tick, so everyone saw it vanish up there and
# stand down here. With match setting "bot_fall_time" (default off: as before) a drop of more than FALL_TIME_CM takes the
# time a fall takes (FALL_GRAVITY, at most FALL_FASTEST), in the falling pose; the bot can be shot on its way.
FALL_TIME_CM = 150.0
FALL_GRAVITY = 980.0         # cm/s2
FALL_FASTEST = 2000.0        # cm/s


def _falling(bot: dict, now: float) -> bool:
    """One tick of a fall. False when there is none any more (it was moved elsewhere meanwhile)."""
    f, pos = bot.get("falling"), bot.get("pos")
    if f is None or pos is None or math.hypot(pos[0] - f["at"][0], pos[2] - f["at"][1]) > 1.0 or pos[1] < f["to"] - 1.0:
        bot.pop("falling", None)
        return False
    t = max(0.0, now - f["t"])
    t_fast = FALL_FASTEST / FALL_GRAVITY
    down = 0.5 * FALL_GRAVITY * min(t, t_fast) ** 2 + FALL_FASTEST * max(0.0, t - t_fast)
    y = max(f["to"], f["from"] - down)
    bot["pos"] = [pos[0], y, pos[2]]
    bot["moving"], bot["lift"], bot["vault_code"] = True, 0.0, FALL_CODE
    if y <= f["to"]:
        bot.pop("falling", None)
    return True


# Standing in the air to fight (Dec 27, players; the bot check's log: Dam, 4.5 m up off the roof's edge,
# a bot with an enemy in sight and no path). Players jumped through that spot, so it has path points, and _on_walked_floor took
# them for a floor: a bot that stopped there stayed there. Match setting "bot_air_spots_fall" (default off = as before): at
# these spots, looked at one by one (Dec 13, AIR_UP_MIN: nothing is there), a stopped bot more than AIR_UP_MIN over every
# floor comes down, and plans its way anew from where it lands.
AIR_SPOTS = {"dam": ((620.0, -920.0, 250.0), (680.0, 970.0, 150.0))}      # map -> (x, z, cm around)


def _open_air(pos) -> bool:
    if not _STATE.get("air_spots_fall") or not any(math.hypot(pos[0] - x, pos[2] - z) <= r
                                                   for x, z, r in AIR_SPOTS.get(str(_STATE.get("map_name"))) or ()):
        return False
    grid = _STATE.get("sight3d")
    if grid is None:
        return False
    x, y, z = pos
    f = _audit_floor(grid, _movers(), x, y, z)
    return f is not None and y - f > AIR_UP_MIN


def _settle(bot: dict, now: float) -> bool:
    """Bring a stopped bot hanging in the air down to the floor (one tick's
    worth). True while it is falling."""
    if not _STATE.get("settle", True) or bot.get("climb"):
        return False
    ride = bot.get("elev")
    if ride is not None and (_elevator_for(ride.get("to", -1)) or {}).get("car"):
        return False                     # riding a cable car or gondola, over the drop under it
    if ride is not None and _STATE.get("no_up_jumps"):
        return False                     # in a lift's car: its height is the ride's (_elevator_step)
    g = _STATE.get("sight3d")
    pos = bot.get("pos")
    if g is None or pos is None:
        return False
    x, y, z = pos
    try:
        floor = g.floor_below(x, y + 20.0, z, SETTLE_DEPTH)
    except Exception:
        return False
    if floor is None or y - floor <= (0.5 if bot.get("fall_t") is not None else SETTLE_FLOAT):
        bot.pop("fall_t", None)          # standing (or, falling, landed)
        return False
    if bot.get("fall_t") is None:
        key = (int(x // 25), int(y // 25), int(z // 25))
        if bot.get("held_at") == key:
            return False
        if _on_walked_floor(pos):
            if not _open_air(pos):
                bot["held_at"] = key       # where players walked: leave it (checked once here)
                return False
            bot["path"] = []               # (its way went on up there)
        bot["fall_t"] = now
    dt = min(0.25, max(0.05, now - bot.get("fall_t", now)))
    bot["fall_t"] = now
    ny = max(floor, y - FALL_SPEED * dt)
    bot["pos"] = [x, ny, z]
    bot["seg_y"] = ny
    if ny <= floor:
        bot.pop("fall_t", None)
        return False
    return True


def _grounded(x: float, y: float, z: float, from_y: float | None = None, to_y: float | None = None) -> float:
    g = _STATE.get("sight3d")
    if g is None or from_y is None or to_y is None or abs(to_y - from_y) <= LEDGE:
        return y
    hi, lo = max(from_y, to_y), min(from_y, to_y)
    try:
        floor = g.floor_below(x, hi + 30.0, z, hi - lo + 100.0)
    except Exception:
        return y
    if floor is None:
        return y
    return min(max(floor, lo), hi)


def setup(recorded_afs, recorded_c3, recorded_states, parse_entity, block_end,
          spawns=None, npc_modifier: str | None = None) -> list[int]:
    """Register bots from the recorded players. spawns = {"team_a": [...],
    "team_b": [...]} (cm) on maps other than the recorded one. Returns their
    player ids."""
    with _STATE["lock"]:
        _STATE["bots"].clear()
        _READY_AT.clear()                             # countdowns belong to one match
        _STATE.setdefault("renamed", {}).clear()     # respawn renames belong to one match
        _STATE["modifier"] = npc_modifier
        _STATE["score"] = {0: 0, 1: 0}
        _STATS.clear()
        _FIRE.clear()                                 # (bot_fire_stats) a match's own
        _STATE["fire_stats_at"] = None
        _STATE["stats_gen"] = _STATE.get("stats_gen", 0) + 1   # stats_generation()
        _STATE.setdefault("streaks", {}).clear()     # kill streaks belong to one match
        _STATE["finished"] = False
        # Search and Destroy pauses the bots between rounds; its last round
        # left them paused, and every later match had bots that never shot
        # (Oct 23: all TDM after the night's SND test matches).
        _STATE["paused"] = False
        _STATE["live_at"] = None
        _STATE["live_why"] = None
        for q in list(_PLAYERS.values()):
            q.pop("moved", None)          # everyone waits for this match's countdown again
        if not BOTS_ENABLED:
            return []
        by_ent = {}
        for af in recorded_afs:
            ent_at = parse_entity(af)
            by_ent[struct.unpack_from("<I", af, ent_at)[0]] = (af, ent_at)
        ids = []
        used = {0: 0, 1: 1}  # team_a[0] is the local player's spawn
        # (starts_apart) the start points players have been told already: of two who load at the same moment the second is
        # announced before the first one's opening sets the bots up, and a bot took the very point of the second
        held = [list(p) for p in _STATE.pop("starts_held", None) or ()] if _STATE.get("starts_apart") else []
        per_team = max(0, BOTS_PER_TEAM)
        roster = []
        for team in (0, 1):
            picks = [(e, t, e, None) for e, t in BOT_ROSTER if t == team]
            picks += [(src, t, ne, npid) for src, t, ne, npid in BOT_CLONES if t == team]
            if _STATE.get("roster_both"):
                # (cyborg_full_room) one side takes them all: the other side's six as well
                picks += [(e, team, e, None) for e, t in BOT_ROSTER if t != team]
                picks += [(src, team, ne, npid) for src, t, ne, npid in BOT_CLONES if t != team]
            roster += picks[:(TEAM_BOTS or {}).get(team, per_team)]
        # Spawn points handed out belong to one map. (Bots are set up again
        # when a second player joins before the round is live: the points
        # given to the players by then stay theirs.)
        if _STATE.get("reserved_map") != _STATE.get("map_name"):
            _RESERVED.clear()
        _STATE["reserved_map"] = _STATE.get("map_name")
        # Free For All: every bot on a spot of its own, spread over the whole
        # map. The team halves put the player and the EDEN bots on the
        # neighbouring points of one half and the NAF bots on the other
        # (Oct 25: the match started with everyone face to face).
        spread = None
        if (_STATE.get("ffa") or _STATE.get("spread_start")) and spawns and spawns.get("all"):
            now = time.monotonic()
            taken = [pos for pos, _t, at in list(_RESERVED.values()) if now - at <= RESERVE_SECONDS]
            spread = spread_spawns(spawns["all"], len(roster), taken)
        ctx = {"by_ent": by_ent, "c3": list(recorded_c3), "states": dict(recorded_states),
               "block_end": block_end, "modifier": npc_modifier, "spawns": spawns,
               "roster": {t: [r for r in ([(e, tt, e, None) for e, tt in BOT_ROSTER]
                                          + list(BOT_CLONES)) if r[1] == t] for t in (0, 1)}}
        _STATE["bench"] = ctx
        for i, (src, team, ent, new_pid) in enumerate(roster):
            if src not in by_ent:
                continue
            pos = None
            if spread:
                pos = spread[i % len(spread)]
            elif spawns:
                side = spawns["team_a"] if team == 1 else spawns["team_b"]
                if side:
                    while held and used[team] < len(side) and _on_spot(side[used[team]], held):
                        used[team] += 1           # a player who is still loading starts there
                    pos = side[used[team] % len(side)]
                    if used[team] >= len(side) and _STATE.get("starts_apart"):
                        # more on this side than it has start points (AI Team Deathmatch: six bots and the players)
                        pos = beside_point(pos, list(side) + held + [b["pos"] for b in _STATE["bots"].values() if b.get("pos")]) or pos
                    used[team] += 1
            pid = _make_bot(ctx, src, team, ent, new_pid, pos)
            if pid is not None:
                ids.append(pid)
        return ids


# A bot's Duel record on the VS screen (login_flow.vs_record): the recorded
# player's "301 Match / 153 Win / 148 Lost" and #1815 (Nov 4). These
# AF fields, counted from the end of the loadout block, go to zero: ranking,
# a u32 0, matches, wins, winning and losing streak.
VS_AF_FIELDS = ((117, 4), (125, 4), (129, 4), (133, 4), (145, 1), (146, 1))


def vs_blank(af: bytes, end: int) -> bytes:
    if end + 147 > len(af):
        return af
    b = bytearray(af)
    for off, n in VS_AF_FIELDS:
        b[end + off:end + off + n] = bytes(n)
    return bytes(b)


# A bot's level on the scoreboard: the u16 right after its AddPlayer's
# loadout block (login_flow._player_card), which was the recorded player's
# own (Nov 9).
BOT_LEVEL = 1


def with_level(af: bytes, end: int, level: int = BOT_LEVEL) -> bytes:
    if end + 2 > len(af):
        return af
    b = bytearray(af)
    struct.pack_into("<H", b, end, max(1, min(int(level), 0xFFFF)))
    return bytes(b)


def _make_bot(ctx: dict, src: int, team: int, ent: int, new_pid, pos, fresh_entity: bool = False,
              npc: tuple | None = None):
    """One bot from a recorded player (setup's roster entry; add_team_bot):
    into _STATE["bots"] under ent. Returns its player id, or None. Call with
    _STATE["lock"] held."""
    if src not in ctx["by_ent"]:
        return None
    af, ent_at = ctx["by_ent"][src]
    src_pid = af[1:5]
    c3 = next((c for c in ctx["c3"] if c[1:5] == src_pid), None)
    rec = ctx["states"].get(src)
    if new_pid is not None or fresh_entity:
        pid_b = struct.pack("<I", new_pid) if new_pid is not None else src_pid
        af = bytearray(af)
        af[1:5] = pid_b
        struct.pack_into("<I", af, ent_at, ent)
        af = bytes(af)
        c3 = (c3[:1] + pid_b + c3[5:]) if c3 else None
        if rec is not None:
            r = bytearray(rec)
            struct.pack_into("<I", r, 1, ent)
            rec = bytes(r)
    pid = af[1:5]
    try:
        end = ctx["block_end"](af, ent_at + 4)
    except Exception:
        return None
    af = _place(af, ent_at, end, team, pos)
    names = NPC_NAMES.get(team) or NPC_NAMES[0]
    if _STATE.get("roster_both"):
        names = list(names) + [nm for nm in NPC_NAMES.get(1 - team, ()) if nm not in names]
    taken = {b.get("name") for b in _STATE["bots"].values() if b.get("team") == team}
    taken |= set((_STATE.get("skip_names") or {}).get(team) or ())   # kicked in the custom room
    n = sum(1 for b in _STATE["bots"].values() if b.get("team") == team)
    npc_name = next((nm for nm in names[n % len(names):] + names[:n % len(names)]
                     if BOT_DISPLAY_NAMES.get(nm, nm) not in taken), names[n % len(names)])
    if npc is not None:
        # a mode's own NPC (Resource Takeover's sentinels): AddPlayer's NPC
        # flag with its npc_property and npc_modifier names; the game builds
        # the character and its weapons from those
        if len(npc) > 2 and npc[2]:
            # its own name over its head and in the kill feed: for an NPC
            # the game reads the name field as a game-text key (npc00011 =
            # "Guard Sentinel"...; takeover.NPC_NAMES); the recorded player's
            # name and clan it was copied from went out with it before (Nov
            # 14)
            af, shift = _named(af, ent_at, npc[2])
            ent_at, end = shift, end + (shift - ent_at)
        af, shift = _npc_af(af, ent_at, npc[0], npc[1])
        ent_at, end = shift, end + (shift - ent_at)
        npc_name = npc[2] if len(npc) > 2 and npc[2] else npc[0]
    elif ctx.get("modifier") and NPC_FLAG:
        af, shift = _npc_af(af, ent_at, npc_name, ctx["modifier"])
        ent_at, end = shift, end + (shift - ent_at)
    else:
        # player-type bot (listed on the scoreboard) named after the NPC
        af, shift = _rename(af, ent_at, BOT_DISPLAY_NAMES.get(npc_name, npc_name))
        ent_at, end = shift, end + (shift - ent_at)
    af = vs_blank(af, end)
    af = with_level(af, end)
    if rec is not None and pos is not None:
        r = bytearray(rec)
        struct.pack_into("<3h", r, 15, *(max(-32768, min(32767, int(v))) for v in pos))
        rec = bytes(r)
    _STATE["bots"][ent] = {"id": pid, "af": af, "c3": c3, "record": rec, "team": team,
                           "pos": list(struct.unpack_from("<3h", rec, 15)) if rec else None,
                           "spawn": list(struct.unpack_from("<3h", rec, 15)) if rec else None,
                           "path": [], "yaw": (_face_u16(spawn_facing(pos)) if pos is not None
                                               and spawn_facing(pos) is not None else 0x7FFF),
                           "moving": False, "last": time.monotonic(),
                           "hp": bot_full_hp(), "dead_until": 0.0, "block": af[ent_at + 4:end],
                           "ent_at": ent_at,
                           "name": BOT_DISPLAY_NAMES.get(npc_name, npc_name)}
    # (Dec 24, a tester, Pistol Match after a Battle Royale: bots dropped an RPD) The
    # bots of a match's start have the same ids every time and restart_ids clears only those next_id gave out: the gun a bot
    # picked up in the last match was still its own, and fell when it first died in this one.
    for table in (_PICKED, _PICKED_SIDE, _STATE.get("picked_slot") or {}, _DAMAGE):
        table.pop(ent, None)
    return struct.unpack_from("<I", pid)[0]


# A player leaving a team match left their side a player short for the rest
# of it (Oct 31, Bio Lab: 5 players and 6 bots; log 10:52-
# 11:02: three players left, one had taken a bot's place, and no bot came
# back for any of them). add_team_bot puts one in: the first of the team's
# roster not playing (a bot that made room, or one the match started
# without), under a new entity, at a respawn point away from the enemy, with
# its AddPlayer and skills (as for a player joining) for everyone.
def add_team_bot(team: int, points=None) -> list[bytes]:
    ctx = _STATE.get("bench")
    if not ctx or not BOTS_ENABLED or _STATE.get("finished"):
        return []
    with _STATE["lock"]:
        playing = {bytes(b["id"]) for b in _STATE["bots"].values()}
        for src, _t, _ent, new_pid in ctx["roster"].get(team, []):
            if src not in ctx["by_ent"]:
                continue
            af = ctx["by_ent"][src][0]
            pid_b = struct.pack("<I", new_pid) if new_pid is not None else bytes(af[1:5])
            if pid_b in playing:
                continue
            break
        else:
            return []
    side = None
    sp = ctx.get("spawns") or {}
    if points:
        side = points
    elif sp:
        side = sp.get("team_a") if team == 1 else sp.get("team_b")
    pos = pick_spawn(team, side) if side else None
    with _STATE["lock"]:
        ent = next_id()
        if _make_bot(ctx, src, team, ent, new_pid, pos, fresh_entity=True) is None:
            return []
        bot = _STATE["bots"][ent]
        bot["protected_until"] = time.monotonic() + SPAWN_PROTECT_SECONDS
        af = _af_now(bot["af"], bot["ent_at"], bot)
        return [af] + ([bot["c3"]] if bot.get("c3") else [])


NPC_PID_BASE = 0x7D0000          # a mode's NPCs' player ids (clear of the bots' 0x7F00xx)
NPC_BODY_SECONDS = 5.0


def add_npc(prop: str, modifier: str, pos, hp: float, gun: int = 0, team: int = 3, name: str | None = None,
            hold: bool = False):
    """A mode's own NPC into the match (Resource Takeover: a sentinel, a
    heavy, the Metal Reaper): an NPC-flag AddPlayer (prop, modifier) on the
    NPC team (gamemode_common.lua E_TEAM_ID_NPC 3: everyone's enemy) at pos,
    built on a recorded player's like every bot, with the given hp and gun
    (and name: the one shown, no clan). It doesn't respawn (_kill_bot) and
    leaves the match a moment after its death (npc_gone). Returns (entity,
    [AddPlayer]) or (None, []).

    hold: it stays out of the fight and can't be hurt until npc_announced
    (its AddPlayer has gone out; see NPC_HOLD_CAP_S)."""
    ctx = _STATE.get("bench")
    if not ctx or not BOTS_ENABLED or _STATE.get("finished"):
        return None, []
    srcs = [r[0] for t in (0, 1) for r in ctx.get("roster", {}).get(t, []) if r[0] in ctx["by_ent"]]
    if not srcs:
        return None, []
    with _STATE["lock"]:
        n = _STATE["npc_n"] = _STATE.get("npc_n", 0) + 1
        ent = next_id()
        src = srcs[n % len(srcs)]
        if _make_bot(ctx, src, team, ent, NPC_PID_BASE + n, pos, fresh_entity=True,
                     npc=(prop, modifier, name)) is None:
            return None, []
        bot = _STATE["bots"][ent]
        bot.update(npc=prop, hp=float(hp), max_hp=float(hp), c3=None, home=[float(v) for v in pos])
        if gun:
            bot["gun"] = int(gun)
        bot["protected_until"] = time.monotonic()      # no_damage_time_npc = 0
        if hold and _STATE.get("npc_hold", True):
            bot["unannounced"] = time.monotonic()
            bot["protected_until"] = time.monotonic() + NPC_HOLD_CAP_S
        af = _af_now(bot["af"], bot["ent_at"], bot)
    return ent, [af]


# (Dec 11, two players) a Takeover group's NPCs were in the fight from add_npc on, but their
# AddPlayers went out only after the whole group was made. A bomber made next to a player could go off and die in
# between (7 of 15 bomber groups in the match blew up within 1 s of coming in): with "takeover_bomber_no_feed" its
# RemovePlayer went out at once, before its AddPlayer, so the games made it afterwards and kept it for ever, alive,
# frozen and drifting on. Now a held NPC (add_npc hold) neither fights nor takes damage until its AddPlayer is out
# (npc_announced), and a bomber goes off no sooner than BOMBER_ARM_S after that. NPC_HOLD_CAP_S: the protection's
# limit if no one announces it. _STATE "npc_hold" (match_settings "npc_hold_until_added"): false = as before.
NPC_HOLD_CAP_S = 10.0
BOMBER_ARM_S = 1.0


def npc_announced(ents) -> None:
    """their AddPlayers are out: into the fight (a bomber armed BOMBER_ARM_S later)"""
    now = time.monotonic()
    with _STATE["lock"]:
        for ent in ents:
            b = _STATE["bots"].get(ent)
            if b is None or not b.pop("unannounced", None):
                continue
            b["protected_until"] = now
            if b.get("bomber"):
                b["armed_at"] = now + float(_STATE.get("bomber_arm_s", BOMBER_ARM_S))


def npc_gone(entity: int) -> list[bytes]:
    """A dead NPC leaves the match: RemovePlayer b0 <its player id>."""
    with _STATE["lock"]:
        b = _STATE["bots"].get(entity)
        if b is None or not b.get("npc"):
            return []                   # (gone already, or that id is someone else's now)
        _STATE["bots"].pop(entity, None)
        for other in _STATE["bots"].values():
            if other.get("target") == entity:
                other["target"] = None
    return [b"\xb0" + bytes(b["id"])]


def remove_team_bots(team: int, count: int) -> list[bytes]:
    """Take `count` bots of `team` out of the match (a real player took
    their place): RemovePlayer b0 <u32 player id> for everyone, as for a
    player who leaves. Dead bots go first, then the last ones added."""
    out = []
    with _STATE["lock"]:
        mine = [(e, b) for e, b in _STATE["bots"].items() if b.get("team") == team]
        order = list(_STATE["bots"])
        mine.sort(key=lambda eb: (eb[1].get("hp", 0) > 0, -order.index(eb[0])))
        for ent, b in mine[:max(0, count)]:
            _STATE["bots"].pop(ent, None)
            for other in _STATE["bots"].values():
                if other.get("target") == ent:
                    other["target"] = None
            out.append(b"\xb0" + bytes(b["id"]))
    return out


# Vanilla mode rules (mode_rules.json, from gamemode_info.xml and the mode
# scripts): respawn timers and spawn protection.
SPAWN_PROTECT_SECONDS = 3.0


# The mode's contribution_point_rate (Dec 17). The official recordings here: in Search and Destroy (5,
# gamemode_snd.lua contribution_point_rate = 2) every kill's RewardInfo was twice the kill's points (200 a kill, 250 a
# revenge, 300 a king slayer, 400 a 5-streak shutdown; 13 of 13 kills in 67.rep, 45 of 46 across the 10 S&D recordings
# with kill rewards)
# and an assist +100; Team Deathmatch, Secure Point and Capture the Flag (no rate in their scripts) gave the plain
# points. reward_trigger.lua's points times the rate, as the plant (50 -> the recorder's +100) and the bomb going off
# (100 -> +200) also show. Ours gave the plain points in every mode.
# Shotgun Match's items on the map (live_items.py, match setting "live_items"): the running match's in _STATE.
def live_damage(target: int, attacker: int, damage: float) -> float:
    s = _STATE.get("live_items")
    if not s:
        return damage
    try:
        from . import live_items
        return live_items.damage(s, target, attacker, float(damage), time.monotonic())
    except Exception:
        return damage


def live_blast_damage(target: int, attacker: int, damage: float) -> float:
    """A blast's: only where "live_items_modes" has brought the items (Rocket Battle's rockets); no recording shows one with
    them in Shotgun Match."""
    return live_damage(target, attacker, damage) if (_STATE.get("live_items") or {}).get("extra") else damage


def live_points(entity: int) -> float:
    s = _STATE.get("live_items")
    if not s:
        return 1.0
    try:
        from . import live_items
        return 2.0 if live_items.has(s, entity, live_items.SCORE, time.monotonic()) else 1.0
    except Exception:
        return 1.0


def point_rate() -> float:
    """Kill and assist points: the mode's rate ("mode_point_rate") times the room's (room_point_rate)."""
    mode = 1.0
    if _STATE.get("point_rate_on"):
        try:
            mode = max(0.0, float(_STATE.get("mode_point_rate") or 1.0))
        except (TypeError, ValueError):
            mode = 1.0
    return mode * room_point_rate()


# A custom room's Battle Points Distribution Ratio (Dec 17; the room's option "Set distribution ratio for
# all types of battle points", gfx0001703: x1 .. x5 in halves, the settings block's first f32). The game's own code
# never reads it back (the room settings it keeps, 0x140d25c90 + 8, are read for the Highlight and the rest, not
# for this): the server gives battle points, so the server applies it. Ours applied it to the drone bar only
# drones.points: a kill still showed +100, the end screen's score and the XP / GP worked out from it stayed x1.
# Now every battle point is times the ratio: kills and assists (point_rate), the objectives' rewards (Search and
# Destroy, Capture the Flag, Secure Point, a drone shot down, an intercept, the gift box: room_point_rate) and,
# in drones.points, the points over time. Set per match by login_flow (match_settings "room_bp_rate_all", on: it
# changes nothing outside a room whose ratio isn't x1; false = the drone bar alone, as before).
def room_point_rate() -> float:
    if not _STATE.get("room_bp_all"):
        return 1.0
    try:
        return max(1.0, min(5.0, float(_STATE.get("room_point_rate") or 1.0)))
    except (TypeError, ValueError):
        return 1.0


def room_points(points) -> int:
    return int(round(float(points or 0) * room_point_rate()))


def apply_rules(rule: dict) -> None:
    global PLAYER_RESPAWN_SECONDS, BOT_RESPAWN_SECONDS, SPAWN_PROTECT_SECONDS, RESPAWN_DELAY_SECONDS
    # (Dec 8) a mode without one of these gets the defaults back, not the last match's (Front Line had none and
    # kept a GunGame's 1 s respawn after one)
    RESPAWN_DELAY_SECONDS, SPAWN_PROTECT_SECONDS = 1.0, 3.0
    PLAYER_RESPAWN_SECONDS = BOT_RESPAWN_SECONDS = 5.0
    if rule.get("respawn_delay") is not None:
        RESPAWN_DELAY_SECONDS = rule["respawn_delay"] / 1000.0
    force = rule.get("force_respawn")
    if force:
        PLAYER_RESPAWN_SECONDS = BOT_RESPAWN_SECONDS = force / 1000.0
    if rule.get("rule") == "gamemode_gg" and rule.get("respawn_delay"):
        # GunGame: back at respawn_delay by itself. The final client never
        # asks there (official 2025 replays 25, 26, 27: 53 respawns, no 8D,
        # all ~1.0 s after the death), so ours waited for force_respawn, 5 s
        # (Oct 29)
        PLAYER_RESPAWN_SECONDS = BOT_RESPAWN_SECONDS = rule["respawn_delay"] / 1000.0
    if rule.get("no_damage_time") is not None:
        SPAWN_PROTECT_SECONDS = rule["no_damage_time"] / 1000.0
    # player_health_regeneration = 0 (SND Hardcore, Snowball, the battle
    # royals): nobody heals by themselves in this mode
    _STATE["no_regen"] = rule.get("player_health_regeneration") == 0
    # the mode's contribution_point_rate (gamemode_*.lua; mode_rules.json): kill and assist points times it
    # with match_settings "mode_point_rate" (login_flow sets _STATE["point_rate_on"]); a rate of 0 or none = x1
    try:
        rate = float(rule.get("contribution_point_rate") or 0)
    except (TypeError, ValueError):
        rate = 0.0
    _STATE["mode_point_rate"] = rate if rate > 0 else 1.0


# Respawn on request (official 04/50/51.rep): about 1 s after dying the
# client sends CharacterResurrection 8D 00 and the server answers at once;
# without a request it respawns the player at force_respawn (5 s).
RESPAWN_DELAY_SECONDS = 1.0


def _no_respawn_now() -> bool:
    """login_flow._no_respawn_now: the match is decided (no respawns after it)"""
    hook = _STATE.get("match_over_hook")
    try:
        return bool(hook()) if hook is not None else False
    except Exception:
        return False


def arm_respawn(entity: int, fn):
    """Wrap a dead player's respawn so it runs once, from the force timer or
    from request_respawn, whichever comes first."""
    p = _PLAYERS.setdefault(entity, {})
    did = p.get("death_id", 0) + 1
    p["death_id"] = did
    p["dead_at"] = t0 = time.monotonic()
    # a custom room's Respawn limit and Respawn delay penalty (Nov 26, login_flow._room_life: this death counted,
    # whether they may come back this round and how many seconds later): out of respawns, they stay dead
    life_hook = _STATE.get("room_life_hook")
    try:
        life = life_hook(entity) if life_hook is not None else None
    except Exception:
        life = None
    out_of_lives = bool(life is not None and not life[0])
    extra = float(life[1]) if life is not None else 0.0

    def once():
        # a class change while dead gives the player a new entity (92 01):
        # the respawn follows it (Oct 23: the player stayed dead for good)
        q = _PLAYERS.get(current_entity(entity), {})
        if q.get("death_id") != did or q.get("respawn_now") is not once:
            return
        if not q.get("dead"):
            # already back: a round start (Secure Point, Search and Destroy)
            # revived them while this timer was pending. Nov 13, a player
            # (Titan Secure Point): the round start gave them entity
            # 8896, then this timer gave them 8899 and sent it first; their game
            # kept the round's 8896, the server 8899, so nobody could hurt
            # them, their kills named nobody and some players stopped seeing them
            # (entity_mismatch)
            q.pop("respawn_now", None)
            return
        blocked = _STATE.get("respawn_blocked")
        try:
            if blocked is not None and blocked():
                return           # between rounds: the next round brings everyone back
        except Exception:
            pass
        if _no_respawn_now():
            return               # the match is decided (login_flow._no_respawn_now)
        if out_of_lives:
            return               # the room's Respawn limit: back with the next round (a round start revives)
        due = t0 + PLAYER_RESPAWN_SECONDS + extra
        if extra > 0 and time.monotonic() < due - 0.05:
            _STATE["timers"].append((due, once))     # the room's Respawn delay penalty: later with each death
            return
        q.pop("respawn_now", None)
        fn()
    p["respawn_now"] = once
    # a player whose game can't ask (custom rooms, auto_respawn_hook): back
    # when an F would have brought them back, as GunGame's (apply_rules)
    hook = _STATE.get("auto_respawn_hook")
    try:
        early = hook(entity) if hook is not None else None
    except Exception:
        early = None
    if early is not None and early < PLAYER_RESPAWN_SECONDS:
        _STATE["timers"].append((time.monotonic() + max(0.0, float(early)), once))
    return once


def request_respawn(entity: int) -> bool:
    """Client 8D: respawn now if respawn_delay has passed (else as soon as it has)."""
    p = _PLAYERS.get(entity)
    fn = p.get("respawn_now") if p else None
    if fn is None or not p.get("dead"):
        return False
    wait = RESPAWN_DELAY_SECONDS - (time.monotonic() - p.get("dead_at", 0.0))
    if wait <= 0:
        fn()
    else:
        _STATE["timers"].append((time.monotonic() + wait, fn))
    return True


def no_damage(entity: int) -> bytes:
    """NoDamageMode ba (as in the replays: u32 entity, u32 ms) - spawn
    protection after a respawn."""
    return b"\xba" + struct.pack("<II", entity, int(SPAWN_PROTECT_SECONDS * 1000))


def _protected(d: dict) -> bool:
    return time.monotonic() < d.get("protected_until", 0.0)


def end_protection(entity: int) -> list[bytes]:
    """Spawn protection ends as soon as the character acts. Official (12,429
    respawns in 160 replays): NoDamageMode ba <entity> 0 went out the moment
    a protected player fired (411 of 458 who fired within the 3 s), pressed
    the trigger or threw (ChangeSubAction 0x17, a throw's release after its
    0x16 wind-up; it isn't aiming, and aiming alone didn't end it: login_flow
    PROTECTION_ENDING_SUBACTIONS). Ours kept them unhittable for the full 3 s
    while they shot at you."""
    d = _PLAYERS.get(entity) or _STATE["bots"].get(entity)
    if d is None or not _protected(d):
        return []
    d["protected_until"] = 0.0
    return [b"\xba" + struct.pack("<II", entity, 0)]


def is_bot(entity: int) -> bool:
    return entity in _STATE["bots"]


def _path_length(bot: dict) -> float:
    nodes = _NAV.get("nodes") or []
    total, prev = 0.0, bot.get("pos")
    for i in bot.get("path") or []:
        n = nodes[i]
        if prev is not None:
            total += math.hypot(n[0] - prev[0], n[2] - prev[2])
        prev = n
    return total


def _enemy_position(bot: dict, nearest: bool = False):
    """Where a random living enemy is (players and bots), for hunting; with nearest, the nearest one."""
    import random
    ffa = _STATE.get("ffa")
    found = [p["pos"] for p in _PLAYERS.values()
             if not p.get("dead") and p.get("pos") is not None
             and (ffa or p.get("team") != bot.get("team"))]
    found += [o["pos"] for o in _STATE["bots"].values()
              if o is not bot and o["hp"] > 0 and o.get("pos") is not None
              and (ffa or o.get("team") != bot.get("team"))]
    if not found and _STATE.get("shoot_drones", True) and _STATE.get("hunt_drones", True):
        # nobody to hunt (the only enemy dead): the enemy drones left
        # standing (DRONE_AWARE below)
        try:
            from . import drones
            found = [list(pos) for _o, _k, pos in drones.placed_targets(_enemy_side(bot))]
        except Exception:
            found = []
    if nearest and found and bot.get("pos") is not None:
        bp = bot["pos"]
        return min(found, key=lambda p: math.hypot(p[0] - bp[0], p[2] - bp[2]))
    return random.choice(found) if found else None


def _af_now(af: bytes, at: int, bot: dict) -> bytes:
    """A bot's AddPlayer as it is now, for a player joining a running match:
    its current loadout block (a respawn's class gun or Gun Game weapon is
    only in bot["block"]) and where it stands, not where it started (Oct 30: everyone glided to their real places after a late join;
    see login_flow.live_position)."""
    block, pos = bot.get("block"), bot.get("pos")
    hook = _STATE.get("block_end_hook")
    if not block or hook is None:
        return af
    try:
        end = hook(af, at + 4)
    except Exception:
        return af
    b = bytearray(block)
    if pos is not None and len(b) >= 35:
        struct.pack_into("<3f", b, len(b) - tail_len(b, len(b)) + 8, *(float(v) for v in pos))
    if bot.get("hp", BOT_HP) <= 0 and _STATE.get("join_dead_hp", True):
        set_tail_dead(b, len(b))
    elif bot.get("hp") is not None and len(b) >= 35 and _STATE.get("tail_hp", True):
        # its health as it is (official late joiners' AddPlayers carry each
        # character's, "62 part"). Ours kept the recorded player's 100: the
        # Metal Reaper's bar (3,000) came up nearly empty until its first
        # ChangeHP (Nov 15). "bot_tail_hp": false = 100 as recorded.
        struct.pack_into("<f", b, len(b) - tail_len(b, len(b)), float(bot["hp"]) * float(bot.get("hp_show") or 1.0))
    return af[:at + 4] + bytes(b) + af[end:]


# A character already dead when someone joins (Nov 1: joining
# a Search and Destroy under way, the players already dead that round stood
# there with their markers over them). The official late joiner's AddPlayer
# carries each character's hp in its block's tail, 0 for the dead (with the
# f32 after it 0 too): 15 S&D recordings that start mid-match, e.g. 86.rep 8
# of 12 at 0, 61.rep 6 of 9; 500 recordings of every mode: 65 at 0, 62 part,
# the rest 100. Ours copied the recorded player's 100 for everyone.
def set_tail_dead(b: bytearray, end: int) -> None:
    """hp 0 (and the f32 after it) in the tail of a loadout block ending at end."""
    if end >= 35:
        struct.pack_into("<2f", b, end - tail_len(b, end), 0.0, 0.0)


def opening_frames() -> list[bytes]:
    """AddPlayer + ExecuteSkill for every bot (sent with the match opening).
    A bot that respawned has a new entity id; a player joining later gets
    the AddPlayer under the current one."""
    out = []
    with _STATE["lock"]:
        for ent, bot in _STATE["bots"].items():
            af = bot["af"]
            at = bot.get("ent_at")
            if at is not None and struct.unpack_from("<I", af, at)[0] != ent:
                af = bytearray(af)
                struct.pack_into("<I", af, at, ent)
                af = bytes(af)
            if at is not None:
                af = _af_now(af, at, bot)
            out.append(af)
            if bot["c3"]:
                out.append(bot["c3"])
    return out


def bot_player_ids() -> list[int]:
    with _STATE["lock"]:
        return [struct.unpack_from("<I", b["id"])[0] if isinstance(b["id"], (bytes, bytearray)) else b["id"]
                for b in _STATE["bots"].values()]


# Bots seen at one spot and then somewhere else (Nov 21, Broadcast
# TDM; their replay: 2 of 134 bot respawns were shown at their spawn, and the
# bot's first state 15 m and 25 m away, already running). One "bot_jump" line
# (login_flow, "log_bot_jumps") when a bot's first state after a respawn is
# more than JUMP_LOG_CM from its spawn ("respawn"), or one tick moved it that
# far ("tick"): where it was, where it is, and what it was doing
# (JUMP_FLAG_KEYS). At most JUMP_LOGGED a match.
JUMP_LOG_CM = 300.0
JUMP_LOGGED = 20
JUMP_FLAG_KEYS = ("elev", "escape", "climb", "stranded_at", "knocked", "evading", "push", "target",
                  "cover_until", "fall_t", "falling", "dead_since")


def _jump_check(ent: int, bot: dict, p0, now: float) -> None:
    pos = bot.get("pos")
    rv = bot.pop("revived", None)
    if pos is None:
        return
    why = None
    if rv is not None and math.dist(rv[1], pos) > JUMP_LOG_CM:
        why = "respawn"
    elif p0 is not None and math.dist(p0, pos) > JUMP_LOG_CM:
        why = "tick"
    hook = _STATE.get("jump_log_hook")
    if why is None or hook is None or _STATE.get("jump_logs", 0) >= JUMP_LOGGED:
        return
    _STATE["jump_logs"] = _STATE.get("jump_logs", 0) + 1
    try:
        hook(why=why, bot=int(ent), team=bot.get("team"), spawn=[round(v) for v in rv[1]] if rv else None,
             before=[round(v) for v in p0] if p0 is not None else None, pos=[round(v) for v in pos],
             since=round(now - rv[0], 2) if rv else None, path=len(bot.get("path") or ()),
             flags=[k for k in JUMP_FLAG_KEYS if bot.get(k) is not None and bot.get(k) is not False])
    except Exception:
        pass


# A bot that stops (Nov 22, the netcode look): its states went from run speed
# straight to 0 (the speed, f32 at 11). The game draws a character's last
# stretch toward its newest state at that speed, and puts it there at once
# when the speed is under 0.01 (ironsight.exe FUN_1400b8760): a stopping bot
# jumped the 35-54 cm the drawing was behind (a player's replay, Nov 21: 1.2
# jumps a minute; official players, whose games slow down over 2-4 states,
# 0.1). With "bot_stop_ease_ms" (0 = off, as before) a
# stopped bot's states carry its last moving speed falling to 0 over that
# time (at least STOP_EASE_MIN), so the game finishes the stretch first
# (simulated on that replay: 1.14 -> 0.40 jumps a minute).
STOP_EASE_MIN = 0.02


def _stop_speed(bot: dict, now: float) -> float:
    ease = _STATE.get("stop_ease_s", 0.0)
    e = bot.get("ease_from")
    if not ease or not e:
        return 0.0
    v0, t0 = e
    if t0 is None:
        t0 = now
        bot["ease_from"] = (v0, now)
    el = now - t0
    if el >= ease or v0 < 0.05:
        bot["ease_from"] = None
        return 0.0
    return max(STOP_EASE_MIN, v0 * (1.0 - el / ease))


# _lock_one_bot_at_a_time (Dec 16, the owner: players "having connection issues"; a player): a
# player's hit on a bot (on_hit) waits for the bots' lock, and the bots' movement round (state_inner) and shooting round
# (combat_tick) held it across every bot at once: a route search or line-of-sight checks for a dozen bots. On the server's
# slower machine the hits on bots spent 60-370 ms waiting (slow_hit "parts": all of it in the hit itself, none in the
# checks before it). The two rounds now take the lock for one bot at a time, so a hit waits for one bot's turn at
# most. _STATE["lock_per_bot"] False (match_settings "bot_lock_per_bot": false): the whole round at once, as before.
# The threads of hits waiting for the bots' lock: a lock let go is usually taken straight back by the thread that let
# it go (the waiting thread has to wake first), so between two bots a round with a hit waiting stands aside until the
# hit has the lock (at most HIT_WAIT_MAX_S).
HIT_WAITERS: set = set()
HIT_WAIT_MAX_S = 0.005


class hit_lock:
    """The bots' lock for a player's hit (on_hit, login_flow.pvp_hit): marked waiting (HIT_WAITERS) until it has it,
    and how long it waited (HIT_TIMES.wait_ms, for slow_hit's parts)."""

    def __enter__(self):
        me = threading.get_ident()
        t0 = time.perf_counter()
        HIT_WAITERS.add(me)
        try:
            _STATE["lock"].acquire()
        finally:
            HIT_WAITERS.discard(me)
        HIT_TIMES.wait_ms = (time.perf_counter() - t0) * 1000.0
        return self

    def __exit__(self, *exc):
        _STATE["lock"].release()
        return False


HIT_TIMES = threading.local()


def _let_hits_in() -> None:
    until = time.monotonic() + HIT_WAIT_MAX_S
    while HIT_WAITERS and time.monotonic() < until:
        time.sleep(0.0002)


def state_inner(tick: int, time_bytes: bytes | None) -> list[bytes]:
    """C7 messages with every living bot's current position (moving bots
    advance along their route first)."""
    out = []
    now = time.monotonic()
    t = time_bytes if time_bytes and len(time_bytes) == 4 else struct.pack("<I", _now_ms())
    lock = _STATE["lock"]
    with lock:
        _sync_nav_heights()
        bots_now = list(_STATE["bots"].items())
    whole = not _STATE.get("lock_per_bot", True)    # (_lock_one_bot_at_a_time below)
    if whole:
        lock.acquire()
    try:
        for i_bot, (ent, bot) in enumerate(bots_now):
            if i_bot and not whole and HIT_WAITERS:
                _let_hits_in()
            with lock, _turn("moves", bot):
                if _STATE["bots"].get(ent) is not bot:
                    continue
                rec = bot["record"]
                if not rec:
                    bot["last"] = now
                    continue
                if bot["hp"] <= 0:
                    bot["last"] = now
                    # A dead body keeps sending its state for a few seconds
                    # (official replays: ~3 s after KillPlayer, standing still,
                    # move flags 0xNN000300). Ours stopped at the kill, and the
                    # game kept the bot running on its last movement for ~0.9 s
                    # before it fell (Oct 22: "kills feel delayed").
                    died = bot.get("dead_since")
                    bot["shown_yaw"] = None           # (its next life faces where it spawns at once: _shown_yaw)
                    if died is None or now - died > DEAD_STATE_SECONDS or bot.get("pos") is None:
                        continue
                    # Oct 23: the shooter's game kept hitting our dead bots for
                    # up to a second. In 1,259 official kills not one hit came
                    # after the victim's first dead state, and every such state
                    # is the long entry (kind | 0x20: + pitch, aim yaw in degrees,
                    # 0) with the body turned round; ours were short entries.
                    yaw = (bot["yaw"] + 0x8000) & 0xFFFF
                    r = bytearray(rec[0:27])
                    r[0] |= 0x20
                    struct.pack_into("<I", r, 1, ent)
                    r[5] = tick & 0xFF
                    r[6] = STATE_BYTE if now - died < DEAD_SETTLE_SECONDS else DEAD_STATE_BYTE
                    struct.pack_into("<3h", r, 15, *(max(-32768, min(32767, int(v))) for v in bot["pos"]))
                    struct.pack_into("<If", r, 7, DEAD_FLAGS, 0.0)
                    struct.pack_into("<H", r, 23, yaw)
                    deg = yaw * 360.0 / 65536.0
                    out.append(b"\xc7" + bytes(r) + t + struct.pack("<fff", 0.0, deg - 360.0 if deg > 180.0 else deg, 0.0))
                    continue
                if bot.get("knocked"):
                    bot["last"] = now             # knocked down (knock_bot): it stays where it fell,
                    bot["moving"] = False
                    # and goes on saying so (Dec 23, a player in Team Battle Royale): no state was sent for a knocked bot, and the games kept it on its last movement, as they
                    # did the dead (above). A knocked player's own game sends (lab runs in three modes) state byte
                    # 0x10, flags 3, speed 0, about ten times a second.
                    if bot.get("pos") is not None:
                        yaw = int(bot.get("yaw") or 0) & 0xFFFF
                        r = bytearray(rec[0:27])
                        r[0] |= 0x20
                        struct.pack_into("<I", r, 1, ent)
                        r[5], r[6] = tick & 0xFF, DEAD_STATE_BYTE
                        struct.pack_into("<If", r, 7, KNOCKED_FLAGS, 0.0)
                        struct.pack_into("<3h", r, 15, *(max(-32768, min(32767, int(v))) for v in bot["pos"]))
                        struct.pack_into("<H", r, 23, yaw)
                        deg = yaw * 360.0 / 65536.0
                        out.append(b"\xc7" + bytes(r) + t
                                   + struct.pack("<fff", 0.0, deg - 360.0 if deg > 180.0 else deg, 0.0))
                    continue
                p0 = list(bot["pos"]) if bot.get("pos") is not None else None
                if bot.get("statue") or bot.get("sentry"):
                    bot["last"] = now             # (!robots: stands where it came; a Mission's sniper or siege
                    bot["moving"] = False         #  gunner, "sentry": stands there and still shoots)
                elif bot.get("falling") is not None and _falling(bot, now):
                    bot["last"] = now             # on its way down, fighting or not (bot_fall_time)
                elif _escape_hazard(bot, now):
                    pass                          # out of a train's way first, fighting or not
                elif bot.get("target") is None or bot.get("climb"):
                    _advance(bot, now)            # (a bot on a ladder climbs on: no stopping half way)
                elif bot.get("push"):
                    # a long fight: keep moving while shooting, facing the enemy
                    _advance(bot, now)
                    if bot.get("aim_yaw") is not None and not (bot.get("gait") == "sprint" and _knife_pace(bot)):
                        bot["yaw"] = bot["aim_yaw"]        # (sprinting at them with a knife, it faces the way it goes)
                else:
                    bot["last"] = now
                    bot["moving"] = False
                if (not bot.get("moving") and _STATE.get("elevator_out_stopped") and _STATE.get("elevators")
                        and _STATE.get("bot_elevators", True)):
                    _out_of_empty_car(bot, _NAV.get("nodes"))   # stopped in a lift's stop with no car there
                if not bot.get("moving") and not bot.get("climb"):
                    _settle(bot, now)             # stopped over a drop: down to the floor
                _jump_check(ent, bot, p0, now)
                r = bytearray(rec[0:27])
                struct.pack_into("<I", r, 1, ent)    # current entity (changes on every respawn)
                r[5] = tick & 0xFF
                vault = bot.get("vault_code") if bot.get("moving") else None
                if bot.get("pos") is not None:
                    shown = list(bot["pos"])
                    if vault is not None:
                        shown[1] += bot.get("lift") or 0.0      # over a window's sill (_vault)
                    struct.pack_into("<3h", r, 15, *(max(-32768, min(32767, int(v))) for v in shown))
                r[6] = aim_state(bot, now) if _STATE.get("aim_states", True) else STATE_BYTE
                if bot.get("moving"):
                    sprinting = bot.get("gait") == "sprint"
                    fast = (_knife_pace(bot) or (0, BOT_SPRINT_SPEED))[1]
                    if vault is not None:
                        struct.pack_into("<If", r, 7, (vault << 8) | (0x8000 if sprinting else 0),
                                         (fast if sprinting else BOT_RUN_SPEED) / 1000.0)
                    elif sprinting:
                        struct.pack_into("<If", r, 7, SPRINT_FLAGS, fast / 1000.0)
                    else:
                        # the way it goes against the way it faces (_fight_gait)
                        struct.pack_into("<If", r, 7, (int(bot.get("move_code", RUN_FLAGS >> 8)) & 0xFF) << 8,
                                         float(bot.get("move_speed", BOT_RUN_SPEED)) / 1000.0)
                    bot["ease_from"] = (struct.unpack_from("<f", r, 11)[0], None)
                else:
                    struct.pack_into("<If", r, 7, 0, _stop_speed(bot, now))
                shown_yaw = _shown_yaw(bot, now)
                struct.pack_into("<H", r, 23, shown_yaw)
                # the long entry (kind | 0x20): + f32 pitch, f32 aim yaw in
                # degrees, f32 0, where the character looks. The official
                # server's player states carried it in about half the updates
                # (52.rep: 10,078 of 18,490 of the commonest kind), and the
                # spectator camera looks that way. Ours sent bots' short entries
                # only, so watching a bot after dying in Search and Destroy
                # always faced the same way (Oct 27).
                r[0] |= 0x20
                deg = shown_yaw * 360.0 / 65536.0
                out.append(b"\xc7" + bytes(r) + t
                           + struct.pack("<fff", float(bot.get("pitch_deg", 0.0)), deg - 360.0 if deg > 180.0 else deg, 0.0))
    finally:
        if whole:
            lock.release()
    return out


# Turning at a player's pace (Dec 11: bots snap). A bot's yaw jumps to a new target or the next leg of its route at once, so the game showed it turned 90 or
# 180 degrees from one state (~33 ms) to the next. Official players (99 recordings, Dec 2024 - Aug 2025, 10 million
# state steps of the S C7 yaw): a 90-degree turn took 139 ms at the 10th percentile, 237 ms typically, 534 at the 90th,
# and only 2.4% under 100 ms; turning steps ran 36 deg/s typically, 211 at the 90th percentile and 696 at the 99th. The
# yaw the states carry now turns toward the bot's own at up to "bot_yaw_turn_rate" deg/s (match_settings; 0 = at once,
# as before): 700 makes a 90-degree turn ~130 ms, the quick end of the players', well inside the bots' reaction time
# (0.35 s and up) before a first shot. Only what the game is shown: aim, sight and routes use the bot's own yaw.
def _shown_yaw(bot: dict, now: float) -> int:
    want = int(bot.get("yaw") or 0) & 0xFFFF
    rate = float(_STATE.get("yaw_turn_rate") or 0.0)
    prev, last = bot.get("shown_yaw"), bot.get("shown_yaw_t")
    bot["shown_yaw_t"] = now
    if rate <= 0 or prev is None or last is None or not 0.0 <= now - last <= 0.5:
        bot["shown_yaw"] = want
        return want
    diff = ((want - int(prev) + 0x8000) & 0xFFFF) - 0x8000
    step = rate * (now - last) * 65536.0 / 360.0
    shown = want if abs(diff) <= step else (int(prev) + int(step if diff > 0 else -step)) & 0xFFFF
    bot["shown_yaw"] = shown
    return shown


def _attack(attacker: int, target: int, hit: bytes, hp_left: float, part: int = 2) -> bytes:
    """Attack bf for a player's hit, built from the client's HitInfo 90
    (u32 target @1, u32 attacker @5, u16 weapon @9, 3 x vec3 @11, u8 u8 @47,
    f32 distance @49, hitbox @54). The f32 after the part is the target's HP
    left after the hit (official replays: 100 -> 68 -> 36 -> 4 -> 0)."""
    weapon = hit[9:11]
    vectors = hit[11:47].ljust(36, b"\0")
    distance = hit[49:53] if len(hit) >= 53 else struct.pack("<f", 0.0)
    tail = hit[47:49] if len(hit) >= 49 else b"\x03\x01"
    flags = attack_range_flag(struct.unpack("<H", weapon)[0], struct.unpack("<f", distance)[0])
    if len(hit) >= MELEE_HIT_LEN:
        distance = hit[MELEE_HIT_LEN - 4:MELEE_HIT_LEN]      # a melee hit's own distance (melee_as_hit: 49 picks the damage)
    return (b"\xbf" + struct.pack("<IB", target, part) + struct.pack("<f", max(hp_left, 0.0))
            + struct.pack("<II", 0, attacker) + weapon + distance + struct.pack("<I", flags) + vectors + tail)


# The Attack's u32 after the distance: 0x2 when a bullet hit was past the
# gun's range_min (in its damage fall-off). Official, 64,504 bullet hits in
# 150 recordings: 94% of hits within range_min had it clear, 91% between
# range_min and range_max and 94% past range_max had it set. It is the same
# mix for every bullet type (Stopping, AP, EMP, Magnum, none: 130k hits), so
# it doesn't name the bullet (Nov 2, a player's Flinch Bullets question). Ours
# always sent 0. Explosions (0x8), drones (0x20) and thrown weapons (0x400)
# aren't built here. "attack_range_flag": false in match settings: 0 again.
ATTACK_PAST_RANGE = 0x2
# A knife's light attack (its damage_sub) has 0x82, a heavy one 0: 42 and 82 official hits, every one of the 25 that left
# their victim alive a light one with 0x82 (Dec 22, 118 recordings). Ours sent 0 for both. The FIST (one damage for both)
# is in no recording: 0 as before.
ATTACK_LIGHT_MELEE = 0x82
MELEE_HIT_LEN = 65                # a hit made by melee_as_hit: HitInfo 90 (61 bytes), then the hit's own distance


def attack_range_flag(weapon: int, distance: float) -> int:
    if not _STATE.get("attack_range_flag", True):
        return 0
    g = GUNS.get(int(weapon))
    if g and g.get("type") == "melee":
        return (ATTACK_LIGHT_MELEE if g.get("damage") != g.get("damage_sub")
                and float(distance) > float(g.get("range_max") or 0.0) else 0)
    if not g or not str(g.get("type", "")).startswith("bullet"):
        return 0
    try:
        return ATTACK_PAST_RANGE if float(distance) > float(g["range_min"]) else 0
    except (KeyError, TypeError, ValueError):
        return 0


# Official weapon damage (gun_damage.json, built from gun_info.xml) and the
# client's hitbox codes (HitInfo bytes 54..60) -> Attack part numbers, both
# checked against every hit in the 22 official replays.
PART_NAMES = ("head", "neck", "chest", "stomach", "upperarm", "leg", "lowerarm")
HITBOX_PARTS = {
    bytes.fromhex("0000003000c441"): 0, bytes.fromhex("000000a0084443"): 1,
    bytes.fromhex("0000c024118750"): 2, bytes.fromhex("001c02c0389374"): 3,
    bytes.fromhex("c04440443c0f85"): 4, bytes.fromhex("0000000018c432"): 5,
    bytes.fromhex("c044404458ce82"): 6,
}
GUN_DAMAGE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "gun_damage.json")
try:
    with open(GUN_DAMAGE_PATH, encoding="utf-8") as _fh:
        GUNS = {int(k): v for k, v in json.load(_fh)["guns"].items()}
except (OSError, ValueError, KeyError):
    GUNS = {}
REAL_DAMAGE = True        # False = flat BODY_DAMAGE per hit, as before

# Flinch (Dec 24, players: bots). A player who is hit has their view
# thrown off by the game itself (ironsight.exe 0x1400ca560, shown at 0x1400c9e9f): strength 0-100 = the gun's
# stoppingpower at that distance (gun_info: max up to its damage range, min past it, between them in a line; the
# Soft-Point Bullet, the only thing in the game that changes it, adds 20 to both) x (1, or 1.5 for the head and neck, plus
# what the victim's own gun adds: the sniper rifles 1.5 to 3). The view goes FLINCH_MAX_DEG x strength / 100 off and back
# along half a sine in strength x (100 + strength) / 100 ms; hits meanwhile start no second one. No perk changes it.
# Bots had nothing of the kind. With _STATE "bot_flinch" (match setting "bot_flinch", default off: true, or how strong,
# 1 = the game's angle) a bot flinches by the same numbers: no shot during the flinch, and until its aim has settled
# (ours: up to FLINCH_SETTLE_S more) a shot that would have hit only does as far as the angle leaves it on a body.
FLINCH_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "gun_flinch.json")     # tools/gun_flinch.py
try:
    with open(FLINCH_PATH, encoding="utf-8") as _fh:
        GUN_FLINCH = {int(k): v for k, v in json.load(_fh)["guns"].items()}
except (OSError, ValueError, KeyError):
    GUN_FLINCH = {}
FLINCH_MAX_DEG = 5.0          # game_config.lua camera_flinch_max_angle
FLINCH_SETTLE_S = 0.4         # at strength 100, less in proportion
FLINCH_BODY_CM = 25.0         # half a body's width: aim this far off still hits
SOFT_POINT = 103              # attach_info: StoppingPower_Max and _Min +20
SOFT_POINT_ADD = 20.0


def flinch_setting(value) -> float:
    """How strong, from match setting "bot_flinch" (true, false or a number up to 3)."""
    if value is True:
        return 1.0
    return max(0.0, min(3.0, float(value))) if isinstance(value, (int, float)) and value == value else 0.0


def flinch_power(weapon: int, part: int, distance: float, held: int | None, add: float = 0.0, mods=None) -> int:
    """The game's flinch strength, 0-100, of a hit on someone holding gun `held`."""
    row = GUN_FLINCH.get(int(weapon)) or (0, 0, 0)
    g = GUNS.get(int(weapon)) or {}
    r0, r1 = float(g.get("range_min") or 0.0), float(g.get("range_max") or 0.0)
    if mods:
        r0, r1 = r0 * mods[0], r1 * mods[1]
    hi, lo = row[0] + add, row[1] + add
    if distance < r0:
        power = hi
    elif distance <= r1 and r1 > r0:
        power = lo + (1.0 - (distance - r0) / (r1 - r0)) * (hi - lo)
    else:
        power = lo
    rate = 1.5 if part in (0, 1) else 1.0
    if held is not None:
        rate += (GUN_FLINCH.get(int(held)) or (0, 0, 0))[2]
    return max(0, min(100, int(rate * power)))


def flinch_bot(bot: dict, ent: int, attacker: int, weapon: int, part: int, distance: float, now: float,
               mods=None) -> None:
    """(lock held) A bot was hit and lives: its aim is thrown off."""
    strong = _STATE.get("bot_flinch")
    if not strong or bot.get("npc") or bot["hp"] <= 0:
        return
    was = bot.get("flinch")
    if was is not None and now < was[0] + was[2]:
        return
    add, hook = 0.0, _STATE.get("soft_point_hook")
    if hook is not None:
        try:
            add = SOFT_POINT_ADD if hook(attacker, int(weapon)) else 0.0
        except Exception:
            add = 0.0
    power = flinch_power(weapon, part, distance, bot_weapon(ent), add, mods)
    if power <= 0:
        return
    seconds = power * (100 + power) / 100.0 / 1000.0
    bot["flinch"] = (now, FLINCH_MAX_DEG * power / 100.0 * strong, seconds, FLINCH_SETTLE_S * power / 100.0)
    bot["next_shot"] = max(bot.get("next_shot", 0), now + seconds)


def flinch_keeps(bot: dict, distance: float, now: float) -> float:
    """The share of a flinching bot's hits that still hit at that distance; 1.0 once its aim has settled."""
    f = bot.get("flinch")
    if f is None:
        return 1.0
    after = now - f[0] - f[2]
    if after >= f[3]:
        bot.pop("flinch", None)
        return 1.0
    off = distance * math.tan(math.radians(f[1] * (1.0 - max(0.0, after) / f[3])))
    return 1.0 if off <= FLINCH_BODY_CM else FLINCH_BODY_CM / off


def hit_part(hit: bytes) -> int:
    return HITBOX_PARTS.get(bytes(hit[54:61]), 2)


# Attachments that change a bullet's damage (Nov 9). attach_info.xml: the
# Silencer DamageRangeMin x0.9 (the 338 one x1.05), Precision Barrel
# DamageRangeMax x1.2, Modified Rifling DamageRangeMin x1.2, Magnum Bullet
# both x1.1 and Dmgrate_Head +0.2. The official server applied them: of
# 144,637 first hits on full-health players in 1,845 recorded matches (the
# shooter's parts from their AddPlayer / respawn block), the gun_info damage
# alone was exact for 93.5% of hits from guns without these, but only 64-76%
# from guns with them; with these rates 93-97% (Silencer 338: 84%, the rest
# sniper hits through cover). Ours left them out. Armor-Piercing and
# Soft-Point change no damage in the open (exact at gun_info rates). Real
# players' hits only (bots carry no attachments); "attachment_damage": false
# in match settings leaves them out.
# attach_info index -> (DamageRangeMin rate, DamageRangeMax rate, head rate added)
ATTACH_DAMAGE = {
    15: (0.9, 1.0, 0.0), 16: (0.9, 1.0, 0.0),     # Silencer
    67: (1.05, 1.0, 0.0),                           # Silencer 338
    30: (1.0, 1.2, 0.0),                            # Precision Barrel
    31: (1.2, 1.0, 0.0),                            # Modified Rifling
    106: (1.1, 1.1, 0.2),                           # Magnum Bullet
}


def attach_mods(attachments) -> tuple | None:
    """(range_min rate, range_max rate, head rate added) of a gun's
    attachments (attach_info indexes), or None when none changes damage."""
    lo, hi, head, found = 1.0, 1.0, 0.0, False
    for a in set(int(x) for x in attachments or ()):
        m = ATTACH_DAMAGE.get(a)
        if m:
            lo, hi, head, found = lo * m[0], hi * m[1], head + m[2], True
    return (lo, hi, head) if found else None


def shooter_mods(entity, weapon: int):
    """The damage rates of a real player's attachments on this gun
    (_STATE["attach_mods_hook"], login_flow), or None."""
    hook = _STATE.get("attach_mods_hook")
    if hook is None or entity is None:
        return None
    try:
        return hook(entity, int(weapon))
    except Exception:
        return None


def gun_damage(weapon: int, part: int, distance: float, factor: bool = True, mods=None):
    """Official damage for one bullet, or None for weapons this doesn't cover
    (explosives and the like keep the flat damage). The Mace and the Shield's
    bash count as melee (Oct 29;
    their gun_info types "mace" / "shield" weren't covered, so every hit did
    the flat 34: three hits to kill). factor=False leaves out DAMAGE_FACTOR
    (measured on hits on people; a drone takes the gun_info damage). mods:
    the shooter's attachments' rates (attach_mods), for bullets."""
    g = GUNS.get(weapon)
    if weapon == SHIELD_PISTOL and _STATE.get("shield_pistol_deagle") and GUNS.get(SHIELD_PISTOL_LIKE):
        g = dict(g or {}, **{k: GUNS[SHIELD_PISTOL_LIKE][k] for k in SHIELD_PISTOL_LIKE_FIELDS
                             if k in GUNS[SHIELD_PISTOL_LIKE]})
    if g and g.get("type") == "shock":
        # the Taser Gun: each of a shock's ticks (taser.py), wherever the dart went
        return float(_STATE.get("shock_tick_damage", SHOCK_TICK_DAMAGE))
    if not g or not (str(g.get("type", "")).startswith("bullet")
                     or g.get("type") in ("melee", "throwknife", "arrow", "mace", "shield")):
        return None
    d0, d1, r0, r1 = g["damage"], g["damage_sub"], g["range_min"], g["range_max"]
    if not math.isfinite(distance):
        distance = 1e6              # a hit from a distance that is no number (Dec 24): the least it can be, and a number
    rates = g.get("rates") or [1.0] * 7
    if mods and str(g.get("type", "")).startswith("bullet"):
        r0, r1 = r0 * mods[0], r1 * mods[1]
        if mods[2]:
            rates = [rates[0] + mods[2]] + list(rates[1:])
    if distance <= r0:
        base = d0
    elif distance >= r1:
        # (a melee weapon with both ranges equal, e.g. the Shield: past them
        # is its light attack, damage_sub; it used to get the heavy one)
        base = d1
    else:
        base = d0 + (d1 - d0) * (distance - r0) / (r1 - r0)
    if factor:
        base *= DAMAGE_FACTOR.get(weapon, lambda _d: 1.0)(distance)
    return base * (rates[part] if 0 <= part < len(rates) else 1.0)


SHOCK_TICK_DAMAGE = 20.0          # taser.TICK_DAMAGE
SHOCK_STUN_SECONDS = 0.6          # a shocked bot stands and holds its fire this long after each tick


# Where the official damage differs from gun_info.xml (Oct 26, all 1,138
# replays): fists did 5 a punch (all 182 hits; gun_info says 10), and the
# drone Microgun 15% less past 2.5 m (21.2 instead of 25 on 90% of its 407
# hits there, 29.8 to the head; full damage closer in).
DAMAGE_FACTOR = {
    0: lambda d: 0.5,                              # FIST
    9101: lambda d: 0.85 if d > 250.0 else 1.0,    # MICROGUN
}


def change_hp(entity: int, hp: float) -> bytes:
    b = _STATE["bots"].get(entity)
    show = b.get("hp_show") if b is not None else None
    if show:
        hp = hp * float(show)          # a Takeover NPC's health in the game's own scale (login_flow takeover_full_bar)
    return b"\xb9" + struct.pack("<IBf", entity, 0, max(hp, 0.0))


# Knocked down (Nov 16, the owner's pick, a player: Team Battle Royale's "knocked"
# state; the game's groggy, enable_revive in gamemode_rdm.lua). KillPlayer
# kind 1 (handler 0x14030f3b0) puts the victim's character into its groggy
# state (0x1400de600: crawling, sidearm only) and writes the kill feed's
# knock line; ChangeHP kind 5 with HP on a groggy character gets it back
# up (0x140313a10). login_flow's "knock_hook" decides whether a lethal hit
# on a real player knocks instead of kills (and sets their knocked HP);
# None = the hit kills as before.
REVIVED_HP_KIND = 5


def knock_msg(victim: int, attacker: int, weapon: int) -> bytes:
    """KillPlayer ae 01: u32 victim, u32 attacker, u16 weapon, u32 0."""
    return b"\xae\x01" + struct.pack("<IIHI", victim, attacker, int(weapon) & 0xFFFF, 0)


def revived_msg(entity: int, hp: float) -> bytes:
    """ChangeHP b9 kind 5: a knocked character back up with hp."""
    return b"\xb9" + struct.pack("<IBf", entity, REVIVED_HP_KIND, max(float(hp), 1.0))


def knock_player(target: int, killer: int, weapon: int):
    """The knock messages when this lethal hit knocks the player down
    (login_flow's knock_hook), else None. Call with _STATE["lock"] held."""
    hook = _STATE.get("knock_hook")
    if hook is None:
        return None
    try:
        return hook(target, killer, weapon)
    except Exception:
        return None


# Bots knocked down too (Nov 16, the trial's follow-up): login_flow's
# "bot_knock_hook" knocks a bot whose side still has someone standing (its
# HP set to the knocked HP, bot["knocked"]); a knocked bot holds its fire,
# stays where it fell and sends no states (the KillPlayer kind 1 put its
# character into the groggy pose on everyone's screen; what a groggy
# character's own states look like is not known), until it is revived, bleeds
# out or is finished. None = the hit kills as before.
def knock_bot(target: int, killer: int, weapon: int):
    """The knock messages when this lethal hit knocks the bot down, else
    None. Call with _STATE["lock"] held."""
    hook = _STATE.get("bot_knock_hook")
    bot = _STATE["bots"].get(target)
    if hook is None or bot is None or bot.get("knocked") or bot.get("npc") or killer == target:
        return None
    try:
        msgs = hook(target, killer, weapon)
    except Exception:
        return None
    if msgs is not None:
        bot["moving"] = False
        bot["target"] = None
        bot["path"] = []
    return msgs


KILL_OP = b"\xae"          # KillPlayer (kill): the death and its kill feed line


def kill(victim: int, killer: int, weapon: int, obj: int = 0,
         killer_kills: int = 1, victim_kills: int = 0, assists=(), kind: int = 1,
         killer2: int | None = None, team_point: int = 1, flags: int = 0, combo: int = 1) -> bytes:
    """KillPlayer ae (handler 0x14030FAE0): u8 0, u32 killer, u32 victim,
    u16 weapon, u16, u32 flags, u16, u32 killer, u32 object, u32 time, u8 1,
    u8 n + n x u32 assist player ids, u8 killer's kill count, u8 victim's kill
    count (both set the scoreboard Kills column, 0xFF = leave), u8 combo (which
    kill of the killer's chain it is: 1 to 7 in 14,000 official kills,
    0 for a self-kill; from the 10th on the "Infinity Kill" banner adds "+1",
    "+2" ... from it; ours always said 1). The
    victim's deaths go up by one on the client. kind (the second u16) is the
    kill type, the same as the killer's RewardInfo reason: 1 a kill, 0x8001
    a headshot kill (official: every cd matched its ae). killer2 (the second
    killer field) is the drone for a drone's gun (official: Hellbird, Zeus,
    Hydra kills name the owner, then the drone); otherwise the killer.
    team_point (the u16 after the weapon): 1 when the kill is a point for
    the killer's team, which the game adds to the score at the top of the
    screen. Official: 1 in Team Deathmatch, Free For All and Search and
    Destroy; 0 in Secure Point (346 of 346), Capture the Flag (34 of 34),
    GunGame (41 of 41) and for every self-kill. Ours sent 1 everywhere, so
    the games counted kills as team points in those modes too (Oct 29: Capture the Flag at 16/5, the score right again after a capture)."""
    return (b"\xae\x00" + struct.pack("<IIHHIHIII", killer, victim, weapon, team_point, flags, kind,
                                      killer if killer2 is None else killer2, obj, _now_ms())
            + b"\x01" + bytes([len(assists)]) + b"".join(struct.pack("<I", a) for a in assists)
            + bytes([min(killer_kills, 254), min(victim_kills, 254), max(0, min(int(combo), 254))]))


# Scoreboard stats per entity for the current match.
_STATS: dict = _STATE.setdefault("stats", {})    # kept across a hot reload
_PIDS: dict = _STATE.setdefault("pids", {})      # entity -> player id (AddPlayer u32 id)
KILL_SCORE = 100


def stats_for_pid(pid: int) -> dict:
    return dict(_STATS.get(("pid", pid), {}))


def stats_generation() -> int:
    """Changes each time the scoreboard stats start again (a new match)."""
    return _STATE.get("stats_gen", 0)


def set_player_id(entity: int, pid: int) -> None:
    _PIDS[entity] = pid


def _pid(entity: int):
    if entity in _PIDS:
        return _PIDS[entity]
    bot = _STATE["bots"].get(entity)
    if bot is not None:
        return struct.unpack("<I", bot["id"])[0] if isinstance(bot["id"], (bytes, bytearray)) else bot["id"]
    return None


def contribution(entity: int) -> list[bytes]:
    """ContributionPoint ad (0x1403158D0): u32 player id, u8, u16 score,
    u32 objective points, u8, u8, u32, u32. The u32 after the score is the
    match's points from the objective (official Secure Point, 00.rep: 10,
    20, 30 ... with each capture tick's RewardInfo cd 38, unchanged by
    kills); the HUD's "+points toward the drones" shows its rise. Ours sent
    0: capturing showed "+0" there each tick (Oct 27)."""
    pid = _pid(entity)
    if pid is None:
        return []
    st = _STATS.get(_stat_key(entity), {})
    # The last two u32: Capture the Flag's returns and captures of this
    # player (official, 72 CTF recordings: the first rose with each flag
    # returned, 455 of 455 with trigger_recove; the second with each capture,
    # 317 of 317 with trigger_goalin, in a second ContributionPoint right
    # after the first). Ours sent 0 and 0 (Oct 31: a capture was silent).
    return [b"\xad" + struct.pack("<IBHIBBII", pid, 0, min(st.get("score", 0), 0xFFFF),
                                   min(int(st.get("objective", 0)), 0xFFFFFFFF), 0, 0,
                                   int(st.get("recovers", 0)) & 0xFFFFFFFF, int(st.get("captures", 0)) & 0xFFFFFFFF)]


# Messages the official server sent that ours didn't (tools/protocol_diff.py
# over 194 official TDM matches): DronePacket d2 and ExecuteSkill c3 at kills
# and respawns, SyncBulletCount 9c after weapon changes, WeaponTrigger f0 and
# ChangeSubAction f3 around a bot's bursts. Off by default since the Oct 22
# test (the game lagged when shots were fired after they went in); each part
# can be turned on in match_settings.json ("extra_respawn", "extra_ammo",
# "extra_rewards", "extra_trigger", or "official_extras" for all of them).
EXTRA_NAMES = ("respawn", "ammo", "rewards", "trigger")
EXTRAS = _STATE.setdefault("extras", {k: False for k in EXTRA_NAMES})


def extra(name: str) -> bool:
    return bool(EXTRAS.get(name))


def set_extras(settings: dict) -> None:
    every = bool(settings.get("official_extras", False))
    _STATE["bot_launcher_rounds"] = settings.get("bot_launcher_rounds", True) is not False
    _STATE["shield_pickup_pistol_b5"] = settings.get("shield_pickup_pistol_b5", True) is not False
    _STATE["pickup_sidearm_slot"] = settings.get("pickup_sidearm_slot", True) is not False
    _STATE["pickup_swap_sidearm"] = settings.get("pickup_swap_sidearm", False) is True
    _STATE["launcher_drops"] = settings.get("launcher_drops", False) is True       # lies_as_round
    _STATE["shotgun_human"] = settings.get("bot_shotgun_human", False) is True     # shotgun_lands
    _STATE["sidearm_drop_bare"] = settings.get("sidearm_drop_bare", False) is True  # _ground_entry
    _STATE["spawn_flat_distance"] = settings.get("spawn_flat_distance", True) is not False     # _flat_safe
    _STATE["spawn_best_when_close"] = settings.get("spawn_best_when_close", True) is not False
    _STATE["bot_hold_floor"] = settings.get("bot_hold_floor", True) is not False           # drop_floating_holds
    _STATE["nav_box_side"] = settings.get("nav_box_side", True) is not False               # _beside_box
    try:
        _STATE["assist_seconds"] = min(15.0, max(1.0, float(settings.get("assist_seconds") or ASSIST_SECONDS)))
    except (TypeError, ValueError):
        _STATE["assist_seconds"] = ASSIST_SECONDS
    _STATE["bare_gun_entry"] = settings.get("bare_gun_entry", True) is not False   # sent_entry
    _STATE["semi_auto_pace"] = settings.get("bot_semi_auto_pace", False) is True   # _semi_pace
    _STATE["easy_bots_by_file"] = settings.get("easy_bots_by_file", False) is True      # _easy_mods
    _STATE["crossbow_drops"] = settings.get("crossbow_drops", False) is True       # _crossbow_drop
    _STATE["bot_ext_mags"] = settings.get("bot_ext_mags", False) is True
    _STATE["respawn_reset_target"] = settings.get("bot_respawn_reset_target", True) is not False
    _STATE["drop_floor_snap"] = settings.get("drop_floor_snap", False) is True
    _STATE["spawn_not_on_others"] = settings.get("spawn_not_on_others", True) is not False
    _STATE["robot_hit_material"] = settings.get("robot_hit_material", True) is not False
    _STATE["bot_hit_point"] = settings.get("bot_hit_point", False) is True         # _bot_attack
    _STATE["bot_grenade_blind"] = settings.get("bot_grenade_blind", True) is not False
    _STATE["chain_blasts"] = settings.get("chain_blasts", True) is not False
    _STATE["chain_placed"] = settings.get("chain_placed", True) is not False
    _STATE["bot_hold_anchors"] = settings.get("bot_hold_anchors", True) is not False
    _STATE["bot_hold_goals"] = settings.get("bot_hold_goals", True) is not False
    _STATE["melee_hold"] = settings.get("bot_melee_hold", False) is True                   # _melee_stands
    _STATE["melee_in_hand"] = settings.get("bot_melee_in_hand", False) is True             # _melee_held
    _STATE["look_open"] = settings.get("bot_look_open", False) is True                     # _look_open
    _STATE["near_goal"] = settings.get("bot_near_goal", False) is True                     # _near_route
    _STATE["claymore_blast_turn"] = settings.get("claymore_blast_turn", True) is not False
    _STATE["gg_bot_profile"] = settings.get("gg_bot_profile", False) is True
    _STATE["no_vehicle_gun_drops"] = settings.get("no_vehicle_gun_drops", False) is True
    _STATE["drop_items_as_guns"] = settings.get("drop_items_as_guns", False) is True
    _STATE["walk_clear_start"] = settings.get("walk_clear_start", True) is not False
    _STATE["revive_fresh_leg"] = settings.get("bot_revive_fresh_leg", True) is not False
    _STATE["bot_snowball_reload"] = settings.get("bot_snowball_reload", False) is True
    _STATE["bot_snowball_throw"] = settings.get("bot_snowball_throw", False) is True      # _snow_wind (Dec 23)
    _STATE["bot_snowball_impact"] = settings.get("bot_snowball_impact", False) is True    # _snow_land (Dec 23)
    _STATE["bot_snowball_flight"] = settings.get("bot_snowball_flight", False) is True    # _snow_flight (Dec 27)
    _STATE["bot_grenade_ground"] = settings.get("bot_grenade_ground", False) is True      # grenade_ground_path (Dec 27)
    _STATE["spawn_avoid_drones"] = settings.get("spawn_avoid_drones", True) is not False
    _STATE["spawn_camp_fallback"] = settings.get("spawn_camp_fallback", True) is not False
    _STATE["bot_elevators"] = settings.get("bot_elevators", True) is not False
    _STATE["elevator_check_ride"] = settings.get("bot_elevator_check_ride", False) is True
    # (Dec 18) a stopped bot in a lift's stop with the car gone: out to the floor (_out_of_empty_car)
    _STATE["elevator_out_stopped"] = settings.get("bot_elevator_out_when_stopped", False) is True
    # (Dec 18) the bot check counts an elevator's car as a floor where it is now (_audit_lift_points)
    _STATE["audit_lift_cars"] = settings.get("bot_audit_lift_cars", False) is True
    _STATE["bot_hurt_cover"] = bool(settings.get("bot_hurt_cover", False))
    for k in EXTRA_NAMES:
        EXTRAS[k] = bool(settings.get("extra_" + k, every))
    # bots aiming in their states (aim_state); "bot_aim_state": false turns it off
    _STATE["aim_states"] = bool(settings.get("bot_aim_state", True))
    try:     # a stopping bot's speed falls to 0 over this long (_stop_speed); 0 = straight to 0
        _STATE["stop_ease_s"] = max(0.0, min(float(settings.get("bot_stop_ease_ms", 0) or 0), 500.0)) / 1000.0
    except (TypeError, ValueError):
        _STATE["stop_ease_s"] = 0.0
    _STATE["bot_lookouts"] = bool(settings.get("bot_lookouts", True))
    _STATE["bot_hold_spots"] = settings.get("bot_hold_spots", False) is True
    try:
        _STATE["hold_spawn_cm"] = max(0.0, min(10000.0, float(settings.get("bot_hold_spawn_cm", 0) or 0)))     # _by_own_spawn
    except (TypeError, ValueError):
        _STATE["hold_spawn_cm"] = 0.0
    _STATE["bot_map_sight"] = settings.get("bot_map_sight", False) is True
    # bots slow down aiming or strafing while they fight (_fight_gait)
    _STATE["strafe_gaits"] = bool(settings.get("strafe_gaits", True))
    try:
        _STATE["side_speed"] = max(100.0, min(BOT_SIDE_SPEED, float(settings.get("bot_side_speed", BOT_FIGHT_SIDE_SPEED))))
    except (TypeError, ValueError):
        _STATE["side_speed"] = BOT_FIGHT_SIDE_SPEED
    _STATE["wallbang_damage"] = settings.get("wallbang_damage", False) is True     # (wallbang_factor)
    _STATE["nav_air_prune"] = bool(settings.get("nav_air_prune", True))
    # (Dec 17) path points standing past a ledge's edge go back onto the floor (pull_edge_points); false = as before
    _STATE["nav_edge_pull"] = bool(settings.get("nav_edge_pull", True))
    # (Dec 18) a drop's low end recorded mid-jump goes down onto its floor (ground_drop_ends); default off
    _STATE["nav_ground_drops"] = settings.get("nav_ground_drops", False) is True
    # points added from the players' tracks with no floor this close under them go (prune_floating; 0 = the old rule)
    try:
        _STATE["nav_extra_float_drop"] = max(0.0, min(float(settings.get("nav_extra_float_drop", EXTRA_FLOAT_DROP)), 1000.0))
    except (TypeError, ValueError):
        _STATE["nav_extra_float_drop"] = EXTRA_FLOAT_DROP
    _STATE["bot_flanking"] = bool(settings.get("bot_flanking", True))     # spread out and flank
    # Rust's "grounded" hill points more than this over the sight grid's floor
    # go like any other point in the air (prune_floating; 0 = all kept, as before)
    try:
        _STATE["grounded_max_drop"] = max(0.0, min(float(settings.get("nav_grounded_max_drop", 0) or 0), 2000.0))
    except (TypeError, ValueError):
        _STATE["grounded_max_drop"] = 0.0
    # per map, a bigger pocket left behind a wall goes (prune_nav; "nav_pocket_max_maps": {"rust": 8}: Nov 23, a player)
    _pm = settings.get("nav_pocket_max_maps") or {}
    _STATE["nav_pocket_max_maps"] = dict(_pm) if isinstance(_pm, dict) else {}
    # bots near the active point fight for it (_fight_route)
    _STATE["objective_fights"] = bool(settings.get("objective_fights", True))
    _STATE["snd_roles"] = bool(settings.get("snd_roles", True))            # snd.py: carrier focus, defenders hold a site
    _STATE["snd_carrier_first"] = settings.get("snd_carrier_plants_first", False) is True   # carrier_keeps_going
    _STATE["snd_fetch_last_leg"] = settings.get("snd_fetch_last_leg", False) is True       # bomb_leg_ok
    _STATE["loot_death_ownerless"] = bool(settings.get("loot_death_ownerless", True))     # weapon_drop
    _STATE["bot_miss_ring"] = bool(settings.get("bot_miss_ring", True))                   # combat_tick's misses
    _STATE["bot_shotgun_pellets"] = settings.get("bot_shotgun_pellets", False) is True   # combat_tick: pellets
    _STATE["snd_bomb_fetch"] = bool(settings.get("snd_bomb_fetch", False))  # snd.py: one bot sent for a bomb on the ground
    _STATE["snd_step_pickup"] = bool(settings.get("snd_bot_step_pickup", True))  # snd.py: a bot stepping on it takes it
    _STATE["act_break_on_enemy"] = settings.get("bots_act_break_on_enemy", False) is True     # see combat_tick
    _STATE["secondary_on_empty"] = settings.get("bots_secondary_on_empty", False) is True     # _to_secondary
    _STATE["bot_trigger_stops"] = settings.get("bot_trigger_stops", True) is not False  # LADDER_LET_GO
    _STATE["bot_switch_draw"] = settings.get("bot_switch_draw", True) is not False      # _draw: a timed switch
    _STATE["combo_reward_too"] = settings.get("reward_combo_too", False) is True   # combo_reward_hook (Nov 22)
    _STATE["bomber_fire_icon"] = bool(settings.get("takeover_bomber_fire_icon", False))   # a Bomber's kills: the fire icon
    _STATE["bomber_drones"] = bool(settings.get("takeover_bombers_hit_drones", False))    # Bombers go for drones too
    _STATE["bomber_quiet"] = bool(settings.get("takeover_bomber_no_feed", False))   # its own blast's death off the feed
    _STATE["melee_beeline_far"] = settings.get("bot_melee_beeline_far", False) is True   # _melee_route
    _STATE["knife_give_up"] = settings.get("bot_knife_give_up", True) is not False     # _knife_no_way
    _STATE["knife_last_leg"] = settings.get("bot_knife_last_leg", False) is True     # _knife_leg_step
    _STATE["melee_no_watch"] = settings.get("bot_melee_no_watch", False) is True         # _no_watching (Dec 23)
    _STATE["knife_pace"] = settings.get("bot_knife_pace", False) is True                 # _knife_pace (Dec 27)
    _STATE["melee_keep_route"] = settings.get("bot_melee_keep_route", False) is True     # _kept_melee_route (Dec 23)
    _STATE["unstrand_pockets"] = settings.get("bot_unstrand_pockets", False) is True  # _unstrand
    _STATE["on_leg_start"] = settings.get("bot_on_leg_start", False) is True       # _from_here
    try:                                                    # _bomber_visual: the gun its blast is shown as
        _STATE["bomber_visual_gun"] = int(settings.get("takeover_bomber_visual_gun") or 0) or None
    except (TypeError, ValueError):
        _STATE["bomber_visual_gun"] = None
    _STATE["chain_friendly"] = bool(settings.get("chain_friendly", False))   # blasts set off own / team grenades too
    _STATE["npc_hold"] = bool(settings.get("npc_hold_until_added", True))    # npc_announced
    _STATE["bomber_arm_s"] = float(settings.get("takeover_bomber_arm_s", BOMBER_ARM_S))
    try:                                                    # recorded routes walked (_route_walk), 0..1
        _STATE["route_walks"] = max(0.0, min(1.0, float(settings.get("bot_route_walks", 0.0) or 0.0)))
    except (TypeError, ValueError):
        _STATE["route_walks"] = 0.0
    try:                                                    # a bomber at its route's end goes off (_bomber_at_end)
        _STATE["bomber_end_reach"] = float(settings.get("takeover_bomber_end_reach", BOMBER_END_REACH))
    except (TypeError, ValueError):
        _STATE["bomber_end_reach"] = BOMBER_END_REACH
    try:                                                    # a LaWS laser hit on a mode NPC (LASER_NPC_DAMAGE)
        _STATE["laws_npc_damage"] = float(settings.get("takeover_laws_damage") or 0.0)
    except (TypeError, ValueError):
        _STATE["laws_npc_damage"] = 0.0
    _STATE["drone_splash_cover"] = bool(settings.get("drone_splash_cover", True))   # cover from a drone's splash too
    _STATE["next_zone_early"] = bool(settings.get("next_zone_early", True))  # scp.py: to the next zone before it opens
    # a bot's gun back in its hands off a ladder (combat_tick)
    _STATE["ladder_gun_back"] = bool(settings.get("ladder_gun_back", True))
    # long links up a wall are climbs, not ramps (one_way_drops)
    _STATE["ramp_floor_check"] = bool(settings.get("ramp_floor_check", True))
    # links from the players' added points straight up a wall are climbs too (one_way_drops)
    _STATE["nav_extra_wall_check"] = settings.get("nav_extra_wall_check", True) is not False
    _STATE["fire_escape"] = settings.get("bot_fire_escape", True) is not False      # bots out of lit fires (Nov 29)
    _STATE["bot_grenades"] = settings.get("bot_grenades", False) is True             # bots throw frags (Nov 29)
    _STATE["npc_grenades"] = settings.get("mission_npc_grenades", True) is not False  # Mission NPCs' own throws
    _STATE["bot_throw_hands"] = settings.get("bot_throw_hands", False) is True       # a throw takes its hands (Dec 23)
    _STATE["nav_prune_cache"] = settings.get("nav_prune_cache", True) is not False     # set_sight (Nov 29)
    _STATE["nav_inside_pockets"] = settings.get("nav_inside_pockets", True) is not False   # prune_nav (Dec 4)
    # bots hide from enemy attack drones (_evade_drone)
    _STATE["evade_drones"] = bool(settings.get("bots_evade_drones", True))
    _STATE["drone_alert"] = bool(settings.get("drone_alert", True))
    try:                                                    # the yaw states show turns at most this fast (_shown_yaw)
        _STATE["yaw_turn_rate"] = max(0.0, float(settings.get("bot_yaw_turn_rate", 0) or 0))
    except (TypeError, ValueError):
        _STATE["yaw_turn_rate"] = 0.0
    _STATE["route_variety"] = settings.get("bot_route_variety", False) is True     # _varied_route (Dec 13)
    _STATE["air_spots_fall"] = settings.get("bot_air_spots_fall", False) is True                  # _open_air
    _STATE["nav_air_up_maps"] = [str(m) for m in (settings.get("nav_air_up_maps") or []) if isinstance(m, str)]
    _STATE["ctf_objectives"] = bool(settings.get("ctf_objectives", True))   # ctf.py: own dropped flag, its carrier, the enemy flag
    _STATE["ctf_carrier_no_gun"] = bool(settings.get("ctf_carrier_no_gun", True))   # weapon_drop: a flag carrier bot drops no gun
    _STATE["ctf_player_carrier_no_gun"] = settings.get("ctf_player_carrier_no_gun", False) is True   # and a player
    _STATE["ctf_carrier_runs"] = bool(settings.get("ctf_carrier_runs", True))   # ctf.py: a flag carrier runs home, shooting on the move
    # bots shoot placed enemy drones when no enemy is in sight (_drone_target)
    _STATE["shoot_drones"] = bool(settings.get("bots_shoot_drones", True))
    _STATE["bomber_throw"] = bool(settings.get("bomber_throw", True))     # _bomber_visual
    _STATE["hunt_drones"] = bool(settings.get("hunt_drones", True))
    _STATE["drone_first"] = bool(settings.get("bots_drone_first", True))
    _STATE["fight_placed_drones"] = bool(settings.get("bots_fight_placed_drones", True))
    # the Metal Reaper and the other walkers: fought like placed drones, not hidden from
    _STATE["fight_walkers"] = bool(settings.get("bots_fight_walkers", True))
    # the Observer: shot like a placed drone (_ground_targets)
    _STATE["shoot_observers"] = bool(settings.get("bots_shoot_observers", True))
    _STATE["fight_escorts"] = settings.get("bots_fight_escorts", False) is True     # _escort_fought
    _STATE["shoot_escorts"] = settings.get("bots_shoot_escorts", False) is True     # (drones.ESCORT_TARGET_KINDS)
    _STATE["escort_first"] = settings.get("bots_escort_first", False) is True       # _escort_first
    # a stopped bot hanging in the air comes down to the floor (_settle)
    _STATE["settle"] = bool(settings.get("bot_settle", True))
    _STATE["fall_time"] = settings.get("bot_fall_time", False) is True              # _falling
    _STATE["no_up_jumps"] = settings.get("bot_no_up_jumps", False) is True          # _start_level, _advance, _settle
    # bursts at a player standing still are on target more often (AIM_STILL)
    try:
        _STATE["aim_still"] = max(0.0, min(1.0, float(settings.get("bots_aim_still", AIM_STILL) or 0)))
    except (TypeError, ValueError):
        _STATE["aim_still"] = AIM_STILL
    try:
        _STATE["kill_flags_test"] = int(settings.get("kill_flags_test", 0) or 0) & 0xFFFF
    except (TypeError, ValueError):
        _STATE["kill_flags_test"] = 0
    _STATE["hazard_escape"] = bool(settings.get("bots_hazard_escape", True))
    # a reloading bot knifes an enemy in reach (_knife_swing; off unless set)
    _STATE["knife"] = bool(settings.get("bots_knife", False))
    _STATE["knife_close"] = bool(settings.get("bots_knife_close", True))
    _STATE["knife_drones"] = bool(settings.get("bots_knife_drones", True))
    # no hits and no team points once the match is decided (frozen)
    _STATE["end_freeze"] = bool(settings.get("end_freeze", True))
    # bots jump up onto boxes and ledges, and fall off them (_advance)
    _STATE["step_jumps"] = bool(settings.get("step_jumps", True))
    # a late joiner's AddPlayer of a dead character carries hp 0 ("join_dead_hp")
    _STATE["join_dead_hp"] = bool(settings.get("join_dead_hp", True))
    # bots look for a crouched or prone player's head lower ("bot_stance")
    _STATE["stance"] = bool(settings.get("bot_stance", True))
    # a bot just hit fights back the one who hit it first, out to
    # RETURN_FIRE_RANGE ("bot_return_fire", _return_fire_target)
    _STATE["return_fire"] = bool(settings.get("bot_return_fire", True))
    _STATE["bot_threat_memory"] = settings.get("bot_threat_memory", False) is True
    _STATE["bot_hears_shots"] = settings.get("bot_hears_shots", False) is True         # hear_shot
    _STATE["gorgon_glare"] = settings.get("gorgon_glare", False) is True
    _STATE["bot_target_hold"] = settings.get("bot_target_hold", False) is True
    _STATE["bot_flinch"] = flinch_setting(settings.get("bot_flinch", False))          # flinch_bot
    # a scoped bot's sights back on a held target that peeked again ("bot_sniper_rescope": [lo, hi] s; off unset)
    try:
        rs = settings.get("bot_sniper_rescope")
        _STATE["sniper_rescope"] = (float(rs[0]), float(rs[1])) if rs else None
    except (TypeError, ValueError, IndexError):
        _STATE["sniper_rescope"] = None
    # bots climb ladders at the official speed and don't shoot on them ("bot_ladders")
    _STATE["ladders"] = bool(settings.get("bot_ladders", True))
    # one bot at a time up a ladder (LADDER_SPACING)
    _STATE["ladder_one_at_a_time"] = bool(settings.get("ladder_one_at_a_time", True))
    # bots hide from a Zeus only once it has fired (ZEUS_WAITS_FOR_FIRE)
    _STATE["zeus_waits_for_fire"] = bool(settings.get("zeus_waits_for_fire", True))
    # an explosive knife goes off when its thrower's game says so, where it is stuck (STICK_TRIGGER_WEAPONS)
    _STATE["knife_blast_on_trigger"] = bool(settings.get("knife_blast_on_trigger", True))
    # ... and goes off by itself if that never comes (KNIFE_FALLBACK_SECONDS)
    _STATE["knife_fallback"] = bool(settings.get("knife_fallback", True))
    # ... and at once where it stuck when the 1 came before that place was known
    _STATE["knife_trigger_kept"] = settings.get("knife_trigger_kept", False) is True
    # the Ballistic Shield's handgun (210) hits as the Desert Eagle (185) does (SHIELD_PISTOL_LIKE)
    _STATE["shield_pistol_deagle"] = bool(settings.get("shield_pistol_deagle", False))
    # fighting bots keep to their floor, never by a ladder (FIGHT_MOVE_RISE)
    _STATE["fight_same_floor"] = bool(settings.get("fight_same_floor", True))
    # thrown knives taken away 20 s after the throw, as official (0 = never)
    try:
        _STATE["thrown_remove_seconds"] = float(settings.get("thrown_remove_seconds", THROWN_REMOVE_SECONDS) or 0)
        _STATE["bolt_expire"] = bool(settings.get("bolt_expire", True))
        # and they go when their thrower dies (_thrown_on_death)
        _STATE["thrown_remove_on_death"] = bool(settings.get("thrown_remove_on_death", False))
        # a picked-up loot gun swapped out lies with no owner (swap_drop)
        _STATE["swap_loot_ownerless"] = bool(settings.get("swap_loot_ownerless", True))
        # a thrown knife taken away with the official 8f (_thrown_gone)
        _STATE["thrown_gone_8f"] = bool(settings.get("thrown_gone_8f", True))
        # a bot's snowball seen in flight (bot_snowball)
        _STATE["bot_snowball_visible"] = bool(settings.get("bot_snowball_visible", True))
        # loot guns with their plain item, not 0xffff (loot_entry)
        _STATE["loot_real_items"] = bool(settings.get("loot_real_items", True))
        # the Metal Reaper's DART at its own speed (ROUND_FLIGHT)
        _STATE["reaper_dart_speed"] = bool(settings.get("reaper_dart_speed", True))
        # a bot's AddPlayer carries its health as it is (_af_now)
        _STATE["tail_hp"] = bool(settings.get("bot_tail_hp", True))
        # the Reaper's rockets drawn as the Rocket Battle launcher's (REAPER_ROCKET_LOOK)
        _STATE["reaper_rocket_look"] = int(settings.get("reaper_rocket_look", REAPER_ROCKET_LOOK) or 0)
        try:
            _STATE["bot_grenade_fuse_ms"] = max(0, int(settings.get("bot_grenade_fuse_ms", BOT_GRENADE_FUSE_MS) or 0))
        except (TypeError, ValueError):
            _STATE["bot_grenade_fuse_ms"] = BOT_GRENADE_FUSE_MS
    except (TypeError, ValueError):
        _STATE["thrown_remove_seconds"] = THROWN_REMOVE_SECONDS
    # Attack's past-range_min flag, as official ("attack_range_flag")
    _STATE["attack_range_flag"] = bool(settings.get("attack_range_flag", True))
    # Gun Game's EMP MSGL hurts like the M320 (off until the owner picks it)
    _STATE["gungame_emp_msgl_damage"] = bool(settings.get("gungame_emp_msgl_damage", False))
    # cm of a sight line left out next to each end (line_of_sight; "bot_sight_skip_cm")
    _STATE["sight_skip_cm"] = settings.get("bot_sight_skip_cm", SIGHT_SKIP_CM)
    # smoke grenades and Titan's launch dust blind the bots ("bot_smoke_blinds")
    _STATE["smoke_blinds"] = bool(settings.get("bot_smoke_blinds", True))
    # Secure Point: a 4th bot of a team holds the ground around the zone, the others spread in it ("bot_zone_spread")
    _STATE["zone_spread"] = bool(settings.get("bot_zone_spread", True))
    # a bot's hit needs a clear line to the part it lands on ("bot_hit_line_check")
    _STATE["hit_line_check"] = bool(settings.get("bot_hit_line_check", True))


def drone_packet(entity: int) -> list[bytes]:
    pid = _pid(entity)
    if pid is None:
        return []
    from . import drones
    score = int(_STATS.get(_stat_key(entity), {}).get("score", 0))
    return [drones.drone_packet(entity, pid, score)]


def skills_off(entity: int) -> list[bytes]:
    """ExecuteSkill c3 with just the player id (official, at every death)."""
    pid = _pid(entity)
    return [] if pid is None else [b"\xc3" + struct.pack("<I", pid)]


def ammo_sync(entity: int, slot: int = 0) -> list[bytes]:
    """SyncBulletCount 9c for a character's weapon in a slot (built by
    login_flow, which reads loadouts)."""
    hook = _STATE.get("ammo_hook")
    if hook is None:
        return []
    try:
        msg = hook(entity, slot)
    except Exception:
        return []
    return [msg] if msg else []


# Kill rewards (official RewardInfo cd, to the killer only, right before the
# kill's other messages): u32 9 (a kill), u16 reason = the KillPlayer kind,
# u16 0, u32 points, u64 the killer's weapon uid, u32 100, 12 x 00. The
# client shows it as the "+100" kill popup. Only plain and headshot kills
# here; the official reasons also had bits 0x2/0x4/0x8/0x10 (125-200
# points) whose meaning isn't known yet.
KILL_PLAIN, KILL_HEADSHOT = 0x0001, 0x8001
# A self-kill (own grenade or bomb, a fall, Titan's pit): official kind 0x15
# in all 175 of the replays' self-kills, and never anything else. With 0x01
# the game gave the player's team a point (Oct 29).
KILL_SUICIDE = 0x0015
KILL_BARREL = 0x000C
KILL_REWARD_POINTS = 100
_LAST_PART = _STATE.setdefault("last_part", {})   # victim entity -> part of the latest hit


def note_part(victim: int, part: int) -> None:
    _LAST_PART[victim] = part


# Kill kinds (KillPlayer's u16 and RewardInfo's reason): the game's own
# reward script, reward_trigger.lua kill_character (stand='server'), names
# them, and the official recordings agree (Nov 4: 130k kills, 1,300 reward
# popups). An enum, plus 0x8000 for a headshot:
#   0x01 a kill (100)                 0x07 close call: the killer had < 10 HP (100)
#   0x0B a drone's kill (50: its gun, missiles or blast; combos keep the 50)
#   0x03 / 04 / 05 / 06 / 08 / 09 / 02 / 14 the 2nd to 9th+ kill in a chain
#   (double ... penta, hexa, ultra, tsunami, infinity: each within ~4.5 s)
#   then, over all of these and without the headshot bit (0 of 18,875):
#   0x10 / 0F the victim was on a 5+ / 4 kill streak (200 / 150), 0x0D king
#   slayer: the victim was the top of the other side (150), 0x0E a 3 streak
#   (125), 0x0A revenge (125)
# Ours called 0x0B "an explosive kill" (the recordings' 0x0B kills were
# mostly drone blasts): a grenade kill gave +50 instead of +100 (official:
# 0x01 for 3,795 of 7,675 player grenade kills, never 0x0B), a drone's gun
# kill +100 instead of +50, and there was no king slayer or close call.
KIND_POINTS = {0x01: 100, 0x02: 100, 0x03: 100, 0x04: 100, 0x05: 100, 0x06: 100, 0x07: 100, 0x08: 100,
               0x09: 100, 0x0A: 125, 0x0B: 50, 0x0D: 150, 0x0E: 125, 0x0F: 150, 0x10: 200, 0x14: 100}
KILL_CLOSE_CALL, KILL_DRONE, KILL_KING_SLAYER = 0x07, 0x0B, 0x0D
CLOSE_CALL_HP = 10.0
COMBO_KINDS = (0x03, 0x04, 0x05, 0x06, 0x08, 0x09, 0x02, 0x14)
NO_HEADSHOT_KINDS = (0x0A, 0x0D, 0x0E, 0x0F, 0x10)     # they replace the kind, headshot bit and all
DRONE_KILL_POINTS = 50
MULTI_KILL_SECONDS = 4.5
_STREAKS = _STATE.setdefault("streaks", {})     # stat key -> {"streak", "chain", "last", "killed_by"}


def kill_kind(victim: int, killer: int, weapon: int, now: float | None = None, drone: bool = False,
              king: bool = False, killer_hp: float | None = None) -> int:
    """The official kill kind for this kill (reward_trigger.lua's order);
    updates the streak bookkeeping. drone: a drone made it; king: the victim
    was the top of their side; killer_hp: the killer's HP left."""
    now = time.monotonic() if now is None else now
    kk, vk = _stat_key(killer), _stat_key(victim)
    k = _STREAKS.setdefault(kk, {"streak": 0, "chain": 0, "last": -1e9, "killed_by": None})
    v = _STREAKS.setdefault(vk, {"streak": 0, "chain": 0, "last": -1e9, "killed_by": None})
    chain = k["chain"] + 1 if now - k["last"] <= MULTI_KILL_SECONDS else 1
    victim_streak, revenge = v["streak"], v is not k and k.get("killed_by") == vk
    k.update(streak=k["streak"] + 1, chain=chain, last=now)
    v.update(streak=0, chain=0, killed_by=kk)
    # what this kill was, whichever kind wins (missions count revenges and
    # shutdowns that a king slayer replaced: login_flow._kill_progress)
    _STATE["kind_facts"] = {"chain": chain, "revenge": bool(revenge), "shutdown": victim_streak >= 3,
                            # the chain's own kind when a shutdown, king slayer or
                            # revenge takes its place (combo_reward_hook)
                            "combo": ({2: 0x03, 3: 0x04, 4: 0x05, 5: 0x06, 6: 0x08, 7: 0x09, 8: 0x02}.get(chain, 0x14)
                                      if chain >= 2 else None)}
    if victim_streak >= 5:
        return 0x10
    if victim_streak == 4:
        return 0x0F
    if king:
        return KILL_KING_SLAYER
    if victim_streak == 3:
        return 0x0E
    if revenge:
        k["killed_by"] = None
        return 0x0A
    if chain >= 2:
        # Oct 28, a player: a report
        # (ours said penta for every kill after the fifth)
        return {2: 0x03, 3: 0x04, 4: 0x05, 5: 0x06, 6: 0x08, 7: 0x09, 8: 0x02}.get(chain, 0x14)
    if drone:
        return KILL_DRONE
    if killer_hp is not None and killer_hp < CLOSE_CALL_HP:
        return KILL_CLOSE_CALL
    return KILL_PLAIN


def _hp_of(entity: int):
    """A player's or bot's HP as the server keeps it (None if unknown)."""
    if entity in _PLAYERS:
        return _PLAYERS[entity].get("hp", PLAYER_HP)
    b = _STATE.get("bots", {}).get(entity)
    return b.get("hp") if b is not None else None


def reward_info(kind: int, uid: int, points: int = KILL_REWARD_POINTS) -> bytes:
    return b"\xcd" + struct.pack("<IHHIQI", 9, kind, 0, points, uid, 100) + bytes(12)


# Other RewardInfo cd kinds (official, 851 replays; u32 kind, u16 reason,
# u16 0, u32 points, then 24 zero bytes): an assist 11/32 (+50, to each
# helper right after the KillPlayer; 689 in 150 TDM matches), a drone shot
# down 25/35 (+50/100/200 by drone, to the shooter right after its C 97).
# Ours sent neither, so assists and downed drones gave no "+points" popup
# (Oct 25).
REWARD_ASSIST = (11, 32)
REWARD_DRONE_DOWN = (25, 35)


def reward_msg(kind_reason, points: int) -> bytes:
    kind, reason = kind_reason
    return b"\xcd" + struct.pack("<IHHI", kind, reason, 0, points) + bytes(24)


def _reward(killer: int, kind: int, weapon: int, points: int = KILL_REWARD_POINTS) -> None:
    hook = _STATE.get("reward_hook")
    if hook is None:
        return
    try:
        hook(killer, kind, weapon, points)
    except Exception:
        pass


def _progress_kill(killer: int, kind: int, weapon: int) -> None:
    hook = _STATE.get("progress_hook")
    if hook is None:
        return
    try:
        hook(killer, kind, weapon)
    except Exception:
        pass


def _stat_key(entity: int):
    pid = _pid(entity)
    return ("pid", pid) if pid is not None else ("ent", entity)


# Assists (game_config.lua Assist_Time = 5000): everyone else who hurt the
# victim in the last 5 s. The official KillPlayer lists their player ids
# (53.rep: "01 <id>") and their ContributionPoint goes up by 50.
ASSIST_SECONDS = 5.0
# (Dec 22) the official servers counted a helper longer than that file says: of the kills with one other person's hits in
# them (118 recordings), that person was named in 90-97 % from 0.5 to 7 s after the last hit, 66 % at 7 to 7.5 s, 33 % at
# 7.5 to 8 s and 1 in 77 at 8 to 8.5 s. Match setting "assist_seconds" (unset = the 5 s above; the original copy 7.5).
ASSIST_SCORE = 50
_DAMAGE = _STATE.setdefault("damage", {})     # victim entity -> {attacker entity: time}


# A flash or stun that still works on the victim (Dec 22; match setting "debuff_rewards"). Official, 118
# recordings: a kill while a teammate's flash still blinded the victim did not count that teammate as a helper
# (0 of 15 up to 1.5 s after the flash, also with other damage by them: 0 of 5), from 1.9 s on it did (36 of 39, the others after 7 s);
# a stun: not at 0.2, 0.56 and 2.5 s, yes from 4.9 s on. Tear gas and fire count as damage at any time. They got
# RewardInfo 31/36 +10 ("Interfere", reward_trigger.lua debuff_character) in the assist's place.
DEBUFF_SECONDS = {"flash": 1.7, "stun": 3.0}
_DEBUFFS: dict = {}                     # victim -> {attacker: monotonic until}


def note_debuff(victim: int, attacker: int, weapon) -> None:
    secs = DEBUFF_SECONDS.get(str((GUNS.get(weapon) or {}).get("type")))
    if secs and victim != attacker:
        _DEBUFFS.setdefault(victim, {})[attacker] = time.monotonic() + secs


def note_damage(victim: int, attacker: int) -> None:
    _LAST_HIT[victim] = time.monotonic()
    _LAST_PART.pop(victim, None)        # a gun hit notes its part right after
    if victim != attacker:
        _DAMAGE.setdefault(victim, {})[attacker] = time.monotonic()


# Health regeneration, as measured on the official TDM replays: ChangeHP B9
# to everyone every ~135 ms, +1.04 HP each, starting ~7.1 s after the last
# hit on that character, up to full health.
REGEN = True
REGEN_DELAY = 7.1
REGEN_INTERVAL = 0.135
REGEN_STEP = 1.04
# Quick Recovery (skill_info 90 hp_recovery: RecoverHpPrepareTime x0.8,
# RecoverHpTime x0.8). Official (Nov 8; 500 recordings, the perks from each life's
# 8d block): with it the healing starts 5.73 s after the last hit (median of
# 767; without 7.14 s, 1,328) and goes +1.295 HP a tick (without 1.04). Ours
# healed everyone at the plain rate. login_flow's "regen_hook" gives a
# player's (delay rate, time rate) when they spawn.
def regen_rates(entity: int) -> tuple:
    hook = _STATE.get("regen_hook")
    if hook is not None:
        try:
            v = hook(entity)
            if v:
                return (float(v[0]), float(v[1]))
        except Exception:
            pass
    return (1.0, 1.0)
_LAST_HIT = _STATE.setdefault("last_hit", {})     # entity -> monotonic time of the last hit


def regen_tick(now: float | None = None) -> list[bytes]:
    """B9 messages for everyone healing right now (players and bots)."""
    now = time.monotonic() if now is None else now
    if (not REGEN or _STATE.get("no_regen") or _STATE.get("finished")
            or now - _STATE.get("regen_at", 0.0) < REGEN_INTERVAL):
        return []
    # Nov 30 (measured live, regen_run: steps came every ~146 ms, not 135, as the tick runs when the match loop does:
    # 7.2 HP/s instead of 7.7, 9.1 instead of 9.6 with Quick Recovery): the next step is due 135 ms after this one
    # was DUE, not after it ran, so the late bits don't add up (after a pause longer than two steps it starts afresh)
    at = _STATE.get("regen_at", 0.0)
    _STATE["regen_at"] = now if now - at > 2 * REGEN_INTERVAL else at + REGEN_INTERVAL
    # the custom room's HP regeneration rate (login_flow "room_respawn_regen"; 1.0 as made, 0 = none)
    room_rate = _STATE.get("room_regen")
    room_rate = 1.0 if room_rate is None else max(0.0, float(room_rate))
    if room_rate <= 0.0:
        return []
    out = []
    with _STATE["lock"]:
        chars = [(e, p, float(p.get("max_hp") or PLAYER_HP)) for e, p in list(_PLAYERS.items())
                 if not p.get("dead") and not p.get("knocked")]
        chars += [(e, b, bot_full_hp(b)) for e, b in list(_STATE.get("bots", {}).items())
                  if b.get("hp", 0) > 0 and not b.get("knocked")]
        for ent, c, full in chars:
            hp = c.get("hp", full)
            delay_rate, time_rate = c.get("regen_rates") or (1.0, 1.0)
            if hp >= full or now - _LAST_HIT.get(ent, 0.0) < REGEN_DELAY * delay_rate:
                continue
            c["hp"] = min(full, hp + REGEN_STEP * room_rate / (time_rate or 1.0))
            out.append(change_hp(ent, c["hp"]))
            _regen_note(ent, c, hp, full, now, delay_rate)
    return out


# Nov 30 (a player; the owner): each heal as it really ran, from its first step to full health or to the next hit (event regen_run via
# _STATE["regen_log_hook"]): how long after the hit it started, how long it took, HP gained, steps and the mean gap
# between steps. The plan: start REGEN_DELAY (x the perk's rate) after the hit, REGEN_STEP every REGEN_INTERVAL.
_REGEN_RUNS = _STATE.setdefault("regen_runs", {})


def _regen_note(ent: int, c: dict, hp_before: float, full: float, now: float, delay_rate: float) -> None:
    hook = _STATE.get("regen_log_hook")
    if hook is None:
        return
    try:
        hit = _LAST_HIT.get(ent, 0.0)
        run = _REGEN_RUNS.get(ent)
        if run is not None and run["hit"] != hit:
            _regen_flush(ent, run, "cut")
            run = None
        if run is None:
            if hit <= 0.0:
                return                      # never hit (a full bar at spawn heals nothing)
            run = _REGEN_RUNS[ent] = {"hit": hit, "t0": now, "hp0": hp_before, "steps": 0, "last": now,
                                      "bot": ent in _STATE.get("bots", {}), "perk": delay_rate < 1.0}
        run["steps"] += 1
        run["last"] = now
        run["hp1"] = float(c.get("hp", hp_before))
        if run["hp1"] >= full:
            _regen_flush(ent, _REGEN_RUNS.pop(ent), "full")
    except Exception:
        _REGEN_RUNS.pop(ent, None)


def _regen_flush(ent: int, run: dict, how: str) -> None:
    _REGEN_RUNS.pop(ent, None)
    hook = _STATE.get("regen_log_hook")
    if hook is None or run["steps"] < 2:
        return
    if run["bot"]:
        _STATE["regen_bot_logs"] = _STATE.get("regen_bot_logs", 0) + 1
        if _STATE["regen_bot_logs"] % 10:
            return                          # bots: one heal in ten
    dur = run["last"] - run["t0"]
    try:
        hook(how=how, bot=run["bot"], perk=run["perk"], delay_s=round(run["t0"] - run["hit"], 2),
             dur_s=round(dur, 2), hp=round(run["hp1"] - run["hp0"], 1), steps=run["steps"],
             gap_ms=round(1000.0 * dur / max(1, run["steps"] - 1), 1),
             hp_s=round((run["hp1"] - run["hp0"]) / dur, 2) if dur > 0 else None)
    except Exception:
        pass


def _assisters(victim: int, killer: int) -> list[int]:
    hurt = _DAMAGE.pop(victim, {})
    now = time.monotonic()
    return [a for a, t in hurt.items() if a != killer and now - t <= _STATE.get("assist_seconds", ASSIST_SECONDS)]


def is_teamkill(victim: int, killer: int) -> bool:
    """A kill of a teammate, possible only with _STATE["friendly_fire"]."""
    if not _STATE.get("friendly_fire") or _STATE.get("ffa") or victim == killer:
        return False

    def team(e):
        if e in _PLAYERS:
            return _PLAYERS[e].get("team")
        b = _STATE.get("bots", {}).get(e)
        return b.get("team") if b is not None else None
    t = team(killer)
    return t is not None and t == team(victim)


def _entity_team(e):
    if e in _PLAYERS:
        return _PLAYERS[e].get("team")
    b = _STATE.get("bots", {}).get(e)
    return b.get("team") if b is not None else None


def _top_enemy(victim: int, killer: int) -> bool:
    """Was the victim the killer's top-ranked enemy: the most score of
    everyone on the victim's side (everyone but the killer in Free For
    All), with some score? Ties count. Read before this kill's score."""
    vscore = (_STATS.get(_stat_key(victim)) or {}).get("score", 0)
    if vscore <= 0:
        return False
    ffa = bool(_STATE.get("ffa"))
    vteam = _entity_team(victim)
    ents = set(_PLAYERS) | set(_STATE.get("bots", {}))
    for e in ents:
        if e in (victim, killer):
            continue
        if not ffa and (vteam is None or _entity_team(e) != vteam):
            continue
        if (_STATS.get(_stat_key(e)) or {}).get("score", 0) > vscore:
            return False
    return True


def kill_msgs(victim: int, killer: int, weapon: int, via: int | None = None, obj: int = 0) -> list[bytes]:
    rec = _PLAYERS.get(victim) or _STATE["bots"].get(victim)
    if rec is not None:
        rec["dead_at"] = time.monotonic()     # (login_flow.shot_after_death)
    feed = _STATE.get("kill_feed_hook")       # (login_flow._pug_track_kill: the PUG match track's kill feed)
    if feed is not None:
        try:
            feed(int(victim), int(killer), int(weapon))
        except Exception:
            pass
    if killer != victim and killer in _STATE.get("bots", {}):
        fire_note(weapon, "kills")                # (bot_fire_stats)
    ks = _STATS.setdefault(_stat_key(killer), {"kills": 0, "deaths": 0, "score": 0})
    vs = _STATS.setdefault(_stat_key(victim), {"kills": 0, "deaths": 0, "score": 0})
    team_killer = None
    if killer != victim and is_teamkill(victim, killer):
        # a team kill (friendly fire modes: SND Hardcore): no kill, no score,
        # no reward, counted as the victim's death like a self-kill. The kill
        # feed still names who did it, and nobody gets an assist for it
        # (Nov 3, a player's report: the team killer had become
        # the victim's helper)
        team_killer = killer
        killer = victim
    if killer != victim:
        ks["kills"] += 1
        _bot_kill_bolts(killer)
        ks["score"] += int(round(KILL_SCORE * point_rate() * live_points(killer)))
    vs["deaths"] += 1
    # no assists in Free For All (official: 0 in 2,526 FFA kills, 17,362 of
    # 66,477 in Team Deathmatch). Ours gave +50, and in FFA the top of the
    # screen shows that score (Oct 29: 50 against the leader's 1050)
    helpers = [] if _STATE.get("ffa") else [a for a in _assisters(victim, team_killer or killer)
                                            if _pid(a) is not None and not is_teamkill(victim, a)]
    debuffs = _DEBUFFS.pop(victim, None) or {}
    hook = _STATE.get("debuff_reward_hook")
    debuffers = []
    if hook is not None and debuffs and helpers and extra("rewards"):
        now_d = time.monotonic()
        debuffers = [a for a in helpers if debuffs.get(a, 0.0) >= now_d]
        try:
            debuffers = list(hook(debuffers) or ()) if debuffers else []
        except Exception:
            debuffers = []
        helpers = [a for a in helpers if a not in debuffers]
    headshot = _LAST_PART.pop(victim, None) == 0
    flightrec.death(victim, team_killer or killer, weapon, headshot)      # (!bug)
    hook = _STATE.get("record_hook")      # weapon records (login_flow -> weaponrec)
    if hook is not None:
        try:
            hook(victim, killer, weapon, headshot, helpers, via)
        except Exception:
            pass
    king = killer != victim and _top_enemy(victim, killer)
    drone = bool(kill_flags(weapon, via) & KILL_FLAG_DRONE)
    if killer != victim:
        kind = kill_kind(victim, killer, weapon, drone=drone, king=king, killer_hp=_hp_of(killer))
    else:
        # a self-kill (own explosive, Titan's pit): the streak ends, nobody
        # gets a kill, and the game gives no team point for this kind
        kind = KILL_SUICIDE
        _STREAKS.setdefault(_stat_key(victim), {"streak": 0, "chain": 0, "last": -1e9,
                                                 "killed_by": None}).update(streak=0, chain=0)
    if kind == KILL_SUICIDE:
        pass
    elif not extra("rewards"):
        kind = KILL_PLAIN
    elif headshot and kind not in NO_HEADSHOT_KINDS:
        kind |= 0x8000
    if weapon == 0xFFFF and kind == KILL_PLAIN:
        # a barrel's blast (weapon 0xffff): official kind 0x0C (186 of the
        # replays' 430 such kills; the rest streak kinds), with flag 0x8
        kind = KILL_BARREL
    hook = _STATE.get("kill_bp_hook")     # a custom room's battle point rules (login_flow -> drones.on_kill)
    if hook is not None:
        try:
            hook(killer, victim, headshot)
        except Exception:
            pass
    for a in helpers:
        st = _STATS.setdefault(_stat_key(a), {"kills": 0, "deaths": 0, "score": 0})
        st["assists"] = st.get("assists", 0) + 1
        pts = ASSIST_SCORE
        rate = _STATE.get("assist_rate_hook")     # Assist Expert: x2 (login_flow)
        if rate is not None:
            try:
                pts = int(round(ASSIST_SCORE * float(rate(a))))
            except Exception:
                pts = ASSIST_SCORE
        pts = int(round(pts * point_rate() * live_points(a)))
        st["score"] += pts
        hook = _STATE.get("assist_hook")      # mission progress (login_flow)
        if hook is not None:
            try:
                hook(a)
            except Exception:
                pass
        hook = _STATE.get("assist_reward_hook")   # the +50 popup (login_flow)
        if hook is not None and extra("rewards"):
            try:
                hook(a, pts)
            except Exception:
                pass
    # Spotted / Tagged (login_flow, match setting "detect_rewards"): the teammates whose
    # drone marked the victim
    spotters = []
    hook = _STATE.get("detect_reward_hook")
    if hook is not None and team_killer is None and killer != victim and extra("rewards"):
        try:
            spotters = [e for e in (hook(victim, killer) or ()) if e not in helpers]   # (a helper's row goes already)
        except Exception:
            spotters = []
    spotters = debuffers + [e for e in spotters if e not in debuffers]
    # The scoreboard (0x1402F15C0) shows Score = +0xCB8 (ContributionPoint),
    # Kills = +0xC7A, Deaths = +0xC7C, Assists = +0xC7E (all set by
    # KillPlayer). ContributionPoint also goes after the kill so the row is
    # refreshed with the new counts.
    # Official order before the KillPlayer (194 TDM replays): DronePacket d2
    # + ContributionPoint for the killer, the same for the victim, then
    # ExecuteSkill c3 with the victim's id and no skills (their skills end
    # with the life; the respawn sends them again).
    before = contribution(killer)
    # what the kill hooks need about the victim (achievements: Please Calm
    # Down = "Kill the top ranked enemy", the robot ones), read by
    # login_flow._kill_progress in this same call
    facts = (_STATE.pop("kind_facts", None) or {}) if killer != victim else {}
    _STATE["kill_ctx"] = {"victim": victim, "killer": killer, "king": king, "headshot": headshot,
                          "revenge": bool(facts.get("revenge")), "shutdown": bool(facts.get("shutdown"))}
    if extra("rewards") and killer != victim:
        points = KIND_POINTS.get(kind & 0x7FFF, KILL_REWARD_POINTS)
        if drone and (kind & 0x7FFF) in COMBO_KINDS:
            points = DRONE_KILL_POINTS       # a drone's base 50 stays through its combos
        points = int(round(points * point_rate() * live_points(killer)))
        _reward(killer, kind, weapon, points)
        combo = facts.get("combo")
        if combo is not None and (kind & 0x7FFF) in NO_HEADSHOT_KINDS and _STATE.get("combo_reward_too"):
            # Nov 22, a player's report. The game's reward script
            # (reward_trigger.lua) lets a shutdown, king slayer or revenge take a chain kill's place, so
            # a Quadra Kill on a player with a 4 streak showed only the +150. "reward_combo_too" (a
            # trial): the chain's own popup too, after the first one's display time, with no points.
            hook = _STATE.get("combo_reward_hook")
            if hook is not None:
                try:
                    hook(killer, combo | (0x8000 if headshot else 0), weapon)
                except Exception:
                    pass
    elif killer != victim:
        _progress_kill(killer, kind, weapon)    # mission progress without the reward popups
    if extra("respawn"):
        before = (drone_packet(killer) + contribution(killer)
                  + (drone_packet(victim) + contribution(victim) + skills_off(victim)
                     if victim != killer else skills_off(victim)))
    # a mode's own scoring (GunGame: points, its 3e and the next gun before
    # the KillPlayer, whose kill bytes are the points)
    scored = []
    hook = _STATE.get("kill_score_hook")
    if hook is not None:
        try:
            r = hook(victim, killer, weapon)
        except Exception:
            r = None
        if r is not None:
            ks["kills"], vs["kills"], scored = r[0], r[1], list(r[2])
    if team_killer is not None:
        # the feed names the team killer (their kill count unchanged), a
        # plain kill, no team point
        feed = kill(victim, team_killer, weapon, obj=obj, killer_kills=ks["kills"], victim_kills=vs["kills"],
                    assists=[_pid(a) for a in helpers], kind=KILL_PLAIN, killer2=via, team_point=0,
                    flags=kill_flags(weapon, via))
    else:
        feed = kill(victim, killer, weapon, obj=obj, killer_kills=ks["kills"], victim_kills=vs["kills"],
                    assists=[_pid(a) for a in helpers], kind=kind, killer2=via,
                    team_point=0 if killer == victim else _team_point(killer),
                    flags=kill_flags(weapon, via), combo=0 if killer == victim else int(facts.get("chain") or 1))
    # the victim leaves a Secure Point zone before its KillPlayer, as
    # official (login_flow -> scp.leave_now)
    zone = []
    hook = _STATE.get("zone_death_hook")
    if hook is not None:
        try:
            zone = list(hook(victim) or [])
        except Exception:
            zone = []
    return (zone + before + scored
            + [feed]
            + contribution(killer) + contribution(victim)
            + [m for a in helpers for m in contribution(a)]
            + [m for e in spotters for m in contribution(e)]
            + (kill_drop(victim, killer) if _killer_drops(killer) else [])
            + weapon_drop(victim) + _death_hooks(victim, killer))


# KillPlayer's u32 after the team point: how the kill was made (official,
# 134,612 kills in the replays): 0x8 an explosion (grenades, mines, barrels
# with weapon 0xffff, flash, fire; 8,502), 0x20 by a drone (0x28 its
# explosive, 3,398), 0x400 a thrown knife or arrow (720), 0x40 the world
# (killer 0). Bullets and melee: 0, with bits 0x2 / 0x4 / 0x80 whose meaning
# isn't known. Ours sent 0 for every kill, and a barrel kill (weapon 0xffff)
# showed a blank between the names in the kill feed (Oct 28).
KILL_FLAG_EXPLOSION, KILL_FLAG_DRONE, KILL_FLAG_THROWN = 0x8, 0x20, 0x400
EXPLOSION_TYPES = ("explosive", "flash", "fire", "stun", "gas", "emp")


def kill_flags(weapon: int, via: int | None = None) -> int:
    typ = (GUNS.get(weapon) or {}).get("type")
    flags = 0
    if via is not None or weapon >= 9000 and weapon != 0xFFFF:
        flags |= KILL_FLAG_DRONE
    if weapon == 0xFFFF or typ in EXPLOSION_TYPES:
        flags |= KILL_FLAG_EXPLOSION
    elif typ in THROWN_TYPES:
        flags |= KILL_FLAG_THROWN
    # a gun named for a blast it set off (login_flow.barrel_blast, which
    # sets this with the lock held for the blast's kills)
    flags |= int(_STATE.get("kill_flags_extra") or 0)
    # "kill_flags_test" (match settings; the test server): bits added to every
    # bullet or melee kill, to see what the game's kill feed draws for the
    # official bits whose meaning isn't known (0x2: 23% of official rifle
    # kills, 0x4: 1.4%, 0x80: 6% of melee kills; Nov 10, a player)
    if not flags and str(typ or "").startswith("bullet") and weapon < 9000 and _wallbang_now():
        flags |= KILL_FLAG_WALLBANG
    if not flags:
        flags |= int(_STATE.get("kill_flags_test") or 0)
    return flags


# The wallbang icon: KillPlayer flag 0x4 on a bullet kill whose
# line went through the map. The killing hit's report (C 90) is held for the
# thread handling it (set_kill_hit, login_flow's 0x90), and the check
# (login_flow's "wallbang_hook": walls.py) runs once, only when the hit kills.
KILL_FLAG_WALLBANG = 0x4
_TL = threading.local()


def set_kill_hit(hit) -> None:
    _TL.hit = hit
    _TL.wb = None


# Armor-Piercing bullets (attach_info 102 "AP": ValueAdd_Weapon PenetrationPower +20; Dec 1, the owner): through a wall the gun keeps 20 points more of its damage
# (AK-12 40% -> 60%). Ours left them out. attachment index -> penetration points added.
ATTACH_PENETRATION = {102: 20.0}


def attach_penetration(attachments) -> float:
    return float(sum(ATTACH_PENETRATION.get(int(a), 0.0) for a in set(attachments or ())))


def shooter_penetration(entity, weapon: int) -> float:
    """The penetration points a real player's attachments add on this gun (_STATE["attach_pen_hook"])."""
    hook = _STATE.get("attach_pen_hook")
    if hook is None or entity is None:
        return 0.0
    try:
        return float(hook(entity, int(weapon)) or 0.0)
    except Exception:
        return 0.0


def wallbang_factor(weapon: int, bonus: float = 0.0) -> float:
    """Nov 2x:
    a bullet whose line went through the map (the same check as the wallbang icon, walls.py) keeps the gun's
    gun_info.xml penetrationpower in % of its damage (AK-12 40, HK417 60, CF-X50 80, M1911 25, MP9 20). Match setting
    "wallbang_damage". Call it before taking the bots' lock (the wall check reads the mesh)."""
    if not _STATE.get("wallbang_damage"):
        return 1.0
    g = GUNS.get(int(weapon)) or {}
    if not str(g.get("type") or "").startswith("bullet") or g.get("penetration") is None:
        return 1.0
    if not _wallbang_now():
        return 1.0
    return max(0.0, min(1.0, (float(g["penetration"]) + float(bonus or 0.0)) / 100.0))


def _wallbang_now() -> bool:
    hit = getattr(_TL, "hit", None)
    if hit is None:
        return False
    if getattr(_TL, "wb", None) is None:
        hook = _STATE.get("wallbang_hook")
        try:
            _TL.wb = bool(hook(hit)) if hook is not None else False
        except Exception:
            _TL.wb = False
    return _TL.wb


def _team_point(killer: int | None = None) -> int:
    """1 when kills are team points in the running mode (login_flow's
    team_point_hook: not in Secure Point, Capture the Flag or GunGame);
    2 with the killer's Score Booster (official: 38 of 38, live_items.py)."""
    points = int(live_points(killer)) if killer is not None else 1
    goal = _STATE.get("team_goal")
    if goal and max(_STATE.get("score", {}).values(), default=0) >= goal:
        return 0        # decided (_add_team_point counts it for nobody): the games don't count it either
    hook = _STATE.get("team_point_hook")
    if hook is None:
        return points
    try:
        return points if hook() else 0
    except Exception:
        return points


def _killer_drops(killer: int) -> bool:
    """A kill leaves a magazine drop only if the killer has the Ammo Supply
    perk (login_flow.drops_magazines; official: 273 drops from 272 perk-92
    kills, none from 2,952 kills without it)."""
    hook = _STATE.get("drop_perk_hook")
    if hook is None:
        return True
    try:
        return bool(hook(killer))
    except Exception:
        return True


def _death_hooks(victim: int, killer: int) -> list[bytes]:
    """Mode rules that react to a death (Capture the Flag: the carrier drops
    the flag). Registered by login_flow in _STATE["death_hooks"]."""
    out = []
    for fn in list(_STATE.get("death_hooks", {}).values()):
        try:
            out += fn(victim, killer)
        except Exception:
            pass
    return out


# ---------------------------------------------------------------------------
# Kill drops (official replays 28, 53): every kill leaves a magazine supply
# (item 7025 "ammo_1", give_type ammo_full, drop_pattern magazine_supply,
# pickup by touch) where the victim died:
#   b1 06 u16 7025 u16 7025 u64 0 u32 object <12 bytes: 3 x i16 position,
#   3 x i16> 81 da 81 da ff 7f u32 victim 10 x 00 u32 2 u32 5 u16 0 u32 killer
# Touching it sends b3 <u32 object>; the server answers everyone with
# b4 <u32 picker> <u32 object> (PickupFieldObject). Not picked up, it is
# removed after 30 s with b8 <u32 object> 06 00000000.
DROP_ITEM = 7025
DROP_SECONDS = 30.0
DROPS = True
_DROPS = _STATE.setdefault("drops", {})        # object -> victim
_DROP_ITEMS = _STATE.setdefault("drop_items", {})   # object -> item index of a placed item (place_item)
_DROP_MSGS = _STATE.setdefault("drop_msgs", {})     # object -> the message that laid it (login_flow._show_magazines)


def _laid(obj: int, msg: bytes) -> bytes:
    if len(_DROP_MSGS) > 1000:
        for k in [k for k in list(_DROP_MSGS) if k not in _DROPS]:
            _DROP_MSGS.pop(k, None)
    _DROP_MSGS[obj] = msg
    return msg


# A bot that dies in the air left its gun hanging where it died (Dec 17; the gun part). With "drop_floor_snap" on, a dead bot's drop lands on
# the floor found under it (looking down at most DROP_SNAP_DEPTH cm) when it is more than DROP_SNAP_MIN
# cm above it. Players' drops are left alone (the client sends where they are). Default off.
DROP_SNAP_MIN = 50.0
DROP_SNAP_DEPTH = 1500.0


def _drop_floor(pos, bot=None):
    """The floor under a dead bot's gun, the moving parts' as they stand now (_audit_floor: Oceanfront's ship, Tower's
    centre, Cruise's bar, Ironwork's press); a bot on a lift or a path point that rides with one keeps its spot (Dec
    22: the map's grid alone is the still level, so a gun dropped on the ship's deck or on a raised lift went through
    it to the ground below, which kept this setting off the main servers)."""
    if not _STATE.get("drop_floor_snap") or pos is None:
        return pos
    g = _STATE.get("sight3d")
    if g is None or (bot or {}).get("elev"):
        return pos
    x, y, z = pos[0], pos[1], pos[2]
    try:
        f = _audit_floor(g, _movers(), x, y, z)
        if f is None or not DROP_SNAP_MIN < y - f <= DROP_SNAP_DEPTH:
            return pos
        moving = _audit_moving_points() + _audit_lift_points(time.monotonic())
        if any(math.hypot(x - n[0], z - n[2]) <= AUDIT_MOVING_CM and abs(y - n[1]) <= DROP_SNAP_DEPTH for n in moving):
            return pos
    except Exception:
        return pos
    return type(pos)((x, f, z)) if isinstance(pos, (tuple, list)) else (x, f, z)


def _drop_pos(entity: int):
    b = _STATE["bots"].get(entity)
    if b is not None and b.get("pos") is not None:
        return _drop_floor(b["pos"], b)
    p = _PLAYERS.get(entity)
    if p is not None and p.get("pos") is not None:
        return p["pos"]
    return None


def _drop_rot(entity: int) -> tuple[int, int]:
    """(pitch, yaw) as i16 for a dropped gun: the official drop carried the
    victim's own (16,413 drops: position and the pitch / yaw of the
    victim's last state, roll 0); ours lay at 0, 0, 0."""
    def s16(v) -> int:
        v = int(v or 0) & 0xFFFF
        return v - 0x10000 if v >= 0x8000 else v
    b = _STATE["bots"].get(entity)
    if b is not None:
        return 0, s16(b.get("yaw"))
    p = _PLAYERS.get(entity) or {}
    return s16(p.get("pitch")), s16(p.get("yaw"))


# The server's own drops for bots, logged (Dec 17; no path found that sends one, and the event log had nothing to show what went down). One "bot_drop"
# event per drop the server makes for a dead bot: the gun and item (or the magazine supply's 7025), the slot it held,
# and why ("drop": death, given, ammo). login_flow sets the hook (match setting "bot_drop_log", on by default).
def _note_bot_drop(victim: int, entry, kind: str, **kw) -> None:
    hook = _STATE.get("bot_drop_hook")
    if hook is None or not is_bot(victim):
        return
    try:
        gun = struct.unpack_from("<H", entry, 0)[0] if entry and len(entry) >= 2 else None
        item = struct.unpack_from("<H", entry, 2)[0] if entry and len(entry) >= 4 else None
        b = _STATE["bots"].get(victim) or {}
        hook(bot=int(victim), drop=kind, gun=gun, item=item, held=int(b.get("hold_slot", 0) or 0),
             class_gun=b.get("gun"), **kw)
    except Exception:
        pass


def kill_drop(victim: int, killer: int, pos=None) -> list[bytes]:
    pos = _drop_pos(victim) if pos is None else pos
    send = _STATE.get("drop_broadcast")
    if not DROPS or pos is None:
        return []
    skip = _STATE.get("kill_drop_skip_hook")      # login_flow: a cyborg's death (melee only)
    try:
        if skip is not None and skip(victim):
            return []
    except Exception:
        pass
    with _STATE["lock"]:
        obj = next_id()
        _DROPS[obj] = victim
        _DROP_ITEMS.pop(obj, None)            # a magazine, whatever had this number before
    msg = _laid(obj, b"\xb1\x06" + struct.pack("<HHQI", DROP_ITEM, DROP_ITEM, 0, obj)
                + struct.pack("<3h3h", *(_i16(v) for v in pos), 0, 0, 0)
                + bytes.fromhex("81da81daff7f") + struct.pack("<I", victim) + bytes(10)
                + struct.pack("<IIHI", 2, 5, 0, killer))

    def expire(obj=obj):
        if _DROPS.pop(obj, None) is not None and send is not None:
            send([b"\xb8" + struct.pack("<IBI", obj, 6, 0)])
    with _STATE["lock"]:
        _STATE["timers"].append((time.monotonic() + DROP_SECONDS, expire))
    _note_bot_drop(victim, struct.pack("<HH", DROP_ITEM, DROP_ITEM), "ammo", obj=int(obj))
    return [msg]


# Weapon drops (Oct 22). Official
# replays 14, 36, 67, 87: the dead player's primary lies where they died,
#   b1 00 <weapon entry> u32 object, 3 x i16 position, 3 x i16 rotation,
#   ff7f 0000 ff7f, u32 owner, 10 x 00, u32 2, u32 ffffffff, 6 x 00
# (weapon entry as in a loadout block: u16 gun, u16 item, u64 uid, u8 1 and
# five part refs). Picking it up (b3 <object>) gives the picker that gun:
#   b5 u32 picker, u8 0 (primary slot), <weapon entry>, u16 magazine,
#   u16 reserve      then b4 u32 picker, u32 object.
WEAPON_DROPS = True
WEAPON_DROP_AMMO = (30, 90)
_WEAPON_DROPS = _STATE.setdefault("weapon_drops", {})   # object -> weapon entry
_DROP_AMMO = _STATE.setdefault("weapon_drop_ammo", {})  # object -> (magazine, reserve) it was dropped with
_DROP_POS = _STATE.setdefault("weapon_drop_pos", {})    # object -> where it lies (loot_gun_near)
_PICKED = _STATE.setdefault("picked_guns", {})          # entity -> (time, gun, uid, (mag, reserve), entry)
_PICKED_SIDE = _STATE.setdefault("picked_sidearms", {})  # the same, for a sidearm picked up into slot 1
# Sidearms go into the sidearm slot (Nov 15, Cyborg): PickupWeapon b5's u8 after the picker is the slot
# (12 for the shield's handgun), and ours was always 0. The weapons whose
# item_list rows have itemslot 1 (pistols, shotguns, the M320, crossbow,
# EMP launchers...): b5 slot 1, and the picker's primary stays in hand and
# on them (no swap drop: their own sidearm is replaced, as the game does).
# _STATE "pickup_sidearm_slot" (match_settings) false = slot 0 as before.
SIDEARM_GUNS = frozenset({180, 181, 182, 183, 184, 185, 186, 187, 189, 190, 191, 192, 193, 194, 195, 198,
                          202, 205, 206, 207, 213, 242, 244})

# A dropped gun keeps the rounds it had. Official, 8,576 primary pickups in
# the replays: the b5 carried what was left in it when it went down (P90
# 43/100, 34/76, AK 12/70, 26/68: magazine and reserve both), and a full gun
# only when it hadn't been fired. Ours gave every pickup a full magazine and
# reserve (Nov 5).
# Picking a gun up throws the picker's own primary down: official, 7,985 of
# the 8,576 had the picker's b1 00 (owner = the picker, same layout as a
# death drop) in the same moment, before the b5, and the picker's game
# reported that gun's fall (84 object entries, 107 of 107 own swaps). Ours
# kept no such drop, so the gun the player held was gone (a player). "pickup_swap": false in match_settings.json turns it off.
PICKUP_SWAP = True


def bot_capacity(entity: int, gun: int) -> tuple[int, int]:
    """(magazine, max ammo) of the gun a bot fires: the gun's own, or with
    "bot_ext_mags" the magazine attachment on its weapon in the bot's
    loadout counted (login_flow's bot_cap_hook, gun_capacity). Nov 21, a player's report: a bot's magazine was the
    gun_info one whatever sat on its gun."""
    g = GUNS.get(gun) or {}
    cap, total = int(g.get("mag") or 0), int(g.get("max_ammo") or 0)
    hook = _STATE.get("bot_cap_hook")
    if hook is not None and _STATE.get("bot_ext_mags"):
        try:
            got = hook(entity, gun)
        except Exception:
            got = None
        if got and int(got[0]) > 0:
            cap, total = int(got[0]), max(int(got[1]), int(got[0]))
    return cap, total


def _ammo_now(entity: int, entry: bytes):
    """(magazine, reserve) the primary in `entry` has now in an entity's
    hands, or None when it isn't known (a full gun)."""
    if len(entry) < 2:
        return None
    gun = struct.unpack_from("<H", entry, 0)[0]
    hook = _STATE.get("drop_ammo_hook")        # players: login_flow's ammo tracking
    if hook is not None:
        try:
            got = hook(entity)
        except Exception:
            got = None
        if got is not None and int(got[0]) == gun:
            return max(0, int(got[1])), max(0, int(got[2]))
    b = _STATE["bots"].get(entity)
    if b is not None:
        if b.get("mag") is None or int(bot_profile(b, entity).get("weapon", -1)) != gun:
            return None
        cap, total = bot_capacity(entity, gun)
        res = b.get("reserve")
        return max(0, int(b["mag"])), max(0, int(total - cap if res is None else res))
    picked = picked_gun(entity)
    if picked is not None and picked[0] == gun:
        return tuple(int(v) for v in picked[2])
    return None


# Items that aren't guns never go down as a gun (Nov 21, the test server
# one server, a TDM on Titan, their
# picture: "F - Swap to [ Syringe ]" on the floor). A death or swap drop
# whose entry was a syringe, stimpack, health grenade or any other throwable
# or gadget lay there as a pickup. Now nothing drops for those (logged as
# drop_not_a_gun with the path, to find which one carried it).
# "drop_items_as_guns" (match settings, via _STATE): true = as before.
# Nov 28, a player (Rust, TDM), again: the Stimpack / Syringe variants 300-303 of
# gun_info were missing from the list (a bot's secondary slot from a recorded loadout, drawn on an empty
# magazine: bots_secondary_on_empty, then dropped as the held weapon: drop_held_secondary). Now also any
# gun_info entry named as a healing item or gadget, and every knife, mace, shield and flag.
_NOT_A_GUN_NAMES = ("STIMPACK", "SYRINGE", "HEALTH_GRENADE", "PORTABLE_RADAR", "PORTABLE_JAMMER")
# (Dec 22) that Nov 28 list took the
# Ballistic Shield too, but the official server did drop it (picked up in 4 recordings, pickup_weapon): it lies again.
_NOT_A_GUN_TYPES = ("melee", "mace", "gas", "flash", "stun", "fire", "throwknife")
NOT_A_GUN_DROPS = frozenset((211, 212, 216, 217, 220, 221, 222, 223, 224, 225, 226, 227, 228, 229, 230, 231, 232,
                             233, 234, 235, 236, 237, 247, 248, 252, 253, 254, 300, 301, 302, 303)
                            + tuple(k for k, g in GUNS.items()
                                    if str(g.get("name", "")).upper() in _NOT_A_GUN_NAMES
                                    or str(g.get("type", "")) in _NOT_A_GUN_TYPES))


# A crossbow never lies on the ground as a gun (Dec 18, Secure
# Point). The official
# server dropped a dead player's primary only (no sidearm in 881 kill drops), so the game never met a crossbow lying
# as a gun. Ours does since Nov 21: the sidearm in hand goes down at a death ("drop_held_secondary") and a picked-up
# sidearm throws the picker's own down ("pickup_swap_sidearm"), both on every server now. The game takes the
# crossbow's field objects without F, as it takes its own bolts (its pickup sender 0x1400F6D00 needs the wp_pick key
# unless the object's pick value is 5 or its weapon's type byte allows it; the official server answered 14 of 14
# bolt pickups with PickupOwnItem b2 194), so walking over a dropped crossbow sent GetFieldObject b3 at once: our
# pickup put it in the sidearm slot in hand and threw the player's own crossbow down where they stood, again and
# again while they stood on it. Now a crossbow that isn't loot (item 0xffff) doesn't go down: at a death with it in
# hand the primary drops (as official), and a swap drops nothing for it. Match setting "crossbow_drops": true = as
# before.
CROSSBOW_GUNS = frozenset((194, 201))          # CROSSBOW, CROSSBOW_M


# A dropped rocket launcher never lies on the ground (Dec 22, a picture of a rocket beside a body in Rocket Battle). The
# game draws it as its round, engine glow and all, and takes it for one in flight: the match's log has 122 launchers
# (249) dropped by the dead, 106 of them reported by the player's game as hitting something, every frame while they lay
# there (536,000 messages in 5 minutes). The EMP Launcher (198, 200) is the same gun in the game's data but for its
# numbers. In the modes with loot on the map (Battle Royale, Team Battle Royale, Cyborg) the loot's EMP Launcher stays.
# "launcher_drops": true = as before. (The M320 and EMP MSGL still drop: login_flow notes it should a game report one.)
ROUND_LOOK_GUNS = frozenset((198, 200, 249))
ROCKET_BATTLE_GUN = 249
MAP_LOOT_MODES = (45, 49, 54)


def lies_as_round(entry: bytes) -> bool:
    if not entry or len(entry) < 2 or _STATE.get("launcher_drops"):
        return False
    gun = struct.unpack_from("<H", entry, 0)[0]
    return gun == ROCKET_BATTLE_GUN or (gun in ROUND_LOOK_GUNS and _STATE.get("role_mode") not in MAP_LOOT_MODES)


def _crossbow_drop(entry: bytes) -> bool:
    """A non-loot crossbow entry that must not lie on the ground (see above)."""
    if _STATE.get("crossbow_drops") or not entry or len(entry) < 4:
        return False
    gun, item = struct.unpack_from("<HH", entry, 0)
    return gun in CROSSBOW_GUNS and item != 0xFFFF


def not_a_gun_drop(entry: bytes, path: str = "") -> bool:
    """True when a drop entry's weapon isn't a gun (NOT_A_GUN_DROPS)."""
    if _STATE.get("drop_items_as_guns") or len(entry) < 2:
        return False
    gun = struct.unpack_from("<H", entry, 0)[0]
    if gun not in NOT_A_GUN_DROPS:
        return False
    hook = _STATE.get("drop_log_hook")
    if hook is not None:
        try:
            hook(gun=int(gun), path=path)
        except Exception:
            pass
    return True


def weapon_drop(victim: int, pos=None, entry=None, ammo=None) -> list[bytes]:
    """A character's gun going down where it stands (a death, a swap): its
    picked-up or loadout primary, or `entry` (with `ammo`) as given."""
    hook = _STATE.get("weapon_entry_hook")
    pos = _drop_pos(victim) if pos is None else pos
    given = entry is not None
    if not WEAPON_DROPS or (hook is None and not given) or pos is None or _STATE.get("no_weapon_drops"):
        return []
    if not given:
        # (Dec 16, Mart CTF, their videos 2 and 4: the flag's pick-up bar broke off where the flag lay on the dead
        # carrier's body or gun; in 1 and 3, with nothing under it, the bar filled) a bot that dies carrying a flag
        # drops no gun, so nothing lies on the flag to take its touch. Match setting "ctf_carrier_no_gun": false = as
        # before.
        carrier = _STATE.get("flag_carrier_hook")
        try:
            # A player who dies with the flag still put their gun down on it (their body and gun, the last case of that
            # report). Match setting "ctf_player_carrier_no_gun" (off): their gun stays out too, only while they have the flag.
            gunless = _STATE.get("ctf_carrier_no_gun" if is_bot(victim) else "ctf_player_carrier_no_gun", is_bot(victim))
            if carrier is not None and gunless and carrier(victim):
                return []
        except Exception:
            pass
        try:
            entry = _picked_entry(victim) or hook(victim)
        except Exception:
            entry = None
    if not entry:
        return []
    if not_a_gun_drop(entry, "death" if not given else "given"):
        return []
    if lies_as_round(entry):
        return []
    if _crossbow_drop(entry):
        return []               # never a crossbow on the ground: the game takes it on contact
    if (not given or room_ban_strict()) and len(entry) >= 2 and _STATE.get("room_ban_no_drops", True):
        try:
            if room_banned(struct.unpack_from("<H", entry, 0)[0]):
                # Dec 16, a player ("Melee only" custom room): a report. A gun whose type the
                # room set Unused never lies on the ground. Match setting "room_ban_no_drops": false = as before.
                return []
        except Exception:
            pass
    if (_STATE.get("no_vehicle_gun_drops") and len(entry) >= 2
            and struct.unpack_from("<H", entry, 0)[0] >= VEHICLE_GUN_MIN):
        # a drone's or a walker's own gun (Nov 19, the test server Resource
        # Takeover): the Takeover Reaper's Microgun 9101 lay on the ground as a
        # pickup no player can fire. Nothing drops for it.
        return []
    if not given:
        try:
            ammo = _ammo_now(victim, entry)
        except Exception:
            ammo = None
    if (is_bot(victim) and len(entry) >= 4 and struct.unpack_from("<H", entry, 2)[0] == 0xFFFF
            and _STATE.get("loot_death_ownerless", True)):
        # Nov 28, a player, Battle Royale Solo: a report. A dead bot's loot gun
        # (item 0xffff: one it picked up) went down with the bot as its owner, the drop that crashed the picker's
        # game on Nov 15 (swap_drop); ownerless, as the loot itself lies, it never did. match_settings
        # "loot_death_ownerless": false = as before.
        _pitch, yaw = _drop_rot(victim)
        _note_bot_drop(victim, entry, "given" if given else "death", loot=True)
        msg = lay_weapon(entry, (pos[0], pos[1] + 5, pos[2]), ammo=ammo, yaw=yaw)
        if _STATE.get("role_mode") not in MAP_LOOT_MODES:
            # (Dec 22) a mode's own gun, not loot: gone after DROP_SECONDS like any other; it lay there all match
            obj, send = struct.unpack_from("<I", msg, 2 + len(_ground_entry(entry)))[0], _STATE.get("drop_broadcast")

            def gone(obj=obj):
                _DROP_AMMO.pop(obj, None)
                _DROP_POS.pop(obj, None)
                if _WEAPON_DROPS.pop(obj, None) is not None and send is not None:
                    send([b"\xb8" + struct.pack("<IBI", obj, 0, 0)])
            with _STATE["lock"]:
                _STATE["timers"].append((time.monotonic() + DROP_SECONDS, gone))
        return [msg]
    send = _STATE.get("drop_broadcast")
    with _STATE["lock"]:
        obj = next_id()
        _WEAPON_DROPS[obj] = entry
        _DROP_POS[obj] = (float(pos[0]), float(pos[1]), float(pos[2]))
        if ammo is not None:
            _DROP_AMMO[obj] = ammo
    pitch, yaw = _drop_rot(victim)
    msg = (b"\xb1\x00" + _ground_entry(entry) + struct.pack("<I", obj)
           + struct.pack("<3h3h", *(_i16(v) for v in pos), pitch, yaw, 0)
           + bytes.fromhex("ff7f0000ff7f") + struct.pack("<I", victim) + bytes(10)
           + struct.pack("<Ii", 2, -1) + bytes(6))

    def expire(obj=obj):
        _DROP_AMMO.pop(obj, None)
        _DROP_POS.pop(obj, None)
        if _WEAPON_DROPS.pop(obj, None) is not None and send is not None:
            send([b"\xb8" + struct.pack("<IBI", obj, 0, 0)])
    now = time.monotonic()
    with _STATE["lock"]:
        _STATE["timers"].append((now + DROP_SECONDS, expire))
        if is_bot(victim) and send is not None:
            # A player's own game throws their gun down and reports where it
            # goes (84 object entries -> CE to everyone: official, 866 drops,
            # from the hands up and back down to the victim's feet in ~1.5 s).
            # A bot has no game to do it: its gun hung in the air where the
            # hands were (Oct 24). The server lays it on the ground.
            rest = (pos[0], pos[1] + 2, pos[2])
            rot = (yaw & 0xFFFF, 0, 0x4000)          # on its side, as they came to rest
            for delay in DROP_SETTLE:
                def settle(obj=obj):
                    if obj in _WEAPON_DROPS:
                        send([drop_rest_msg(obj, rest, rot)])
                _STATE["timers"].append((now + delay, settle))
    _note_bot_drop(victim, entry, "given" if given else "death", obj=int(obj))
    return [msg]


DROP_SETTLE = (0.15, 0.6, 1.5)      # s after the drop: where a bot's gun lies
VEHICLE_GUN_MIN = 9000              # gun_info 9000+: drones' and walkers' guns (DART 9100, Microgun 9101...)


def swap_drop(entity: int) -> list[bytes]:
    """The picker's own primary going down for the gun they pick up
    (PICKUP_SWAP). A gun of the map's loot (item 0xffff: Battle Royale,
    Cyborg) is laid where the picker stands with no owner, as the loot
    itself lies (place_weapon), and keeps its rounds. Nov 15, a player (the test
    server, Battle Royale, Downtown): their game closed right after the drop of their old
    loot gun with them, alive, as its owner (b1 00 ... owner = the picker),
    while ownerless loot and death drops of loot guns never did. Any other
    gun goes down as before (weapon_drop: the official swap, owner = the
    picker). "swap_loot_ownerless": false = weapon_drop for every gun."""
    if not _STATE.get("swap_loot_ownerless", True):
        return weapon_drop(entity)
    hook = _STATE.get("weapon_entry_hook")
    pos = _drop_pos(entity)
    if not WEAPON_DROPS or hook is None or pos is None or _STATE.get("no_weapon_drops"):
        return []
    try:
        entry = _picked_entry(entity) or hook(entity)
    except Exception:
        entry = None
    if not entry or len(entry) < 4 or struct.unpack_from("<H", entry, 2)[0] != 0xFFFF:
        return weapon_drop(entity)
    if lies_as_round(entry):
        return []
    try:
        ammo = _ammo_now(entity, entry)
    except Exception:
        ammo = None
    _pitch, yaw = _drop_rot(entity)
    return [lay_weapon(entry, (pos[0], pos[1] + 5, pos[2]), ammo=ammo, yaw=yaw)]


def swap_drop_sidearm(entity: int) -> list[bytes]:
    """swap_drop for the sidearm slot: picking up a sidearm (SIDEARM_GUNS,
    "pickup_sidearm_slot") throws the picker's own sidearm down - the one
    picked up this life, else their loadout's (login_flow's
    "sidearm_entry_hook") - with the rounds it has now ("sidearm_ammo_hook":
    (gun, magazine, reserve)). Nov 21, a player's report: a
    picked-up sidearm went into slot 1 and the one there was simply gone.
    A loot sidearm (item 0xffff) lies with no owner, as swap_drop's; "pickup_swap_sidearm" (default off)."""
    pos = _drop_pos(entity)
    if not WEAPON_DROPS or pos is None or _STATE.get("no_weapon_drops"):
        return []
    entry, ammo = None, None
    got = _PICKED_SIDE.get(entity)
    if got is not None and got[0] >= (_PLAYERS.get(entity) or {}).get("spawned_at", 0.0):
        entry, ammo = got[4], tuple(int(v) for v in got[3])
    else:
        hook = _STATE.get("sidearm_entry_hook")
        if hook is not None:
            try:
                entry = hook(entity)
            except Exception:
                entry = None
    if not entry or len(entry) < 4 or not_a_gun_drop(entry, "sidearm") or lies_as_round(entry):
        return []
    gun = struct.unpack_from("<H", entry, 0)[0]
    ah = _STATE.get("sidearm_ammo_hook")
    if ah is not None:
        try:
            now = ah(entity)
        except Exception:
            now = None
        if now is not None and int(now[0]) == gun:
            ammo = (max(0, int(now[1])), max(0, int(now[2])))
    if struct.unpack_from("<H", entry, 2)[0] == 0xFFFF and _STATE.get("swap_loot_ownerless", True):
        _pitch, yaw = _drop_rot(entity)
        return [lay_weapon(entry, (pos[0], pos[1] + 5, pos[2]), ammo=ammo, yaw=yaw)]
    return weapon_drop(entity, entry=entry, ammo=ammo)


def loot_entry(gun: int) -> bytes:
    """A weapon entry for a gun nobody owned: the gun, its plain item (the
    shop's base skin, "loot_item_hook") or 0xffff, uid 0, parts flag 1 and
    five empty part refs.

    Nov 15, a player (the test server, Battle Royale, twice: Downtown): each time their game closed right after swapping away a picked-up
    loot gun (item 0xffff), whether its drop had them as owner or nobody,
    while putting a sight on one (the same gun given again) never did. The
    official loot guns carried their real item (2021 Cyborg: gun 123 item
    120, gun 124 item 121, gun 193 item 2010...), and so does every gun a
    player can drop in the other modes. "loot_real_items": false = 0xffff."""
    item = 0xFFFF
    hook = _STATE.get("loot_item_hook")
    if hook is not None and _STATE.get("loot_real_items", True):
        try:
            item = int(hook(int(gun)) or 0xFFFF) & 0xFFFF
        except Exception:
            item = 0xFFFF
    return struct.pack("<HHQB", int(gun), item, 0, 1) + b"\xff\xff" * 5


def place_weapon(gun: int, pos, ammo=None, yaw: int = 0) -> bytes:
    """A gun lying on the map for the round (Battle Royale's loot): the
    death drop's AddFieldObject b1 00 with no owner, kept until picked up
    (pickup_weapon gives it with `ammo`: (magazine, reserve), or full)."""
    return lay_weapon(loot_entry(gun), pos, ammo=ammo, yaw=yaw)


# Loose attachments beside a body (Dec 22). The official server never let a sidearm fall (118 recordings: rifles and the
# shield only), so the game has only ever had to draw rifles there with their parts on; ours drop pistols with sights and
# silencers since Nov 21 ("drop_held_secondary") and with every bot's own build since Dec 17 ("bot_pistols"). Match
# setting "sidearm_drop_bare" (off): a sidearm on the ground is shown without its attachments; whoever takes it gets them.
# Two sight pieces lying alone beside a dropped SPAS-12, no gun under them (Dec 22). A gun without any part went out as
# "has parts" (1) and five empty places. The pieces are the game's standard rear and front sight (attach_info 0 and 1),
# at the spot the gun was dropped: it seems to fill the empty places with them, also on a gun with no rail. The official
# server wrote 0 and no places: 636 bare guns dropped (none of its 15,668 with parts had all five empty) and all 141
# bare guns picked up (b5), also when the owner's own block said 1. Match setting "bare_gun_entry" (on): false = as before.
def sent_entry(entry: bytes) -> bytes:
    """A weapon entry as a drop (b1) or a pickup (b5) carries it: no parts = 0, without the five empty places."""
    if _STATE.get("bare_gun_entry", True) and entry[12:] == b"\x01" + b"\xff\xff" * 5:
        return entry[:12] + b"\x00"
    return entry


def _ground_entry(entry: bytes) -> bytes:
    if (_STATE.get("sidearm_drop_bare") and len(entry) > 13 and entry[12] == 1
            and struct.unpack_from("<H", entry, 0)[0] in SIDEARM_GUNS):
        entry = entry[:13] + b"\xff\xff" * 5
    return sent_entry(entry)


def lay_weapon(entry: bytes, pos, ammo=None, yaw: int = 0) -> bytes:
    """place_weapon for a weapon entry as it is (a picked-up loot gun with
    the sight mounted on it, swap_drop)."""
    with _STATE["lock"]:
        obj = next_id()
        _WEAPON_DROPS[obj] = entry
        _DROP_POS[obj] = (float(pos[0]), float(pos[1]), float(pos[2]))
        if ammo is not None:
            _DROP_AMMO[obj] = (int(ammo[0]), int(ammo[1]))
    return (b"\xb1\x00" + _ground_entry(entry) + struct.pack("<I", obj)
            + struct.pack("<3h", *(_i16(v) for v in pos)) + struct.pack("<3H", 0, yaw & 0xFFFF, 0x4000)
            + bytes.fromhex("ff7f0000ff7f") + struct.pack("<I", 0) + bytes(10)
            + struct.pack("<Ii", 2, -1) + bytes(6))


def place_supply(pos) -> bytes:
    """A magazine supply lying on the map for the round (kill_drop's message,
    no victim, no expiry; pickup_drop takes it)."""
    with _STATE["lock"]:
        obj = next_id()
        _DROPS[obj] = 0
        _DROP_ITEMS.pop(obj, None)
    return _laid(obj, b"\xb1\x06" + struct.pack("<HHQI", DROP_ITEM, DROP_ITEM, 0, obj)
                 + struct.pack("<3h3h", *(_i16(v) for v in pos), 0, 0, 0)
                 + bytes.fromhex("81da81daff7f") + struct.pack("<I", 0) + bytes(10)
                 + struct.pack("<IIHI", 2, 5, 0, 0))


def place_item(item: int, pos, pick: int = 5) -> bytes:
    """A field item lying on the map for the round (Cyborg's loot: a magazine
    box, a grenade...): place_supply's message with the item's own index;
    the game takes it with GetFieldObject b3 and our b4 (pickup_drop).
    pick: the u32 after the 2 near its end. The official kill drops (TDM,
    FFA, 881) have 5; the official Cyborg round loot (2021, 376 items) had 4
    (a player, Nov 15: Cyborg loot and the bombers' EMP Grenades should need F;
    whether 4 is that: login_flow "loot_pick_kind")."""
    with _STATE["lock"]:
        obj = next_id()
        _DROPS[obj] = 0
        _DROP_ITEMS[obj] = int(item)
    return _laid(obj, b"\xb1\x06" + struct.pack("<HHQI", int(item), int(item), 0, obj)
                 + struct.pack("<3h3h", *(_i16(v) for v in pos), 0, 0, 0)
                 + bytes.fromhex("81da81daff7f") + struct.pack("<I", 0) + bytes(10)
                 + struct.pack("<IIHI", 2, int(pick), 0, 0))


def drop_rest_msg(obj: int, pos, rot) -> bytes:
    """CE object entry for a dropped gun: 10, u32 object, u8 stamp, f32 0,
    3 x i16 position, 3 x u16 rotation, u32 server ms (as the official CE
    entries of falling guns)."""
    return (b"\xce\x10" + struct.pack("<IBf3h3HI", obj, (_now_ms() // 5) & 0xFF, 0.0,
                                      *(_i16(v) for v in pos), *rot, _now_ms()))



def weapon_drop_gun(obj: int):
    """The gun of a dropped weapon lying here (field object obj), or None."""
    with _STATE["lock"]:
        entry = _WEAPON_DROPS.get(obj)
    return struct.unpack_from("<H", entry, 0)[0] if entry and len(entry) >= 2 else None


def pickup_weapon(entity: int, payload: bytes, swap: bool = False) -> list[bytes]:
    """GetFieldObject b3 <object> for a dropped gun: the picker's own primary
    goes down first when `swap` (see PICKUP_SWAP), then b5, b4 and 9c."""
    if len(payload) < 5:
        return []
    obj = struct.unpack_from("<I", payload, 1)[0]
    with _STATE["lock"]:
        entry = _WEAPON_DROPS.get(obj)
        if (entry is not None and len(entry) >= 2 and room_ban_strict() and _STATE.get("room_ban_no_drops", True)
                and room_banned(struct.unpack_from("<H", entry, 0)[0])):
            return []                          # (room_ban_strict) a gun the room set Unused stays where it lies
        entry = _WEAPON_DROPS.pop(obj, None)
        kept = _DROP_AMMO.pop(obj, None)
        _DROP_POS.pop(obj, None)
    if entry is None:
        return []
    side = (struct.unpack_from("<H", entry, 0)[0] in SIDEARM_GUNS and _STATE.get("pickup_sidearm_slot", True))
    # (Nov 21, S&D on Riverside: a picked-up Jackhammer took their MP5's place, not their
    # sidearm's) logged as weapon_pickup: the gun, the slot sent (0 main, 1 sidearm) and whether a swap dropped one
    hook = _STATE.get("pickup_log_hook")
    if hook is not None:
        try:
            hook(entity=int(entity), gun=int(struct.unpack_from("<H", entry, 0)[0]), slot=1 if side else 0,
                 swap=bool(swap), item=int(struct.unpack_from("<H", entry, 2)[0]))
        except Exception:
            pass
    dropped = []
    if swap and not side:
        try:
            dropped = swap_drop(entity)
        except Exception:
            dropped = []
    elif swap and side and _STATE.get("pickup_swap_sidearm"):
        try:
            dropped = swap_drop_sidearm(entity)
        except Exception:
            dropped = []
    # A full gun (never fired, or nothing known): its own magazine and the
    # rest of its max ammo in reserve (official P90 50/100, CheyTac 7/21,
    # PKP 75/150, rifles 30/90). Otherwise what it was dropped with.
    gun = struct.unpack_from("<H", entry, 0)[0]
    uid = struct.unpack_from("<Q", entry, 4)[0] if len(entry) >= 12 else 0
    g = GUNS.get(gun) or {}
    mag, total = int(g.get("mag") or 0), int(g.get("max_ammo") or 0)
    if gun == SHIELD_GUN:
        # the Ballistic Shield: official pickups (16.rep, 35.rep) came with
        # 0/0 in the b5 and the SyncBulletCount naming the shield's handgun
        # (gun 210, uid 0, 7 and 21). Ours sent the shield 30/90 in both, and
        # the picker's handgun was invisible (Oct 31)
        with _STATE["lock"]:
            _PICKED[entity] = (time.monotonic(), gun, uid, (0, 0), entry)
        pg = GUNS.get(SHIELD_PISTOL) or {}
        pmag, ptotal = int(pg.get("mag") or 7), int(pg.get("max_ammo") or 28)
        # The handgun's own b5 first, into weapon slot 12 (the u8 after the
        # entity is the slot): b5 <picker> 0c <gun 210> <item 2017> <uid 0>
        # <0 parts> <7> <reserve>, then the shield's into slot 0 (official,
        # 4 of 4 shield pickups in 96.rep / 97.rep). Without it the picker's
        # game had no handgun to hold: an empty hand behind the shield
        # (Nov 11). "shield_pickup_pistol_b5": false = the shield's only.
        # (Nov 23) login_flow's "shield_pistol_ref_hook" (match_settings
        # "shield_pistol_own_deagle", default off) names the handgun to give: the picker's own Desert Eagle item
        # (skin and all), else the plain one; None = the shield's own handgun 210 as before
        p_gun, p_item, p_uid = SHIELD_PISTOL, SHIELD_PISTOL_ITEM, 0
        hook = _STATE.get("shield_pistol_ref_hook")
        if hook is not None:
            try:
                ref = hook(entity)
            except Exception:
                ref = None
            if ref:
                p_gun, p_item, p_uid = int(ref[0]), int(ref[1]), int(ref[2])
                pg = GUNS.get(p_gun) or pg
                pmag, ptotal = int(pg.get("mag") or 7), int(pg.get("max_ammo") or 28)
        pistol = []
        if _STATE.get("shield_pickup_pistol_b5", True):
            pistol = [b"\xb5" + struct.pack("<IB", entity, SHIELD_PISTOL_SLOT)
                      + struct.pack("<HHQB", p_gun, p_item, p_uid, 0)
                      + struct.pack("<HH", pmag, max(0, ptotal - pmag))]
        return dropped + pistol + [b"\xb5" + struct.pack("<IB", entity, 0) + sent_entry(entry) + struct.pack("<HH", 0, 0),
                                   b"\xb4" + struct.pack("<II", entity, obj),
                                   b"\x9c" + struct.pack("<IQHHH", entity, p_uid, p_gun, pmag,
                                                         max(0, ptotal - pmag))]
    if kept is not None:
        ammo = (max(0, int(kept[0])), max(0, int(kept[1])))
    else:
        ammo = (mag, max(0, total - mag)) if mag > 0 else WEAPON_DROP_AMMO
    with _STATE["lock"]:
        (_PICKED_SIDE if side else _PICKED)[entity] = (time.monotonic(), gun, uid, ammo, entry)
        _STATE.setdefault("picked_slot", {})[entity] = 1 if side else 0
    # then SyncBulletCount 9c with the same counts (official: 17 ms after,
    # 78 of 79 own pickups; without it the picked-up gun had no ammo,
    # Oct 23 a player)
    return dropped + [b"\xb5" + struct.pack("<IB", entity, 1 if side else 0) + sent_entry(entry) + struct.pack("<HH", *ammo),
                      b"\xb4" + struct.pack("<II", entity, obj),
                      b"\x9c" + struct.pack("<IQHHH", entity, uid, gun, *ammo)]


def loot_gun_near(pos, within: float, rise: float = 300.0, exclude=()):
    """(object, position, distance) of the nearest gun lying on the ground
    (loot or a drop) within `within` cm across and `rise` up or down, or None."""
    best, found = float(within), None
    with _STATE["lock"]:
        for obj, p in list(_DROP_POS.items()):
            if obj in exclude or obj not in _WEAPON_DROPS or abs(p[1] - pos[1]) > rise:
                continue
            d = math.hypot(p[0] - pos[0], p[2] - pos[2])
            if d < best:
                best, found = d, (obj, p, d)
    return found


def picked_gun(entity: int):
    """(gun, uid, (magazine, reserve)) of the gun a player picked up since
    their last spawn, or None."""
    got = _PICKED.get(entity)
    if got is None:
        return None
    spawned = (_PLAYERS.get(entity) or {}).get("spawned_at", 0.0)
    if got[0] < spawned:
        _PICKED.pop(entity, None)
        return None
    return got[1:4]


def picked_sidearm(entity: int):
    """picked_gun for the sidearm slot (SIDEARM_GUNS)."""
    got = _PICKED_SIDE.get(entity)
    if got is None:
        return None
    if got[0] < (_PLAYERS.get(entity) or {}).get("spawned_at", 0.0):
        _PICKED_SIDE.pop(entity, None)
        return None
    return got[1:4]


def last_pick_slot(entity: int) -> int:
    """The slot (0 or 1) the entity's latest gun pickup went into."""
    return int(_STATE.get("picked_slot", {}).get(entity, 0))


def _picked_entry(entity: int):
    """The weapon entry of a gun picked up this life (a death drops that
    one, not the loadout's), or None."""
    got = _PICKED.get(entity)
    if got is None or got[0] < (_PLAYERS.get(entity) or {}).get("spawned_at", 0.0):
        return None
    return got[4]


# A sight picked up goes on the gun (Nov 15: in
# Cyborg). Official, the three Cyborg
# recordings (2021, Cruise): each of the 6 sight pickups was a PickupWeapon
# b5 for the picker's primary (slot 0, the gun they had picked up, with its
# ammo) whose first part ref was now the sight (part base index = the
# sight's item_list baseindex: 3006 -> 12, 3002 -> 7, 3007 -> 13, 3015 -> 21,
# 3001 -> 3), then the b4; the picker's game then switched to it (85, 9c,
# f3). Ours sent the b4 alone. The optic is the first of the five part refs
# (a loadout's Viper 3013 sits there, its bipod 3017 second).
SIGHT_BASES = {3001: 3, 3002: 7, 3003: 8, 3004: 15, 3005: 11, 3006: 12, 3007: 13, 3008: 10, 3009: 6,
               3010: 9, 3011: 14, 3012: 18, 3013: 19, 3014: 20, 3015: 21, 3016: 22}
# (Dec 16) the newer optics that are field
# items too (ingame_item_info), with their item_list baseindex; all of them sit in accessory slot 3, the optic
# (attach_slots.json), the place with_sight fills. Laid only when "loot_sight_items" lists them.
SIGHT_BASES.update({31371: 5, 31372: 60, 31374: 62, 32824: 44, 32848: 51})     # SR3, HAMR, M5, ERO, FRO


def with_sight(entry: bytes, item: int):
    """The weapon entry with its first part ref (the optic) set to sight
    `item` (SIGHT_BASES), or None when it can't take one."""
    base = SIGHT_BASES.get(item)
    if base is None or entry is None or len(entry) < 13:
        return None
    if struct.unpack_from("<H", entry, 0)[0] == 0xFFFF:
        return None
    parts, o = [None] * 5, 13
    if entry[12] == 1:
        for k in range(5):
            if o + 2 > len(entry):
                return None
            if struct.unpack_from("<H", entry, o)[0] == 0xFFFF:
                o += 2
            else:
                parts[k] = entry[o:o + 12]
                o += 12
    elif entry[12] != 0:
        return None
    parts[0] = struct.pack("<HHQ", base, item, 0)
    return entry[:12] + b"\x01" + b"".join(p or b"\xff\xff" for p in parts) + entry[o:]


def mount_sight(entity: int, item: int, ammo) -> list[bytes]:
    """The PickupWeapon b5 that puts sight `item` on the gun the entity
    picked up this life (slot 0, with `ammo` (magazine, reserve)); [] when
    there is none. Its death drop then carries the sight too."""
    with _STATE["lock"]:
        got = _PICKED.get(entity)
        if (got is None or got[0] < (_PLAYERS.get(entity) or {}).get("spawned_at", 0.0)
                or got[1] == SHIELD_GUN):
            return []
        new = with_sight(got[4], item)
        if new is None:
            return []
        _PICKED[entity] = got[:4] + (new,) + got[5:]
    return [b"\xb5" + struct.pack("<IB", entity, 0) + new + struct.pack("<HH", *ammo)]


def drop_item_of(obj: int):
    """The item index of a field object lying here: a placed item's own
    (place_item), DROP_ITEM for a kill drop's magazine, or None."""
    with _STATE["lock"]:
        if obj not in _DROPS:
            return None
        return _DROP_ITEMS.get(obj, DROP_ITEM)


def pickup_drop(entity: int, payload: bytes) -> list[bytes]:
    """Client GetFieldObject b3 <u32 object> for a kill drop."""
    if len(payload) < 5:
        return []
    obj = struct.unpack_from("<I", payload, 1)[0]
    with _STATE["lock"]:
        _DROP_ITEMS.pop(obj, None)
        if _DROPS.pop(obj, None) is None:
            return []
    return [b"\xb4" + struct.pack("<II", entity, obj)]


def resurrect(entity: int) -> list[bytes]:
    """ResurrectionOtherCharacter bd (0x14030E7A0): u32 old entity, u8 flag
    (per mode: login_flow.bd_flag), u32 NEW entity id, loadout block. The game creates
    a new character under the new id, as the official server did (14.rep:
    every respawn gets the next entity id), so the bot is re-keyed to it;
    states and hits for the old id would go to the dead body."""
    with _STATE["lock"]:
        bot = _STATE["bots"].get(entity)
        if bot is None or bot["block"] is None:
            return []
        new = next_id()
        _STATE["bots"][new] = _STATE["bots"].pop(entity)
        _STATE["bots"][new]["protected_until"] = time.monotonic() + SPAWN_PROTECT_SECONDS
        for k in ("mag", "reserve", "reload_done", "acting", "acting_until", "dry_until", "throwing", "snow"):
            _STATE["bots"][new].pop(k, None)       # a full gun and empty hands with the new life
        if _STATE["bots"][new].get("primary_gun"):
            _STATE["bots"][new]["gun"] = _STATE["bots"][new]["primary_gun"]      # its primary again (_to_secondary)
        for k in ("on_secondary", "secondary_seen", "primary_gun", "primary_reserve"):
            _STATE["bots"][new].pop(k, None)
        for other in _STATE["bots"].values():
            if other.get("target") == entity:
                other["target"] = None
        # Dec 17 (a player, Paloo CTF): a bot that died aiming at someone came back still aiming at them, so its first sight of them
        # after the respawn skipped the reaction time (a new target's). "bot_respawn_reset_target": false = as before.
        if _STATE.get("respawn_reset_target", True):
            _STATE["bots"][new]["target"] = None
        # As recorded after every bd (14.rep): ChangeWeapon 85 (u32 entity,
        # u8 slot 0 = primary, u32 0x414, u8 0) puts the gun in the new
        # body's hands, ChangeSubAction f3 (u32, u8 0x14, u8 0) its stance.
        slot, after = 0, []
        hook = _STATE.get("life_hook")     # a mode's own loadout per life (GunGame)
        if hook is not None:
            try:
                r = hook(new, bot["block"])
            except Exception:
                r = None
            if r is not None:
                bot["block"], slot, after = r[0], int(r[1]), list(r[2])
        bot["hold_slot"] = slot
        flag = 1
        hook = _STATE.get("bd_flag_hook")      # official: per mode (login_flow.bd_flag)
        if hook is not None:
            try:
                flag = int(hook())
            except Exception:
                flag = 1
        bd = b"\xbd" + struct.pack("<IBI", entity, flag, new) + bot["block"]
        weapon = b"\x85" + struct.pack("<IBIB", new, slot, 0x414, 0)
        stance = b"\xf3" + struct.pack("<IBB", new, 0x14, 0)
        if not extra("respawn"):
            return ([bd] + after + [change_hp(new, bot_full_hp(bot)), weapon] + (ammo_sync(new, slot) if extra("ammo") else [])
                    + [stance, no_damage(new)] + contribution(new))
        # The official order for every respawn (194 TDM replays): bd,
        # ExecuteSkill c3 (the character's skills), NoDamageMode ba,
        # DronePacket d2, then ChangeWeapon 85 + SyncBulletCount 9c,
        # FinishSetCharacter 93 and ChangeSubAction f3.
        pid = _pid(new)
        return ([bd] + ([bot["c3"]] if bot.get("c3") else []) + [no_damage(new)] + after
                + drone_packet(new) + [change_hp(new, bot_full_hp(bot)), weapon] + (ammo_sync(new, slot) if extra("ammo") else [])
                + ([b"\x93" + struct.pack("<I", pid)] if pid is not None else [])
                + [stance] + contribution(new))


ENTITY_BASE = 0x2000     # respawned bots' entity ids, clear of the players' range
# A custom room's spectator (login_flow.spectators_on): in the match on team
# 5 (E_TEAM_ID_SPECTATOR) and in nobody else's game: not waited for, never an
# enemy, never in a blast, never setting a mine off.
SPECTATOR_TEAM = 5


# The end of a match (Nov 7): a Team Deathmatch on Ironwork
# reached 100 for one team; 350 ms later, while the end screens were coming
# (3b 0e sent), a kill still counted, the other team reached 100 too and the
# match ended a draw. Official: no KillPlayer between the 3b 0e and the
# FinishGame in 137 of 137 TDM matches. Once the match is decided, hits do
# nothing and kills (a grenade or a drone already on its way) score nothing.
def frozen() -> bool:
    return bool(_STATE.get("finished")) and _STATE.get("end_freeze", True)


def _add_team_point(team, killer: int | None = None) -> None:
    if frozen():
        return
    goal = _STATE.get("team_goal")
    if goal and max(_STATE["score"].values(), default=0) >= goal:
        return          # decided: the round thread ends it (login_flow._team_goal)
    got = _STATE["score"].get(team, 0) + (int(live_points(killer)) if killer is not None else 1)
    _STATE["score"][team] = min(got, goal) if goal else got


# A LaWS on a mode NPC (Nov 20, Resource Takeover). A LaWS owner's game aims its laser at the Takeover Reaper and
# reports the hits as a drone's gun does (Hydra: 90 <target> <drone> 9119),
# so with the LaWS's laser, gun 9107, whose gun_info "damage" is 1.0: a hit
# took next to nothing off the Reaper's 3,000. On
# drones each LaWS hit takes 100 (drones.LASER_DAMAGE, official). With
# match_settings "takeover_laws_damage" (a number 100, as
# on drones) each LaWS hit on a mode NPC takes that much; unset = as before.
# Which characters a LaWS aims at is the game's own choice (the exe): it
# never picks the sentinels.
LASER_NPC_WEAPONS = frozenset((9107,))


def on_hit(hit: bytes, broadcast, sender: int | None = None) -> bool:
    """Client HitInfo 90 (inner message). Returns True if it hit a bot.
    sender: the entity of the player who sent it (a drone's hit only counts
    from its owner)."""
    if len(hit) < 15:
        return False
    target, attacker = struct.unpack_from("<II", hit, 1)
    if frozen():
        return target in _STATE["bots"]      # the match is decided: nothing more lands
    weapon = struct.unpack_from("<H", hit, 9)[0]
    attacker, via = drone_shooter(attacker)
    if via is not None and (attacker is None or (sender is not None and attacker != sender)):
        return target in _STATE["bots"]       # a shot-down or someone else's drone
    if via is None and sender is not None and current_entity(attacker) != current_entity(sender):
        return target in _STATE["bots"]       # a hit in somebody else's name
    wall = wallbang_factor(weapon, shooter_penetration(attacker, weapon)) if via is None else 1.0
    with hit_lock():
        bot = _STATE["bots"].get(target)
        if bot is None or bot["hp"] <= 0 or _protected(bot):
            return bot is not None
        part = hit_part(hit)
        if headshot_only_blocks(weapon, part):
            bot["threat"] = (attacker, time.monotonic())    # Head shot only: a body hit does nothing
            _threat_seek(bot, attacker, bot["threat"][1])
            return True
        dist = struct.unpack_from("<f", hit, 49)[0] if len(hit) >= 53 else 0.0
        mods = shooter_mods(attacker, weapon) if via is None else None
        damage = gun_damage(weapon, part, dist, mods=mods) if REAL_DAMAGE else None
        if damage is not None and wall < 1.0:
            damage *= wall                    # through a wall
        if damage is None and via is not None:
            damage = GUNS.get(weapon, {}).get("damage")
        if via is not None and bot.get("npc") and weapon in LASER_NPC_WEAPONS and _STATE.get("laws_npc_damage"):
            damage = float(_STATE["laws_npc_damage"])        # a LaWS on Takeover's Metal Reaper (LASER_NPC_DAMAGE)
        bolt = _STATE.get("bolt_hook")
        if bolt is not None and via is None and damage is not None:
            try:
                damage = bolt(attacker, weapon, part, damage, target)    # a crossbow's special bolt (login_flow)
            except Exception:
                pass
        hook = _STATE.get("npc_hit_hook")
        if bot.get("npc") and via is None and damage is not None and hook is not None:
            try:
                damage += hook(target, attacker, weapon, damage) or 0.0     # Takeover: EMP Bullets on NPCs
            except Exception:
                pass
        damage = live_damage(target, attacker, BODY_DAMAGE if damage is None else damage)
        bot["hp"] -= damage
        bot["threat"] = (attacker, time.monotonic())
        _threat_seek(bot, attacker, bot["threat"][1])
        if via is None:
            flinch_bot(bot, target, attacker, weapon, part, dist, bot["threat"][1], mods)
        if (GUNS.get(weapon) or {}).get("type") == "shock":
            # shocked (the Taser Gun): it stands and holds its fire
            until = time.monotonic() + SHOCK_STUN_SECONDS
            bot["stunned_until"] = until
            bot["hold_until"] = max(bot.get("hold_until", 0.0), until)
        if via is not None:
            bot["drone_hit"] = (via, time.monotonic())     # hide from the drone, not its owner (_evade_drone)
        note_damage(target, attacker)
        note_part(target, part)
        hp = bot["hp"]
        # The lethal hit on a bot shows HP 0, as on the official server
        # (it used to show the damage: the shooter's game took that as HP
        # left and kept hitting the dead bot for up to 1.8 s, Oct 22 logs).
        shown = hp if hp > 0 else 0.0
        knocked = knock_bot(target, attacker, weapon) if hp <= 0 else None
        if knocked is not None:
            # knocked down instead (knock_bot): the hit shows its knocked HP
            out = ([_attack(attacker, target, hit, bot["hp"], part)] if SEND_ATTACK else []) + knocked
        else:
            out = ([_attack(attacker, target, hit, shown, part)] if SEND_ATTACK else []) + [change_hp(target, hp)]
        if hp <= 0 and knocked is None:
            _kill_bot(target, attacker, weapon, time.monotonic(), out, broadcast, via=via)
    broadcast(out)
    return True


def drone_shooter(attacker: int):
    """(entity to credit, drone) for a hit's attacker field: a drone's gun
    reports the drone as the attacker (official: Hydra hits 90 <target>
    <drone> 9119); the owner gets the damage and the kill, the drone is the
    second killer. Anything else: (attacker, None)."""
    from . import drones
    if attacker in _PLAYERS or attacker in _STATE["bots"]:
        return attacker, None          # a character, whatever drone shares its id
    if drones.is_destroyed(attacker):
        return None, attacker          # shot down: its hits count for nobody
    owner = drones.controller_of(attacker)        # a hacked drone fights for its hacker
    return (attacker, None) if owner is None else (owner, attacker)


# Melee 91 (Oct 22: knife hits did nothing). Client inner message, 66 bytes,
# laid out like HitInfo 90 without the weapon field (Oct 23 logs):
#   91 u32 target, u32 attacker, 3 x vec3, u8 3, u8 6, f32 distance, u8,
#   7-byte hitbox (as in 90), u8 HEAVY (1 = heavy attack), u16 melee weapon
#   (the gun_info index of the player's melee slot, e.g. 197 Claw Knife),
#   u32 game clock.
# Melee weapons have two damages in gun_info: "damage" (100 for every knife)
# for the heavy attack and "damage_sub" (50-70) for the light one; the body
# part rates apply (x2 head). Oct 23: the server used the Combat Knife for
# everyone and picked between the two by distance, so a heavy hit did 60.
# Shorter (older) messages keep the old reading: Combat Knife, chest.
MELEE_WEAPON = 240          # COMBAT KNIFE: the default melee in every loadout
MELEE_CHEST = bytes.fromhex("0000c024118750")
MELEE_TYPES = ("melee", "throwknife", "mace", "shield")

# The last byte of Attack bf is the kind of hit, by the weapon's gun_info
# type (120 official recordings, 77,000 Attacks): the game picks the hit
# sound and marker by it. Oct 27 (the owner):
# knife hits went out as 1 (a rifle), the knife's own is 6.
HIT_KIND = {"bullet": 0, "bullet_ar": 1, "bullet_sr": 2, "bullet_smg": 3, "arrow": 4,
            "throwknife": 5, "melee": 6, "explosive": 7, "emp": 8, "gas": 10, "flash": 11,
            "stun": 12, "fire": 13, "shock": 17, "shield": 18, "mace": 19}


def hit_kind(weapon: int, default: int = 1) -> int:
    return HIT_KIND.get((GUNS.get(weapon) or {}).get("type"), default)


def melee_as_hit(melee: bytes, weapon: int = MELEE_WEAPON):
    if len(melee) < 45:
        return None
    target, attacker = struct.unpack_from("<II", melee, 1)
    part, heavy = MELEE_CHEST, None
    if len(melee) >= 62:
        hitbox = melee[52:59]
        if hitbox in HITBOX_PARTS:
            part = hitbox
        heavy = melee[59] == 1
        w = struct.unpack_from("<H", melee, 60)[0]
        if (GUNS.get(w) or {}).get("type") in MELEE_TYPES:
            weapon = w
    if heavy is None:
        ax, ay, az = struct.unpack_from("<3f", melee, 9)
        tpos = None
        with _STATE["lock"]:
            b = _STATE["bots"].get(target)
            if b is not None and b.get("pos") is not None:
                tpos = b["pos"]
            elif _PLAYERS.get(target, {}).get("pos") is not None:
                tpos = _PLAYERS[target]["pos"]
        dist = math.dist((ax, ay, az), tpos) if tpos is not None else 0.0
        if dist > 400.0:
            dist = 0.0              # positions in other units/out of date: count it as close
    else:
        # gun_damage gives "damage" at or under range_min, "damage_sub" at
        # or over range_max: pick the attack's value that way
        g = GUNS.get(weapon) or {}
        dist = 0.0 if heavy else float(g.get("range_max") or 0.0) + 1.0
    own = melee[47:51] if len(melee) >= 62 else struct.pack("<f", dist)
    return (b"\x90" + struct.pack("<IIH", target, attacker, weapon) + melee[9:45]
            + bytes([3, hit_kind(weapon, 6)]) + struct.pack("<f", dist) + b"\x00" + part + own)


def debug_kill_nearest(killer: int, broadcast, weapon: int = 1) -> bool:
    """Test command (/kill in chat): the nearest living enemy bot dies as if
    the player shot it (kill feed, score, kill drop, respawn)."""
    me = _PLAYERS.get(killer) or {}
    team = me.get("team", 1)
    with _STATE["lock"]:
        live = [(e, b) for e, b in _STATE["bots"].items()
                if b["hp"] > 0 and (b.get("team") != team or _STATE.get("ffa"))]
        if not live:
            return False
        if me.get("pos") is not None:
            live.sort(key=lambda eb: math.hypot(eb[1]["pos"][0] - me["pos"][0], eb[1]["pos"][2] - me["pos"][2])
                      if eb[1].get("pos") is not None else 1e9)
        ent, bot = live[0]
        bot["hp"] = 0
        out = [change_hp(ent, 0)]
        _kill_bot(ent, killer, weapon, time.monotonic(), out, broadcast)
    broadcast(out)
    return True


THROWN_TYPES = ("throwknife", "arrow")      # gun_info types that stick where they hit
# Smoke and decoy grenades (gun_info type "explosive", damage 0). Official
# (10/38.rep, the recording player's smokes): the thrower's game sends
# 99 01 <smoke> 4 as it leaves the hand, f5 where it lands, 1 when it pops
# (~1.3 s), 6, and 0 when it is done (15 s; a decoy: 3, then 4 / 6 by turns
# as it fires and stops), and the server passed each one on to everyone, the
# thrower too. Ours took them for frags: our own flight and fuse, and the
# thrower's 1 (the pop) was kept back as "ours", so no smoke ever came up
# for anyone and the decoy went quiet (Oct 26).
UTILITY_GRENADES = {230, 217, 233}      # SMOKE_GRENADE, DECOY_GRENADE, HEALTH_GRENADE
# The decoy's fake gunfire is made by each game itself, never by the server
# (158 official decoys: no f0/f1/bf for them, only 99 01 3, then 4 for 2 s /
# 6 for 1 s by turns, then 1 + 8f at 20 s). At the 3 a game copies the
# thrower's primary gun (its sound name and fire rate, ironsight.exe
# 0x1402605e0) and at each 4 plays 3-9 shots of it (0x140260ae0 /
# 0x140260810), but only if the decoy is not its own (nor, in modes with the
# team flag, its team's: 0x140260770): the thrower hears only the decoy's
# set / idle / run sounds, on the official servers too. A live decoy went at
# its thrower's respawn: b8 <decoy> 00 <f32 10.0> to everyone (83 of 84
# official decoy removals came with the thrower's bd); ours kept it to its
# own end.
DECOY = 217
DECOY_SECONDS = 20.5               # gun_info durationtime 20000 ms
_DECOYS: dict = _STATE.setdefault("decoys", {})   # object -> (thrower, when thrown)


def on_throw(throw: bytes, broadcast, sender: int | None = None) -> None:
    """Client UseThrowWeapon 9b (inner message): announce the grenade and set
    off the explosion after its fuse. sender: the entity of the player who
    sent it (a drone's missiles only from its owner)."""
    if len(throw) < 64:
        return
    thrower = struct.unpack_from("<I", throw, 2)[0]
    weapon = throw[6:8]
    body = throw[8:60]                       # 36 bytes of vectors + 16 bytes
    fuse = struct.unpack_from("<I", throw, 60)[0]
    if not all(_sound(v) for v in struct.unpack_from("<9f", body)):
        # (Dec 24) from, angles or direction that are no numbers (NaN) or off every map: no game sends that. It went off "nowhere",
        # which counted as near to every bot, and left them all with an HP that is no number: neither alive nor dead
        return
    owner, via = drone_shooter(thrower)
    if via is not None and (owner is None or (sender is not None and owner != sender)):
        return
    if via is None and sender is not None and current_entity(thrower) != current_entity(sender):
        return                               # a throw in somebody else's name
    with _STATE["lock"]:
        obj = next_id()
        wid = struct.unpack("<H", weapon)[0]
        _note_thrown_by(obj, owner if via is not None else thrower)
        if via is not None:
            # a drone's missiles (Striker: 8 at once, 9114): the owner's game
            # reports each impact (8f, like a grenade; 2,040 in the replays);
            # the owner gets the kills, the drone is the second killer, and
            # the last two bytes count the salvo (official 00 00, 01 00, ...)
            n = _STATE.setdefault("salvo", {})
            last_t, k = n.get(via, (0.0, -1))
            k = k + 1 if time.monotonic() - last_t < 0.5 else 0
            n[via] = (time.monotonic(), k)
            _GRENADES[obj] = {"thrower": owner, "weapon": MISSILE_CREDIT.get(wid, wid), "t": time.monotonic(),
                              "via": via, "shell": True}
            _expire_later(obj)
        elif wid in PLACED_EXPLOSIVES:
            # remote bomb, S-mine, claymore: it sticks where it lands and goes
            # off when its thrower's game says so (8f), not on a fuse of ours
            _GRENADES[obj] = {"thrower": thrower, "weapon": wid, "t": time.monotonic(), "placed": True}
            if wid == CLAYMORE:
                # where it points: the throw's direction (the third vector)
                _fx, _fy, _fz = struct.unpack_from("<3f", body, 24)
                if math.hypot(_fx, _fz) > 1e-3:
                    _GRENADES[obj]["facing"] = (_fx, _fz)
            _placed_expire_later(obj, fuse)
        elif wid in UTILITY_GRENADES:
            # the thrower's game runs it; its states and f5 are passed on
            if wid == SMOKE_GRENADE:
                smoke_thrown(obj)
            if wid == DECOY:
                now = time.monotonic()
                for old in [k for k, (_e, t) in _DECOYS.items() if now - t > DECOY_SECONDS]:
                    _DECOYS.pop(old, None)
                _DECOYS[obj] = (thrower, now)
        elif str(GUNS.get(wid, {}).get("type")) in ("explosive", "gas", "flash", "stun", "emp"):
            # tear gas, flash and stun grenades go off like a frag (their own
            # falloff, see explosive_damage); before Oct 26 none of them hurt
            # anyone. EMP rounds and grenades too (see CONTACT_ROUNDS).
            _GRENADES[obj] = {"thrower": thrower, "weapon": wid, "t": time.monotonic(),
                              "on_contact": wid in CONTACT_ROUNDS}
        elif str(GUNS.get(wid, {}).get("type")) == "fire":
            for old in [k for k, f in _FIRES.items() if time.monotonic() - f["t"] > 30.0]:
                _FIRES.pop(old, None)       # its timers were dropped (a new match)
            _FIRES[obj] = {"thrower": thrower, "weapon": wid, "t": time.monotonic(), "at": None, "lit": None}
        elif str(GUNS.get(wid, {}).get("type")) in THROWN_TYPES:
            # throwing knife / tomahawk, crossbow bolt: the thrower's game
            # reports where it hit (C f5) and whom (C bb), and the server
            # hurts them (login_flow.knife_hit / knife_victim). Bolts used to
            # fly as grenades of ours that did no damage, and their bb was
            # dropped: the crossbow never hurt anyone (Oct 25, the owner's clip;
            # their game sent bb <bot> <bolt> for each hit).
            _THROWN[obj] = {"thrower": thrower, "weapon": wid, "t": time.monotonic()}
            _thrown_expire_later(obj, broadcast if _expires(wid) else None)
    if via is not None:
        broadcast([b"\x9b" + weapon + struct.pack("<I", obj) + body + b"\x01"
                   + struct.pack("<II", fuse, thrower) + bytes([k & 0xFF, 0])])
        return
    broadcast([b"\x9b" + weapon + struct.pack("<I", obj) + body + b"\x01"
               + struct.pack("<II", fuse, thrower) + b"\x00\x01"])
    if obj in _THROWN or wid in UTILITY_GRENADES:
        if wid == HEALTH_GRENADE:
            # where it would land by the time it pops, in case the thrower's
            # game says nothing (its f5 and its 1 set the real spot and time)
            hx, hy, hz = struct.unpack_from("<3f", body, 0)
            ux, uy, uz = struct.unpack_from("<3f", body, 24)
            hp = grenade_path((hx, hy, hz), (ux, uy, uz), HEAL_TRIGGER_S)
            lx, ly, lz = hp[-1][1] if hp else (hx, hy, hz)
            heal_thrown(obj, thrower, (lx, ly - EYE_HEIGHT, lz))
        return          # a knife or bolt: no flight, fuse or blast of ours (it sticks where it hits)
    if _GRENADES.get(obj, {}).get("placed"):
        return          # a remote bomb / mine: no flight or timer of ours either
    px, py, pz = struct.unpack_from("<3f", body, 0)
    dx, dy, dz = struct.unpack_from("<3f", body, 24)
    _STATE.setdefault("last_throw", {})[thrower] = (dx, dz)
    fuse_s = min(max(fuse, 500), 10000) / 1000.0
    lies = thrower in _STATE["bots"] and _STATE.get("bot_grenade_ground", False)
    path = (grenade_ground_path if lies else grenade_path)((px, py, pz), (dx, dy, dz), fuse_s)
    start = time.monotonic()
    with _STATE["lock"]:
        for i, (t, pos) in enumerate(path):
            def step(i=i, pos=pos):
                if obj in _REPORTED:
                    return      # the thrower's game says where it is (relayed as CE)
                broadcast([object_state(obj, i, pos)])
            _STATE["timers"].append((start + t, step))
    if obj in _FIRES:
        # an incendiary burns where it came to rest, from when the thrower's
        # game says it caught (99 01 <obj> 1); without that, from where our
        # flight puts it FIRE_IGNITE_FALLBACK s after the throw
        rx, ry, rz = _path_at(path, FIRE_IGNITE_FALLBACK, (px, py, pz))
        with _STATE["lock"]:
            _FIRES[obj].update(path=path, start=start, hand=(px, py, pz))
            _STATE["timers"].append((start + FIRE_IGNITE_FALLBACK,
                                     lambda: ignite_fire(obj, (rx, ry - EYE_HEIGHT, rz), broadcast)))
        return
    ex, ey, ez = path[-1][1] if path else (px, py, pz)

    def fallback():
        # the thrower's game normally reports where it went off (8f, then
        # on_explode shows it there to everyone); if it didn't, show and hurt
        # at the simulated landing point (the path runs at hand height)
        if obj in _WENT_OFF:
            return
        broadcast([b"\x99\x01" + struct.pack("<IIII", obj, 1, 0, _now_ms()),
                   b"\x8f" + struct.pack("<I3f3ffB", obj, ex, ey, ez, 0.0, 0.0, 0.0, 10.0, 0)])
        explode_at(obj, (ex, ey - (GRENADE_LIES_CM if lies else EYE_HEIGHT), ez), broadcast)
    with _STATE["lock"]:
        _STATE["timers"].append((start + fuse_s + GRENADE_REPORT_WAIT, fallback))


# Grenade damage (Oct 22). The official server worked out the blast itself:
# after a grenade went off it sent Attack bf to everyone caught in it (66
# bytes in the replays: u32 target, u8 2, f32 HP left, u32 thrower, u16
# grenade, f32 distance, u32 8, explosion point, direction twice, u8 3,
# u8 7, u32 grenade object), then the explosion 8f. Without it a grenade
# never hurt a bot. Damage is gun_damage.json's: frag 150 up to 2.5 m,
# falling to 33 at 5 m, nothing further out; walls stop it.
_GRENADES: dict = _STATE.setdefault("grenades", {})   # object -> thrower, weapon
# Rounds that go off where they hit (gun_info contact_type "explosive"): the
# M320 and the EMP MSGL (Oct 26). Official (234 EMP
# rounds in the replays): the shooter's game says where it hit (8f, 0.35-1.3
# s after the shot) and ~150 ms later the server showed the blast to everyone
# (99 01 <round> 1, 8f <round> <spot>) and hurt those around it (Attack bf,
# kind 0x08 for EMP, 1-3 HP a hit). Ours went off on its 10 s fuse
# (gun_info durationtime) at our simulated landing point, and an EMP round
# hurt nobody.
CONTACT_ROUNDS = {193, 205}
_WENT_OFF: dict = _STATE.setdefault("went_off", {})   # grenade -> when the thrower's game set it off
_SET_OFF: dict = _STATE.setdefault("set_off", {})     # grenade -> when the server set it off (shot, chain)


def _note_set_off(obj: int, now: float) -> None:
    """A thrown grenade the server set off (call with the lock held)."""
    for d in (_WENT_OFF, _SET_OFF):
        for old in [k for k, t0 in d.items() if now - t0 > 30.0]:
            d.pop(old, None)
        d[obj] = now
GRENADE_REPORT_WAIT = 0.6     # s after the fuse to wait for the thrower's 8f
GRENADE_BODY_HEIGHT = 90      # cm above the feet that counts as the body
# Real players are hurt through login_flow.grenade_hits_players (registered
# as _STATE["grenade_player_hook"]): the thrower too, no friendly fire.


# Blast falloff (Oct 26, all 1,138 official replays): full damage up to
# range_min, falling to damage_sub at range_max, and damage_sub holds from
# there out to gun_info.xml's max_range (gun_damage.json "max_range"). Ours
# stopped at range_max: official frag / Semtex / remote bomb 33 out to 7.5 m
# (2,200 hits past 5 m, the farthest 750 cm), M320 20 out to 6 m, S-mine 33
# out to 7 m, the drone Minigun 20 out to 2.5 m, Zeus 17 out to 9 m, tear gas
# 3 out to 8 m, incendiary 8 out to 4 m. Flash (10 up to 6 m, 5 at 8 m, 3,017
# hits) and stun grenades (10 -> 5 by 7 m) hurt too; ours tracked neither.
# Their Attack bf names the kind of damage: 0x07 blast, 0x0a gas, 0x0b
# flash, 0x0c stun, 0x0d fire.
BLAST_TYPES = ("explosive", "gas", "fire", "flash", "stun", "emp")
DAMAGE_KIND = {"emp": 0x08, "gas": 0x0A, "flash": 0x0B, "stun": 0x0C, "fire": 0x0D}
# The Striker drone's self-destruct: gun_info gives 100 cm, but the official
# server hurt everyone out to 8 m with its damage_sub 90 (74 hits, 300-796 cm).
BLAST_RADIUS_OVERRIDE = {9110: 800.0}


# Gun Game's EMP MSGL (Nov 9: the weekly ladder put it at
# level 14; it does 3 to 1 a blast, so the knife was the only way past it;
# a player). With "gungame_emp_msgl_damage" (default off: the owner's
# pick) its blast in Gun Game hurts like the M320's. The game still shows
# it as an EMP hit.
EMP_MSGL, M320 = 205, 193


def _gungame_emp_like_m320() -> bool:
    if not _STATE.get("gungame_emp_msgl_damage"):
        return False
    try:
        from . import gungame
        return gungame.active()
    except Exception:
        return False


def explosive_damage(weapon: int, distance: float) -> float:
    if weapon == EMP_MSGL and _gungame_emp_like_m320():
        weapon = M320
    g = GUNS.get(weapon) or {}
    if g.get("type") not in BLAST_TYPES:
        return 0.0
    d0, d1, r0, r1 = g["damage"], g["damage_sub"], g["range_min"], g["range_max"]
    if distance <= r0:
        return float(d0)
    if distance > max(r1, BLAST_RADIUS_OVERRIDE.get(weapon) or g.get("max_range") or r1):
        return 0.0
    if distance >= r1 or r1 <= r0:
        return float(d1)
    return d0 + (d1 - d0) * (distance - r0) / (r1 - r0)


def grenade_attack(target: int, thrower: int, weapon: int, obj: int, at, body, hp_left: float,
                   distance: float) -> bytes:
    """Attack bf for a blast (the client layout, with the u32 newer clients
    read after the HP, and the object id the official server sent last)."""
    # the two directions point from the body to the blast (official: dot
    # product with that direction 1.00 over 3,000 blast hits; ours pointed
    # the other way until Nov 1)
    dx, dy, dz = at[0] - body[0], at[1] - body[1], at[2] - body[2]
    n = math.sqrt(dx * dx + dy * dy + dz * dz) or 1.0
    u = (dx / n, dy / n, dz / n)
    kind = DAMAGE_KIND.get((GUNS.get(weapon) or {}).get("type"), 0x07)
    return (b"\xbf" + struct.pack("<IBfII", target, 2, max(hp_left, 0.0), 0, thrower)
            + struct.pack("<HfI", weapon, distance, 8)
            + struct.pack("<9f", at[0], at[1], at[2], *u, *u) + bytes([3, kind]) + struct.pack("<I", obj))


def blast_hit(weapon: int, at, pos, damage_of=None, los_from=None, no_cover: float = 0.0):
    """(damage, distance, body point) for someone standing at pos when a
    grenade goes off at `at`, or None when out of range or behind a wall.
    damage_of(distance) replaces the weapon's own falloff (barrels).
    los_from: where the wall check starts instead of `at`; no_cover:
    within this distance nothing counts as cover (a barrel's blast)."""
    px, py, pz = pos
    body = (px, py + GRENADE_BODY_HEIGHT, pz)
    dy = max(0.0, abs(at[1] - body[1]) - GRENADE_BODY_HEIGHT)
    dist = math.sqrt((px - at[0]) ** 2 + dy * dy + (pz - at[2]) ** 2)
    damage = damage_of(dist) if damage_of is not None else explosive_damage(weapon, dist)
    if not damage > 0 or not math.isfinite(dist):       # (a blast at a place that is no number hit everyone, for no number)
        return None
    if dist > no_cover:
        start = los_from if los_from is not None else at
        rise = 0.0 if los_from is not None else BLAST_RISE
        if not line_of_sight((start[0], start[1], start[2]), pos, rise, BLAST_BODY_HEIGHTS):
            return None
    return damage, dist, body


# Flash, stun and tear gas grenades blind the bots they catch (Nov 11): a player's game
# whites out, staggers or coughs on its own; a bot only took the 10 HP. Now
# it holds its fire and loses its target for a while: the longest within the
# grenade's full-damage range (gun_info damagerangemin), down to the
# shortest at its edge (damagerangemax). "bot_grenade_blind": false = off.
BLIND_SECONDS = {"flash": (4.0, 1.5), "stun": (3.0, 1.5), "gas": (2.0, 1.0)}


def blind_seconds(weapon: int, dist: float) -> float:
    g = GUNS.get(weapon) or {}
    span = BLIND_SECONDS.get(str(g.get("type")))
    if span is None:
        return 0.0
    near, far = span
    r0 = float(g.get("range_min") or 0.0)
    r1 = float(g.get("range_max") or r0 or 1.0)
    if dist <= r0 or r1 <= r0:
        return near
    if dist >= r1:
        return far
    return near + (far - near) * (dist - r0) / (r1 - r0)


def _blind(bot: dict, weapon: int, dist: float, now: float) -> None:
    if not _STATE.get("bot_grenade_blind", True):
        return
    secs = blind_seconds(weapon, dist)
    if secs <= 0:
        return
    until = now + secs
    if until > bot.get("stunned_until", 0.0):
        bot["stunned_until"] = until
    bot["hold_until"] = max(bot.get("hold_until", 0.0), until)
    bot["target"] = None


def explode_at(obj: int, at, broadcast, g: dict | None = None) -> int:
    """Damage the bots and players around a player's grenade that went off
    at `at`. Returns how many it hurt. Runs once per grenade (g: its entry,
    already taken out of _GRENADES by the caller)."""
    out = []
    with _STATE["lock"]:
        if g is None:
            g = _GRENADES.pop(obj, None)
        if g is None:
            return 0
        hurt = _hurt_around(obj, at, g, out, broadcast)
    if out:
        broadcast(out)
    hook = _STATE.get("blast_hook")         # the cars around it (login_flow.blast_cars)
    if hook is not None:
        try:
            hook(obj, at, g, broadcast)
        except Exception:
            pass
    if _STATE.get("chain_blasts", True):
        try:
            _chain_from(obj, at, g, broadcast)
        except Exception:
            pass
    return hurt


# Chain blasts (Nov 13). Official, 1,829 recordings: 1,261 frags, 360
# Semtex, 849 flashes, 87 stun and 32 tear gas grenades went off before
# their fuse, a median 30 ms (p90 37) after another blast within that
# blast's gun_info max_range (the distance p95 / p99 by the blast: frag 741
# cm, max_range 750; Semtex 780 / 750; M320 648 / 600; Striker 806 / 800;
# flash 610 / 800). Set off by frags, flashes, M320 rounds, Semtex, Striker
# missiles, explosive knives, stun grenades and the rest. The server sent
# 97 <grenade> (the first blast's centre, its thrower and weapon) and 13-32
# ms later the grenade's own 99 01 1 and 8f where it was. Ours knew no
# grenade's place in flight and nothing went off. The thrower's game reports
# each of its grenades in flight (CE entries: note_object_pos); a blast now
# sets off the thrown grenades within its max_range CHAIN_DELAY_S later,
# and those set off theirs. "chain_blasts": false = off.
#
# Placed ones too (Dec 5). Official, 297 recordings: 79 claymores, 123 S-mines and a
# remote bomb went off by another blast (S 97 <mine> with a frag, Semtex,
# M320, Striker, flash, stun, tear gas, incendiary, EMP or another mine as
# the weapon), in the same tick as that blast, a median 4 m from it (claymore
# p90 8 m); 18 of the 286 by their own owner's grenade (no team check). Ours
# skipped every placed explosive: only a gun shot set one off. Now a blast
# sets off the claymores, S-mines and remote bombs within its max_range
# where they lie (the owner's f5), as a shot does: the kills go to the
# mine's owner. "chain_placed": false = as before.
CHAIN_DELAY_S = 0.03
CHAIN_MIN_RANGE = 100.0        # cm: a blast with no max_range of its own
# (Dec 11) a blast sets off only the thrown grenades of the other team (anyone else's in a free
# for all), never the thrower's own or a teammate's. "chain_friendly": true = everyone's, as before. Placed
# claymores / mines as before (the official server set them off by their owner's grenade too).


def _same_side(a, b) -> bool:
    """two throwers on one side: the same player, or teammates outside a free for all"""
    if a is None or b is None:
        return False
    a, b = current_entity(a), current_entity(b)
    if a == b:
        return True
    if _STATE.get("ffa"):
        return False
    ta = (_PLAYERS.get(a) or _STATE["bots"].get(a) or {}).get("team")
    tb = (_PLAYERS.get(b) or _STATE["bots"].get(b) or {}).get("team")
    return ta is not None and ta == tb


def _chain_from(src: int, at, g: dict, broadcast) -> int:
    """Set off the thrown grenades within the blast of `src` (weapon g's
    max_range of `at`). Returns how many."""
    weapon = int(g.get("weapon") or 0)
    rng = float((GUNS.get(weapon) or {}).get("max_range") or 0.0)
    if rng <= 0.0:
        rng = CHAIN_MIN_RANGE
    thrower = g.get("thrower")
    hits = []
    with _STATE["lock"]:
        for obj, b in list(_GRENADES.items()):
            if obj == src or b.get("shell") or b.get("chained"):
                continue
            if b.get("placed"):
                if not _STATE.get("chain_placed", True) or b.get("weapon") not in PLACED_EXPLOSIVES:
                    continue
                pos = b.get("at")            # where it lies; not yet stuck = not yet
            else:
                pos = b.get("seen")
                if not _STATE.get("chain_friendly", False) and _same_side(b.get("thrower"), thrower):
                    continue
            if pos is None or math.dist(pos, at) > rng:
                continue
            b["chained"] = True
            hits.append((obj, pos))
    for obj, pos in hits:
        args = (obj, tuple(float(v) for v in at), weapon, thrower, broadcast)
        if CHAIN_DELAY_S > 0:
            t = threading.Timer(CHAIN_DELAY_S, _chain_go, args)
            t.daemon = True
            t.start()
        else:
            _chain_go(*args)
    return len(hits)


def _chain_go(obj: int, centre, weapon: int, thrower, broadcast) -> None:
    """A thrown grenade caught in another's blast goes off where it was last
    seen: 97 <it> (the blast's centre, thrower, weapon), 99 01 <it> 1 and its
    8f (last byte 0), and its own blast. Nothing if it went off meanwhile."""
    with _STATE["lock"]:
        g = _GRENADES.pop(obj, None)
        if g is None:
            return
        _note_set_off(obj, time.monotonic())
    placed = bool(g.get("placed"))
    at = (g.get("at") if placed else g.get("seen")) or centre
    d = [at[i] - centre[i] for i in range(3)]
    n = math.sqrt(sum(v * v for v in d)) or 1.0
    who = current_entity(thrower) if thrower is not None else 0
    hit = b"\x97" + struct.pack("<I3f3ffIHI", obj, *centre, *(v / n for v in d), 0.0,
                                int(who or 0) & 0xFFFFFFFF, weapon & 0xFFFF, 0)
    if placed:
        # a mine or remote bomb: as when it is shot (shoot_placed), the
        # claymore's blast turned its own way, the kills to its owner
        broadcast([hit])
        _set_off(obj, at, g, broadcast)
        return
    flt = GRENADE_ACTIVATE_F if int(g.get("weapon") or 0) < 9000 else 0.0
    broadcast([hit,
               b"\x99\x01" + struct.pack("<IIII", obj, 1, 0, _now_ms()),
               b"\x8f" + struct.pack("<I3f3ffB", obj, *(float(v) for v in at), 0.0, 0.0, 0.0, flt, 0)])
    explode_at(obj, at, broadcast, g)


# Drones whose blast hurts their own owner too, as a grenade hurts its
# thrower: official kills in 400 recordings, owner killed by their own drone
# / all: Crawler 9102 17 / 184, Firefly 9105 29 / 406, Blade 9111 19 / 538,
# Striker 9110 4 / 219. Ours spared the owner of every drone blast (Oct 27). The
# shells of the Zeus, Hellbird and Hydra never killed their owner (0 / 470)
# and still spare them.
DRONE_BLASTS_HURT_OWNER = {9102, 9105, 9111, 9110}
# The Striker's bombs are its planes' missiles (9b 9114 STRIKER_MISSILE, 8 a
# plane), but the official server put every Striker hit and kill on the
# drone's gun, 9110 (500 recordings: 293 kills, 5 of them the caller's own,
# 169 Attack bf; none with 9114). Ours used 9114: the caller was never hurt
# (Oct 28-29) and the kill feed named the missile.
MISSILE_CREDIT = {9114: 9110}


def _hurt_around(obj: int, at, g: dict, out: list, broadcast) -> int:
    """The damage of grenade / fire `g` at `at` to the bots and players
    around it (messages added to out). Call with the lock held."""
    hurt = 0
    weapon = g["weapon"]
    via, kill_obj = g.get("via"), g.get("kill_obj", 0)
    # the thrower may have respawned (a new entity) since: a drone's
    # shell goes to its owner now, a grenade to the thrower's new id
    from . import drones
    thrower = (drones.controller_of(via) if via is not None else None) or current_entity(g["thrower"])
    team = (_PLAYERS[thrower].get("team", 1) if thrower in _PLAYERS
            else _STATE["bots"].get(thrower, {}).get("team"))
    now = time.monotonic()
    for ent, bot in list(_STATE["bots"].items()):
        if bot["hp"] <= 0 or bot.get("pos") is None or _protected(bot):
            continue
        if bot.get("team") == team and not _STATE.get("ffa"):
            continue
        hit = blast_hit(weapon, at, bot["pos"], g.get("damage_of"))
        if hit is None:
            continue
        damage, dist, body = hit
        rate_hook = _STATE.get("blast_rate_hook")       # login_flow._blast_rate: EMP on cyborgs
        if rate_hook is not None:
            try:
                damage *= float(rate_hook(_stat_key(ent), weapon))
            except Exception:
                pass
        dmg_hook = _STATE.get("blast_damage_hook")      # login_flow._cyborg_emp_like
        if dmg_hook is not None:
            try:
                damage = float(dmg_hook(_stat_key(ent), weapon, dist, damage))
            except Exception:
                pass
        damage = live_blast_damage(ent, thrower, damage)
        bot["hp"] -= damage
        bot["threat"] = (thrower, now)
        note_damage(ent, thrower)
        note_debuff(ent, thrower, weapon)
        if g.get("bot_round") and damage > 0:
            fire_note(weapon, "blast_hurt")         # (bot_fire_stats) a bot's round on a bot
        _blind(bot, weapon, dist, now)
        hp = bot["hp"]
        out += [grenade_attack(ent, thrower, weapon, obj, at, body, hp if hp > 0 else damage, dist),
                change_hp(ent, hp)]
        hurt += 1
        if hp <= 0:
            _kill_bot(ent, thrower, g.get("kill_weapon", weapon), now, out, broadcast, via=via, obj=kill_obj)
    # real players (login_flow.grenade_hits_players)
    hook = _STATE.get("grenade_player_hook")
    if hook is not None:
        try:
            if g.get("kill_weapon") is not None:
                hits = hook(thrower, weapon, obj, at, damage_of=g.get("damage_of"), kill_weapon=g["kill_weapon"])
            elif g.get("damage_of") is not None:
                hits = hook(thrower, weapon, obj, at, damage_of=g["damage_of"])
            else:
                hits = (hook(thrower, weapon, obj, at) if via is None and not kill_obj
                        else hook(thrower, weapon, obj, at, via=via, kill_obj=kill_obj,
                                  hurt_thrower=weapon in DRONE_BLASTS_HURT_OWNER))
        except Exception:
            hits = []
        hurt += sum(1 for m in hits if m[:1] == b"\xbf")
        if g.get("bot_round"):
            fire_note(weapon, "blast_hurt", sum(1 for m in hits if m[:1] == b"\xbf"))   # on players
        out += hits
    # enemy drones around it (login_flow.blast_hits_drones)
    dhook = _STATE.get("drone_blast_hook")
    if dhook is not None:
        try:
            out += dhook(thrower, weapon, obj, at, via)
        except Exception:
            pass
    return hurt


# Incendiary grenades (Oct 26). Official, 6,000 of them in the replays: the
# thrower's game says when it catches where it came to rest (99 01 <obj> 3,
# 1, 4, ~1.6 s after the throw, the 1 usually with the spot); from then the
# server hurt everyone within 4 m every ~270 ms (Attack bf, kind 0x0d, from
# the thrower with 236; the thrower too, 611 of 4,465 hits) and 7.0 s later
# put it out: 99 01 <obj> 1 and 8f <obj> <spot> to everyone. The thrower's
# own 8f at its 7 s fuse wasn't passed on. Ours did no fire damage at all.
_FIRES: dict = _STATE.setdefault("fires", {})   # object -> thrower, weapon, at, lit
FIRE_SECONDS = 7.0
FIRE_TICK = 0.27
FIRE_IGNITE_FALLBACK = 4.5      # s after the throw, when the game never said it caught


def _path_at(path, t: float, default):
    pos = default
    for pt, p in path:
        if pt > t:
            break
        pos = p
    return pos


# Objects whose thrower's game reports where they are (0x84 object entries,
# passed on to the others as CE). Official: 626 of 631 frags and Semtex in
# the replays. Ours also sent our own simulated flight for them, so the other
# games got two positions for one grenade, and a sticky stuck to a wall
# jumped along our path (Oct 26, a player's videos).
_REPORTED: dict = _STATE.setdefault("reported_objects", {})   # object -> last seen


REPORTED_MOST = 2000


def note_reported(obj: int) -> None:
    now = time.monotonic()
    if obj not in _REPORTED and len(_REPORTED) > REPORTED_MOST:
        # (Dec 24, security audit) looked through once a second at most: made-up numbers, 54 in a message, had the whole table
        # gone through for each, and the match stood still for everybody. While it is full of new ones no more are noted.
        if now - _STATE.get("reported_look", 0.0) < 1.0:
            return
        _STATE["reported_look"] = now
        for old in [k for k, t in list(_REPORTED.items()) if now - t > 60.0]:
            _REPORTED.pop(old, None)
        if len(_REPORTED) > REPORTED_MOST:
            return
    _REPORTED[obj] = now


def note_object_pos(obj: int, pos) -> None:
    """Where the thrower's game last put one of its objects (a CE entry):
    an incendiary that catches without saying where burns there; a thrown
    grenade in flight, for a blast nearby to set it off (chain_blasts)."""
    f = _FIRES.get(obj)
    if f is not None:
        if f.get("lit") is None:
            f["seen"] = tuple(float(v) for v in pos)
        return
    g = _GRENADES.get(obj)
    if g is not None and not g.get("placed") and not g.get("shell"):
        g["seen"] = tuple(float(v) for v in pos)


def ignite_fire(obj: int, at, broadcast) -> bool:
    """The incendiary `obj` caught at `at` (feet level): it burns for
    FIRE_SECONDS. Only the first call counts."""
    with _STATE["lock"]:
        f = _FIRES.get(obj)
        if f is None or f.get("lit") is not None:
            return False
        now = time.monotonic()
        f["lit"], f["at"] = now, tuple(float(v) for v in at)
        ticks = int(FIRE_SECONDS / FIRE_TICK)
        for k in range(ticks + 1):
            _STATE["timers"].append((now + k * FIRE_TICK, lambda: _fire_tick(obj, broadcast)))
        _STATE["timers"].append((now + FIRE_SECONDS, lambda: _fire_out(obj, broadcast)))
    return True


def _fire_tick(obj: int, broadcast) -> None:
    out = []
    with _STATE["lock"]:
        f = _FIRES.get(obj)
        if f is None or f.get("lit") is None or _STATE.get("finished"):
            return
        _hurt_around(obj, f["at"], f, out, broadcast)
    if out:
        broadcast(out)


def _fire_out(obj: int, broadcast) -> None:
    with _STATE["lock"]:
        f = _FIRES.pop(obj, None)
    if f is None or f.get("at") is None:
        return
    broadcast([b"\x99\x01" + struct.pack("<IIII", obj, 1, 0, _now_ms()),
               b"\x8f" + struct.pack("<I3f3ffB", obj, *f["at"], 0.0, 0.0, 0.0, 10.0, 0)])


def fire_state(obj: int, payload: bytes, broadcast) -> None:
    """The thrower's 99 01 <obj> 1 for an incendiary: it caught (where the
    26-byte report says, else where its game last put it)."""
    f = _FIRES.get(obj)
    if f is None or f.get("lit") is not None:
        return
    if len(payload) >= 20:
        at = struct.unpack_from("<3h", payload, 14)
    elif f.get("seen") is not None:
        at = f["seen"]
    elif f.get("path") is not None:
        x, y, z = _path_at(f["path"], time.monotonic() - f["start"], f["hand"])
        at = (x, y - EYE_HEIGHT, z)          # our flight runs at hand height
    else:
        return              # the fallback lights it where our flight ends
    ignite_fire(obj, at, broadcast)


BRING_HOLD_SECONDS = 8.0


def debug_bring(entity: int, distance: float = 400.0) -> bool:
    """Test command `bring [cm]`: the nearest living enemy bot is put
    `distance` cm in front of the player (where they look, else the way
    their last grenade went) and stands still for BRING_HOLD_SECONDS, to
    have a target for a grenade."""
    me = _PLAYERS.get(entity) or {}
    if me.get("pos") is None:
        return False
    if me.get("yaw") is not None:          # where the player looks
        # the player's yaw turns the other way round from the bots' (Oct 22:
        # yaw 0xFD26 while a grenade flew along x +0.07, z +1.0)
        a = me["yaw"] / 65536 * 2 * math.pi
        dx, dz = -math.sin(a), math.cos(a)
    else:
        dx, dz = _STATE.get("last_throw", {}).get(entity, (0.0, 1.0))
    n = math.hypot(dx, dz) or 1.0
    spot = [me["pos"][0] + dx / n * distance, me["pos"][1], me["pos"][2] + dz / n * distance]
    team = me.get("team", 1)
    with _STATE["lock"]:
        live = [(math.hypot(b["pos"][0] - me["pos"][0], b["pos"][2] - me["pos"][2]), e, b)
                for e, b in _STATE["bots"].items()
                if b["hp"] > 0 and b.get("pos") is not None and (b.get("team") != team or _STATE.get("ffa"))]
        if not live:
            return False
        _d, ent, bot = min(live, key=lambda x: x[0])
        bot["pos"] = spot
        bot["path"] = []
        bot["last"] = time.monotonic()
        bot["hold_until"] = time.monotonic() + BRING_HOLD_SECONDS
    _STATE["last_bring"] = {"bot": ent, "spot": [round(v) for v in spot], "me": list(me["pos"]),
                            "yaw": me.get("yaw"), "t": round(time.time(), 2)}
    return True


# Remote bombs, S-mines and claymores (Oct 24). The official server (23 remote bombs
# in the replays, fuse 360000 ms): the thrower's game says where it stuck
# (f5, passed on to everyone) and, on the detonator, 8f <bomb> 00 with the
# spot; the server answered everyone with 99 01 <bomb> 1 and 8f <bomb>
# <where>, and the damage. Ours flew it along a grenade's path and set it off
# on a 10 s fuse of its own; the detonator's 8f then found nothing, so the
# game kept the detonator in hand.
PLACED_EXPLOSIVES = {223, 224, 225}      # REMOTE_BOMB, S_MINE, CLAYMORE
PLACED_KEEP_SECONDS = 600.0


def _placed_expire_later(obj: int, fuse_ms: int) -> None:
    keep = min(max(fuse_ms / 1000.0, 30.0), PLACED_KEEP_SECONDS) + 5.0

    def gone(obj=obj):
        with _STATE["lock"]:
            g = _GRENADES.get(obj)
            if g is not None and g.get("placed"):
                _GRENADES.pop(obj, None)
    _STATE["timers"].append((time.monotonic() + keep, gone))


# Who threw what: the thrower's game then reports its object's states
# (ChangeObjectState 99 01 <obj> <state>: a smoke grenade 0/1/4/6, an
# incendiary 1/3/4, a crossbow bolt 3) and the official server passed each
# on to everyone (all 767 replays: smoke 4 865 times, incendiary 3 1,255,
# bolt 3 211). Ours passed on only knives', mines' and drones'.
THROWN_BY_SECONDS = 120.0


def _note_thrown_by(obj: int, thrower: int) -> None:
    """Called with the lock held."""
    reg = _STATE.setdefault("thrown_by", {})
    now = time.monotonic()
    if len(reg) > 400:
        for k in [k for k, (_e, t) in reg.items() if now - t > THROWN_BY_SECONDS]:
            reg.pop(k, None)
    reg[obj] = (thrower, now)


# The Explosive Knife (Nov 21). Its thrower's game (7 knives): 9b with fuse 10000 (gun_info durationtime), f5 where it stuck (and bb <victim> when it
# stuck in someone), 99 01 <knife> 3, then 99 01 <knife> 1 about 1.2 s later (gun_info triggertime 1200: it goes
# off) and only at 10 s an 8f with where it was then. Ours took the 1 for "our own fuse will show it" and showed and
# hurt at the 10 s 8f: every knife went off 9 s late, at wherever the one it stuck in had walked to. Now the 1 sets it
# off at once: in the one it stuck in (their feet + STUCK_BLAST_UP_CM), else where it stuck; the later 8f is not shown
# again (_SET_OFF). "knife_blast_on_trigger": false = as before.
STICK_TRIGGER_WEAPONS = frozenset({254})       # EXPLOSIVE_KNIFE
STUCK_BLAST_UP_CM = 50.0
# (Dec 12, Secure Point.) A thrower who
# dies before their knife's 1.2 s trigger: their game never sends the 1, so it went off only at the 10 s 8f. Now a stuck
# knife nobody set off goes off KNIFE_FALLBACK_SECONDS after it stuck (mine_triggers); "knife_fallback": false = off.
KNIFE_FALLBACK_SECONDS = 1.8
# (Dec 27) Of 192 explosive knives in the matches of Dec 25 to 27 two went off 6.2 and 9.6 s after the throw, on a line that
# lost packets: the thrower's game had set them off after 1.8 s, but its f5 (where it stuck) came late, at 4.4 and 7.8 s, so
# there was no place yet and the 1 was lost; the f5 then started KNIFE_FALLBACK_SECONDS. Match setting
# "knife_trigger_kept" (off): the 1 is remembered, and the knife goes off as soon as its place is known.


def note_stuck(obj: int, at) -> None:
    """The f5 of a thrown explosive of STICK_TRIGGER_WEAPONS: where it stuck."""
    with _STATE["lock"]:
        g = _GRENADES.get(obj)
        if g is not None and int(g.get("weapon") or 0) in STICK_TRIGGER_WEAPONS and g.get("stuck_at") is None:
            if all(math.isfinite(float(v)) for v in at):
                g["stuck_at"] = tuple(float(v) for v in at)
                g["stuck_t"] = time.monotonic()


def note_stuck_victim(obj: int, ent: int) -> None:
    """The bb of a thrown explosive of STICK_TRIGGER_WEAPONS: whom it stuck in."""
    with _STATE["lock"]:
        g = _GRENADES.get(obj)
        if g is not None and int(g.get("weapon") or 0) in STICK_TRIGGER_WEAPONS:
            g["stuck_in"] = int(ent)


def _stuck_spot(g: dict):
    """Where a stuck explosive is now (call with the lock held): in its victim if it has one, else where it stuck."""
    ent = g.get("stuck_in")
    if ent is not None:
        bot = _STATE["bots"].get(ent)
        pos = bot.get("pos") if bot is not None and bot.get("hp", 0) > 0 else None
        if pos is None and bot is None:
            pos = (_PLAYERS.get(ent) or {}).get("pos")
        if pos is not None:
            return (float(pos[0]), float(pos[1]) + STUCK_BLAST_UP_CM, float(pos[2]))
    return g.get("stuck_at")


def thrown_object_state(payload: bytes, sender: int | None, broadcast) -> bool:
    """Client 99 01 <obj> <state> [16 bytes] for a thrown object of the
    sender's: everyone gets 99 01 <obj> <state> <u32 0> <u32 ms>, and with
    the 16 bytes (a 26-byte report: where it is) u32 0 and those too, as
    the official 38-byte one. State 1 (it went off) comes from our own
    fuse for grenades, so it isn't sent twice."""
    if len(payload) < 10 or payload[1] != 1:
        return False
    obj, state = struct.unpack_from("<II", payload, 2)
    with _STATE["lock"]:
        got = _STATE.get("thrown_by", {}).get(obj)
        if got is None:
            return False
        if sender is not None and current_entity(got[0]) != sender:
            return True
        ours = obj in _GRENADES and not _GRENADES[obj].get("placed")
        if state == 1:
            _DECOYS.pop(obj, None)             # a decoy at its end: nothing to remove later
        smoke_state(obj, state)
        heal_state(obj, state)
    if state == 1 and ours:
        spot = g = None
        with _STATE["lock"]:
            g = _GRENADES.get(obj)
            if (g is not None and int(g.get("weapon") or 0) in STICK_TRIGGER_WEAPONS
                    and _STATE.get("knife_blast_on_trigger", True)):
                spot = _stuck_spot(g)
                if spot is not None:
                    _GRENADES.pop(obj, None)
                    _note_set_off(obj, time.monotonic())
                elif _STATE.get("knife_trigger_kept"):
                    g["triggered"] = True              # mine_triggers, once its f5 is here
        if spot is not None:
            broadcast([b"\x99\x01" + struct.pack("<IIII", obj, 1, 0, _now_ms()),
                       b"\x8f" + struct.pack("<I3f3ffB", obj, *spot, 0.0, 0.0, 0.0, GRENADE_ACTIVATE_F, 0)])
            explode_at(obj, spot, broadcast, g)
        return True
    msg = b"\x99\x01" + struct.pack("<IIII", obj, state, 0, _now_ms())
    if len(payload) >= 26:
        msg += bytes(4) + bytes(payload[10:26])
    broadcast([msg])
    if state == 1 and obj in _FIRES:
        fire_state(obj, payload, broadcast)        # an incendiary caught
    return True


def is_placed(obj: int) -> bool:
    return bool(_GRENADES.get(obj, {}).get("placed"))


# S-mines and claymores (Oct 24). The official server (5,800 S-mines and 2,300 claymores in the
# replays): the owner's game arms it (99 01 <mine> 4, passed on to
# everyone); the SERVER sees an enemy come near and sends 99 01 <mine> 5
# <u32 entity> <u32 ms> (no game ever sent a 5); the owner's game then makes
# it jump (S-mine: 99 01 6) and sets it off with 99 01 <mine> 1 <f32>
# <3 x i16 where>, which the server answered with 99 01 1, 8f <mine> <where>
# and the blast. Ours passed none of it on and never sent the 5, so a mine
# lay there doing nothing. The enemy was within ~2-3 m of an S-mine when it
# went (median 206 cm, 90 % within 275) and ~2.5-4 m of a claymore (median
# 241, 90 % within 379).
MINE_TRIGGER = {224: 300.0, 225: 400.0}      # S_MINE, CLAYMORE: cm
# A claymore only goes off for someone in front of it, where its light
# shines. Official, 327 claymore trips: the victim was within 60 degrees of
# the way it was thrown in 95 % (median 17, 90 % within 45); ours tripped it
# all around (Oct 30).
CLAYMORE_HALF_ANGLE = 60.0
MINE_TRIGGER_HEIGHT = 200.0
MINE_ARM_SECONDS = {224: 0.7, 225: 0.2}      # gun_info triggertime, if the arming never came
MINE_FALLBACK_SECONDS = 2.0                  # tripped, and the owner's game never set it off


def _state_msg(obj: int, state: int, ent: int = 0) -> bytes:
    return b"\x99\x01" + struct.pack("<IIII", obj, state, ent, _now_ms())


def _blast_msg(obj: int, at, rot=(0.0, 0.0, 0.0)) -> bytes:
    return b"\x8f" + struct.pack("<I3f3ffB", obj, *(float(v) for v in at), *(float(v) for v in rot), 0.0, 0)


# Which way a claymore's blast goes (Nov 28). The 3 f32 after the blast's place in 8f are the claymore's turn (pitch, yaw, roll
# in degrees); the game draws the blast that way. Official, 356 claymore 8f in the replays: never zero, and in
# 98 of the 100 with the owner's armed report (99 01 <mine> 4 with 16 bytes: u32, 3 x i16 where, 3 x i16 turn,
# x 360/65536) exactly that turn; the server passed that report on whole (38 bytes). Ours sent 0, 0, 0 (the
# blast always faced one world direction) and cut the report to 18 bytes. The turn now comes from that report,
# else from the throw's direction (yaw = -atan2(x, z), as the official ones show). "claymore_blast_turn": false =
# as before.
def _turn_of(raw) -> tuple:
    return tuple(((int(v) + 32768) % 65536 - 32768) * 360.0 / 65536.0 for v in raw)


def _claymore_turn(g: dict):
    if g.get("weapon") != CLAYMORE or not _STATE.get("claymore_blast_turn", True):
        return (0.0, 0.0, 0.0)
    if g.get("turn") is not None:
        return g["turn"]
    f = g.get("facing")
    if f is None:
        return (0.0, 0.0, 0.0)
    return (0.0, -math.degrees(math.atan2(f[0], f[1])), 0.0)


def remove_mines_of(owner: int) -> list[bytes]:
    """A player's S-mines and claymores go when they respawn: the official
    server removed them with RemoveFieldObject b8 <mine> 00 <f32 10.0> at the
    owner's resurrection (2,058 of 2,464 removals at the very moment of the
    owner's bd, nearly all the rest after their death; 400 replays). Ours
    kept them for good: a report (Oct 25).
    Remote bombs too: a remote bomb still in place went the same way at its
    owner's respawn (95 of 95 removals in 606 official remote bombs, 0-39 ms
    after the bd); ours stayed, and the new life's detonator couldn't set it
    off (Oct 26). And a decoy still going
    (see DECOY)."""
    out = []
    with _STATE["lock"]:
        for obj, g in list(_GRENADES.items()):
            if (g.get("placed") and g.get("weapon") in PLACED_EXPLOSIVES
                    and current_entity(g.get("thrower")) == current_entity(owner)):
                _GRENADES.pop(obj, None)
                out.append(b"\xb8" + struct.pack("<IBf", obj, 0, 10.0))
        now = time.monotonic()
        for obj, (thrower, t) in list(_DECOYS.items()):
            if now - t > DECOY_SECONDS:
                _DECOYS.pop(obj, None)         # done on its own (1 + 8f)
            elif current_entity(thrower) == current_entity(owner):
                _DECOYS.pop(obj, None)
                _STATE.get("thrown_by", {}).pop(obj, None)   # no more of its states
                out.append(b"\xb8" + struct.pack("<IBf", obj, 0, 10.0))
    return out


def shoot_decoy(payload: bytes, sender: int | None, enemies, broadcast, drone_hit=None) -> bool:
    """Client 97 <u32 shooter> <u32 decoy> <u16 weapon> ...: an enemy's
    bullet hit a decoy grenade. An earlier decision (the owner, Nov 1, a player):
    it goes, as S-mines and claymores do, with RemoveFieldObject b8 <decoy>
    00 <f32 10.0> (how the official server ended a decoy at its thrower's
    respawn). The official server left it standing, but the game does report
    the hit (1 of 161 official decoys was shot: 97 01f4 0315). The thrower's
    own and teammates' shots don't count. "decoy_shootable": false (login_flow)
    turns it off. False when the object isn't a live decoy.
    A drone of the sender's (a Flytrap's laser: 97 <flytrap> <decoy> 9118,
    whose game aims at decoys, as a player's clip shows) counts as the
    sender's shot; drone_hit(drone) is called after it takes one out."""
    if len(payload) < 11:
        return False
    shooter, obj = struct.unpack_from("<II", payload, 1)
    drone = None
    with _STATE["lock"]:
        got = _DECOYS.get(obj)
        if got is None:
            return False
        thrower, t = got
        if time.monotonic() - t > DECOY_SECONDS:
            _DECOYS.pop(obj, None)
            return True
        if sender is not None and shooter != sender:
            by, via = drone_shooter(shooter)
            if via is None or by != sender:
                return True                  # someone else's report: not this sender's to make
            shooter, drone = sender, via     # the sender's own drone (a Flytrap's laser)
        owner = current_entity(thrower)
        if shooter == owner or (enemies is not None and not enemies(shooter, owner)):
            return True                  # the thrower's or a teammate's shot: it stays
        _DECOYS.pop(obj, None)
        _STATE.get("thrown_by", {}).pop(obj, None)
    broadcast([b"\xb8" + struct.pack("<IBf", obj, 0, 10.0)])
    if drone is not None and drone_hit is not None:
        try:
            drone_hit(drone)
        except Exception:
            pass
    return True


def mine_stuck(obj: int, at) -> None:
    """The owner's f5: where the mine or remote bomb lies. A remote bomb's
    place was never kept (only the mines' were), so one that was shot blew
    up where the shot came from (Nov 13)."""
    with _STATE["lock"]:
        g = _GRENADES.get(obj)
        if g is not None and g.get("placed") and g.get("weapon") in PLACED_EXPLOSIVES:
            g["at"] = tuple(float(v) for v in at[:3])
            if g.get("weapon") in MINE_TRIGGER:
                g.setdefault("stuck_t", time.monotonic())


def mine_state(payload: bytes, sender: int | None, broadcast) -> bool:
    """Client 99 01 <mine> <state> from the mine's owner. Returns False when
    it is not one of our mines."""
    if len(payload) < 10 or payload[1] != 1:
        return False
    obj, state = struct.unpack_from("<II", payload, 2)
    with _STATE["lock"]:
        g = _GRENADES.get(obj)
        if g is None or not g.get("placed") or g.get("weapon") not in MINE_TRIGGER:
            return False
        if sender is not None and current_entity(g["thrower"]) != sender:
            return True                  # someone else's mine: nothing
        extra = b""
        if state == 4:
            g["armed"] = True
            if len(payload) >= 26:
                extra = bytes(4) + bytes(payload[10:26])      # passed on whole, as the official server did
                raw = struct.unpack_from("<3h", payload, 20)
                if any(raw):
                    g["turn"] = _turn_of(raw)
        if state != 1:
            broadcast([_state_msg(obj, state) + (extra if _STATE.get("claymore_blast_turn", True) else b"")])
            return True
        at = g.get("at")
        if len(payload) >= 20:
            pos = struct.unpack_from("<3h", payload, 14)
            if any(pos):
                at = tuple(float(v) for v in pos)
        _GRENADES.pop(obj, None)
    _set_off(obj, at, g, broadcast)
    return True


def shot_end(payload: bytes):
    """Where a client 97's shot ended (start + direction x distance), or
    None without a usable distance."""
    if len(payload) < 51:
        return None
    start = struct.unpack_from("<3f", payload, 11)
    direction = struct.unpack_from("<3f", payload, 23)
    dist = struct.unpack_from("<f", payload, 47)[0]
    if not all(math.isfinite(v) for v in start + direction + (dist,)) or not 0.0 < dist < 100000.0:
        return None
    return tuple(start[i] + direction[i] * dist for i in range(3))


def shoot_placed(payload: bytes, sender: int | None, enemies, broadcast) -> bool:
    """Client 97 <u32 shooter> <u32 object> <u16 weapon> <3 f32 where the
    shot came from> <3 f32 direction> <3 f32> <f32 distance> ...: the shooter's
    game hit a placed remote bomb,
    S-mine or claymore (the same message as a hit on a drone). The official
    server set it off: S 97 <object> <hit point> <direction> f32 0 (HP left)
    <shooter> <weapon> u32 0, then 99 01 <object> 1, 8f and the blast, the
    kills going to the mine's owner (19/80.rep and 20/85.rep: an
    S-mine shot, its owner and the shooter killed by it). Ours took the hit
    for a drone, found none and did nothing: a report (Oct 25). Returns False when the
    object isn't a placed explosive."""
    if len(payload) < 35:
        return False
    shooter, obj, weapon = struct.unpack_from("<IIH", payload, 1)
    hit = struct.unpack_from("<3f", payload, 11)
    direction = struct.unpack_from("<3f", payload, 23)
    with _STATE["lock"]:
        g = _GRENADES.get(obj)
        if g is None or not g.get("placed") or g.get("weapon") not in PLACED_EXPLOSIVES:
            return False
        if sender is not None and shooter != sender:
            return True
        owner = current_entity(g["thrower"])
        if shooter != owner and enemies is not None and not enemies(shooter, owner):
            return True                  # a teammate's mine: it stays
        if not all(math.isfinite(v) for v in hit + direction):
            return True
        _GRENADES.pop(obj, None)
    # where it lies (its f5), else where the shot ended: the first point is
    # the shot's start, the shooter's own gun (official recordings, 14 shot
    # mines: start + direction x distance came within 3-90 cm of where the
    # mine lay, the start itself 3.5-33 m away)
    at = g.get("at") or shot_end(payload) or hit
    broadcast([b"\x97" + struct.pack("<I3f3ffIHI", obj, *hit, *direction, 0.0, shooter, weapon, 0)])
    _set_off(obj, at, g, broadcast)
    return True


# A thrown grenade that's shot goes off (Nov 13). Official, 47 gun shots on thrown grenades in
# 52 recordings (frags, Semtex, incendiaries, a decoy, an EMP Launcher
# round): the shooter's game sent C 97 <shooter> <grenade> <gun> ... and
# the server answered within the second with S 97 <grenade> ... 0 HP (28 of
# 47), 99 01 <grenade> 1 and its 8f, last byte 0: the blast, as at its fuse.
# Ours took the 97 for a hit on a drone, found none, and the grenade flew on.
# The 97's first point is the shot's start; the grenade is where the shot
# ended. "shoot_thrown": false = as before.
def shoot_thrown(payload: bytes, sender: int | None, enemies, broadcast) -> bool:
    """Client 97 naming a thrown grenade, launcher round or incendiary of
    ours: set off where the shot hit it. False when the object isn't one."""
    if len(payload) < 35:
        return False
    shooter, obj, weapon = struct.unpack_from("<IIH", payload, 1)
    if weapon == FLYTRAP_LASER:
        return False                     # the Flytrap's interception (intercept)
    hit = struct.unpack_from("<3f", payload, 11)
    direction = struct.unpack_from("<3f", payload, 23)
    with _STATE["lock"]:
        g = _GRENADES.get(obj)
        f = _FIRES.get(obj) if g is None else None
        it = g if g is not None else f
        if (it is None or it.get("placed") or it.get("shell")
                or (f is not None and f.get("lit") is not None)):
            return False
        if sender is not None and shooter != sender:
            return True
        owner = current_entity(it["thrower"])
        if shooter != owner and enemies is not None and not enemies(shooter, owner):
            return True                  # a teammate's grenade: it flies on
        if not all(math.isfinite(v) for v in hit + direction):
            return True
        if g is not None:
            _GRENADES.pop(obj, None)
            _note_set_off(obj, time.monotonic())
    at = shot_end(payload) or hit
    broadcast([b"\x97" + struct.pack("<I3f3ffIHI", obj, *hit, *direction, 0.0, shooter, weapon, 0)])
    if f is not None:
        ignite_fire(obj, at, broadcast)
        return True
    flt = GRENADE_ACTIVATE_F if int(g.get("weapon") or 0) < 9000 else 0.0
    broadcast([b"\x99\x01" + struct.pack("<IIII", obj, 1, 0, _now_ms()),
               b"\x8f" + struct.pack("<I3f3ffB", obj, *(float(v) for v in at), 0.0, 0.0, 0.0, flt, 0)])
    explode_at(obj, at, broadcast, g)
    return True


# The Flytrap (drone 34, laser 9118) shoots enemy grenades out of the air.
# Its owner's game reports each laser hit as C 97 <flytrap> <grenade> 9118
# <3 f32 laser start> <3 f32 direction> <3 f32 back to the start> <f32
# length> ..., and the official server answered (27 grenades in the
# replays: frags, Semtex, flash, incendiary, explosive knife), to everyone:
#   S 97 <grenade> <start> <direction> f32 0 <owner> u16 9118 u32 0
#   S 99 01 <grenade> 1
#   S 8f <grenade> <3 f32 where> <3 f32> f32 0, u8 1   (1: gone, no blast)
# and the owner got RewardInfo cd 41/81, +10, and their ContributionPoint
# first. The grenade never went off. Ours took the hit for a hit on a drone,
# found none and did nothing, so the grenade flew on and blew up (Oct 27,
# a player's video).
FLYTRAP_LASER = 9118
REWARD_INTERCEPT = (41, 81)
INTERCEPT_POINTS = 10


def intercept(payload: bytes, owner: int, enemies=None):
    """C 97 from a Flytrap's owner naming a grenade in flight: the grenade is
    gone (no blast, no fire) and the messages for everyone are returned; []
    for a teammate's grenade or a bad message, None when the object is not a
    grenade of ours in flight (then it may be a drone)."""
    if len(payload) < 51:
        return None
    obj = struct.unpack_from("<I", payload, 5)[0]
    weapon = struct.unpack_from("<H", payload, 9)[0]
    start = struct.unpack_from("<3f", payload, 11)
    direction = struct.unpack_from("<3f", payload, 23)
    back = struct.unpack_from("<3f", payload, 35)
    length = struct.unpack_from("<f", payload, 47)[0]
    with _STATE["lock"]:
        g = _GRENADES.get(obj)
        f = _FIRES.get(obj) if g is None else None
        k = _THROWN.get(obj) if g is None and f is None else None
        it = g if g is not None else f if f is not None else k
        if (it is None or it.get("placed") or it.get("shell") or (f is not None and f.get("lit") is not None)
                or (k is not None and (k.get("hit") or k.get("landed")))):
            return None
        thrower = current_entity(it["thrower"])
        if thrower == owner or (enemies is not None and not enemies(owner, thrower)):
            return []
        if not all(math.isfinite(v) for v in start + direction):
            return []
        if g is not None:
            _GRENADES.pop(obj, None)
        elif f is not None:
            _FIRES.pop(obj, None)
        else:
            # a throwing knife or tomahawk in flight (Oct 27: a
            # Flytrap fired 44 times at one and nothing happened)
            _THROWN.pop(obj, None)
        _WENT_OFF[obj] = time.monotonic()      # no fallback blast of ours
    note_reported(obj)                          # and no more of our flight
    # where the laser met it: from the start back along the beam's own
    # vector (the official 8f, within a few units, in the cases that fit)
    where = start
    if all(math.isfinite(v) for v in back) and math.isfinite(length) and 0.0 < length < 20000.0:
        where = tuple(start[i] + back[i] * length for i in range(3))
    return [b"\x97" + struct.pack("<I3f3ffIHI", obj, *start, *direction, 0.0, owner, weapon, 0),
            _state_msg(obj, 1),
            b"\x8f" + struct.pack("<I3f3ffB", obj, *where, 0.0, 0.0, 0.0, 0.0, 1)]


CLAYMORE = 225
S_MINE = 224
# (Oct 30) made spring mines hackable too; an earlier decision (the owner,
# Nov 1, a player) took it back out: a spring mine jumps at anyone near it from
# any side, so nobody can get close enough to hack one, which is why the
# original game allowed the claymore alone.
HACKABLE_MINES = (CLAYMORE,)


def hack_mine(obj: int, hacker: int, enemies=None) -> bool:
    """The Hacker perk also takes over enemy claymores ("Hack the enemies
    mounted drones / claymores and take control of them"), and spring mines
    (HACKABLE_MINES): from now on it is the hacker's, tripped by their
    enemies, its kills theirs."""
    with _STATE["lock"]:
        g = _GRENADES.get(obj)
        if (g is None or not g.get("placed") or g.get("weapon") not in HACKABLE_MINES
                or g.get("tripped") is not None):
            return False
        owner = current_entity(g["thrower"])
        if owner == hacker or (enemies is not None and not enemies(hacker, owner)):
            return False
        g["thrower"] = hacker
        g["hacked_from"] = owner
        return True


def _set_off(obj: int, at, g: dict, broadcast) -> None:
    msgs = [_state_msg(obj, 1)]
    if at is not None:
        msgs.append(_blast_msg(obj, at, _claymore_turn(g)))
    broadcast(msgs)
    if at is not None:
        explode_at(obj, at, broadcast, g)


def _mine_victim(g: dict):
    """An enemy (bot or player) close enough to set this mine off, or None."""
    x, y, z = g["at"]
    r = MINE_TRIGGER[g["weapon"]]
    owner = current_entity(g["thrower"])
    team = (_PLAYERS[owner].get("team", 1) if owner in _PLAYERS
            else _STATE["bots"].get(owner, {}).get("team"))
    ffa = _STATE.get("ffa")
    people = [(e, b.get("pos"), b.get("team"), b.get("hp", 0) > 0) for e, b in _STATE["bots"].items()]
    people += [(e, p.get("pos"), p.get("team", 1), not p.get("dead")) for e, p in _PLAYERS.items()
               if p.get("team") != SPECTATOR_TEAM]
    for ent, pos, t, alive in people:
        if not alive or pos is None or ent == owner or (t == team and not ffa):
            continue
        if abs(pos[1] - y) <= MINE_TRIGGER_HEIGHT and math.hypot(pos[0] - x, pos[2] - z) <= r:
            facing = g.get("facing")
            if facing is not None and math.hypot(pos[0] - x, pos[2] - z) > 1.0:
                a = math.degrees(math.atan2(pos[2] - z, pos[0] - x) - math.atan2(facing[1], facing[0]))
                if abs((a + 180.0) % 360.0 - 180.0) > CLAYMORE_HALF_ANGLE:
                    continue            # behind it or to the side
            return ent
    return None


def stalker_victim(owner: int, pos, reach: float):
    """The nearest live enemy of a Stalker's owner (bot or player) within
    reach and in sight of it, or None (drones.stalker_targets)."""
    owner = current_entity(owner)
    with _STATE["lock"]:
        team = (_PLAYERS[owner].get("team", 1) if owner in _PLAYERS
                else _STATE["bots"].get(owner, {}).get("team"))
        ffa = _STATE.get("ffa")
        people = [(e, b.get("pos"), b.get("team"), b.get("hp", 0) > 0) for e, b in _STATE["bots"].items()]
        people += [(e, p.get("pos"), p.get("team", 1), not p.get("dead")) for e, p in _PLAYERS.items()
               if p.get("team") != SPECTATOR_TEAM]
    best = None
    for ent, at, t, alive in people:
        if not alive or at is None or ent == owner or (t == team and not ffa):
            continue
        d = math.dist((float(pos[0]), float(pos[1]), float(pos[2])), (float(at[0]), float(at[1]), float(at[2])))
        if d <= reach and (best is None or d < best[0]) and line_of_sight(pos, at, STALKER_EYE):
            best = (d, ent)
    return best[1] if best else None


def mine_triggers(broadcast) -> None:
    """Called often from the match loop: an enemy near an armed mine trips
    it (99 01 <mine> 5 <entity>); a tripped mine its owner's game never set
    off goes off anyway."""
    now = time.monotonic()
    out, late, knives = [], [], []
    with _STATE["lock"]:
        for obj, g in list(_GRENADES.items()):
            if (not g.get("placed") and g.get("stuck_t") is not None
                    and int(g.get("weapon") or 0) in STICK_TRIGGER_WEAPONS):
                # an explosive knife its thrower's game never set off (they died): at its trigger time + a margin
                if _STATE.get("knife_fallback", True) and (
                        g.get("triggered") or now - g["stuck_t"] >= KNIFE_FALLBACK_SECONDS):
                    spot = _stuck_spot(g)
                    if spot is not None:
                        _GRENADES.pop(obj, None)
                        _note_set_off(obj, now)
                        knives.append((obj, spot, g))
                continue
            if not g.get("placed") or g.get("weapon") not in MINE_TRIGGER or g.get("at") is None:
                continue
            if g.get("tripped") is not None:
                if now - g["tripped"] >= MINE_FALLBACK_SECONDS:
                    late.append((obj, _GRENADES.pop(obj)))
                continue
            if not (g.get("armed") or now - g.get("stuck_t", now) >= MINE_ARM_SECONDS[g["weapon"]]):
                continue
            ent = _mine_victim(g)
            if ent is not None:
                g["tripped"], g["tripped_by"] = now, ent
                out.append(_state_msg(obj, 5, ent))
    if out:
        broadcast(out)
    for obj, g in late:
        _set_off(obj, g.get("at"), g, broadcast)
    for obj, spot, g in knives:
        broadcast([b"\x99\x01" + struct.pack("<IIII", obj, 1, 0, _now_ms()),
                   b"\x8f" + struct.pack("<I3f3ffB", obj, *spot, 0.0, 0.0, 0.0, GRENADE_ACTIVATE_F, 0)])
        explode_at(obj, spot, broadcast, g)


def on_explode(payload: bytes, broadcast) -> bool:
    """Client ObjectActivate 8f for its own grenade: u32 object, u8 state,
    f32, 3 x i16 where it went off, 3 x u16. Returns True if it was one."""
    if len(payload) < 16:
        return False
    obj = struct.unpack_from("<I", payload, 1)[0]
    if obj in _FIRES:
        # the thrower's incendiary at its 7 s fuse: the fire burns on to its
        # own end (official: not passed on); lit here if it never said so
        ignite_fire(obj, struct.unpack_from("<3h", payload, 10), broadcast)
        return True
    with _STATE["lock"]:
        g = _GRENADES.pop(obj, None)
    if g is None:
        # one the server set off already (shot, or caught in a blast): its
        # thrower's game reports it too; not shown a second time
        return obj in _SET_OFF
    at = struct.unpack_from("<3h", payload, 10)
    now = time.monotonic()
    for old in [k for k, t in _WENT_OFF.items() if now - t > 30.0]:
        _WENT_OFF.pop(old, None)
    _WENT_OFF[obj] = now
    # Shown to everyone where the thrower's game says it went off (99 01 <obj>
    # 1, 8f <obj> <spot>), as the official server did for drone shells,
    # contact rounds and grenades: 1,050 frags and Semtex in the replays, the
    # server's 8f a median 11 ms after the thrower's, at its spot. Ours showed
    # a grenade at our own simulated landing point on our fuse, so a sticky
    # stuck to a wall blew up somewhere else (Oct 26).
    # The official 8f's f32 after the 3 f32 (the grenade's turn, from the
    # thrower's 3 u16) is 10.0 for 96% of grenades and launcher rounds (frag,
    # Semtex, flash, stun, smoke, M320, EMP: 3,900 in 60 replays) and 0.0
    # for drone shells; ours sent 0.0 for all (Oct 27, the owner).
    f = GRENADE_ACTIVATE_F if int(g.get("weapon") or 0) < 9000 else 0.0
    turn = _claymore_turn(g)                 # a claymore's 8f: its turn (0, 0, 0 for the rest)
    broadcast([b"\x99\x01" + struct.pack("<IIII", obj, 1, 0, _now_ms()),
               b"\x8f" + struct.pack("<I3f3ffB", obj, *(float(v) for v in at), *turn, f, 0)])
    explode_at(obj, at, broadcast, g)
    return True


GRENADE_ACTIVATE_F = 10.0

# A bot's launcher round (Nov 11): its shot was a bullet of ours, with a
# bullet's Attack. Now it flies as a player's does: S 9b <u16 gun> <u32
# round> <from, two angles and roll, direction, 16 zero bytes> 01 <u32
# 15000> <u32 bot> 00 00 (the official layout, 14 EMP rounds), and goes off
# where it was aimed after its flight (official: ~3,700 cm/s, 1,083 cm in
# 294 ms, 498 in 134 ms) with 99 01 <round> 1 + 8f, its blast hurting as a
# player's does (the EMP kind 0x08 in the Attack: the EMP effect, on the
# death cam too). A miss lands BOT_ROCKET_MISS_CM off the target.
# "bot_launcher_rounds": false = the bullet as before.
LAUNCHER_ROUNDS = frozenset({198, 249})        # WOLVERINE (EMP Launcher), WOLVERINE_EVENT (Rocket Battle)
# The Metal Reaper's rockets (Nov 15; ours only ever fired its Microgun 9101, all
# its kills that day). Its behaviour in the game's ai_behavior.xml
# (takeover_metalreaper) picks at random between "attack type=rocket
# count=2-3" and "attack type=range1 count=30-50": its DART (9100, the
# npc_property's secondary: 100 damage, 30 at the edge, 2-4 m) or the
# Microgun. A Takeover Reaper (bot "reaper_rockets") fires a DART burst for
# REAPER_ROCKET_CHANCE of its bursts, each a launcher round with its blast.
REAPER_ROCKET_GUN = 9100
REAPER_ROCKET_CHANCE = 0.5
REAPER_ROCKET_COUNT = (2, 3)
REAPER_ROCKET_GAP = (0.6, 0.9)                  # s between two of a burst (its fire_rate is 500 ms)
BOT_ROCKET_SPEED = 3700.0
BOT_ROCKET_MAX_FLIGHT = 3.0
# The DART flies slower (Nov 15): official, the Metal Reaper scorestreak's
# 213 DART flights in the recordings, 9b to its 8f, 1,967 cm/s (median; 10 %
# under 350, 90 % under 2,335), up to 4 s (its gun_info durationtime 4000,
# also the 9b's fuse there). Ours flew it at the EMP Launcher's 3,700 and
# set it off long before the rocket the players' games drew got there.
# (weapon -> (cm/s, longest flight s, 9b fuse ms)); "reaper_dart_speed": false = as the others.
ROUND_FLIGHT = {REAPER_ROCKET_GUN: (1967.0, 4.0, 4000)}
# Still never seen flying (Nov 15): the game draws a DART
# from the Metal Reaper scorestreak's own pods (fire_pos_type bone, the 9b's
# firer being that drone), and an NPC character has no such pods. Its 9b now
# names the Rocket Battle launcher's rocket (249, the launcher round a bot's 9b draws), started REAPER_ROCKET_UP cm up
# (the official DARTs left the Reaper about 2.6 m above its feet); the blast,
# the damage and the kill stay the DART's. "reaper_rocket_look": 0 = 9100.
REAPER_ROCKET_LOOK = 249
REAPER_ROCKET_UP = 260.0
BOT_ROCKET_MISS_CM = (300.0, 500.0)
BOT_MISS_RING_CM = (70.0, 150.0)      # a missed bullet passes this far beside the target's middle (bot_miss_ring)


def bot_launcher_round(ent: int, src, dst, aim_h: float, weapon: int, now: float, tcp: list, broadcast) -> int:
    """A bot fires a launcher round from src at dst (feet positions; aim_h
    the height aimed at): the round's 9b goes into tcp, its blast after the
    flight. Returns the round's id. Call with the lock held."""
    obj = new_object()
    look = weapon
    up = EYE_HEIGHT
    if weapon == REAPER_ROCKET_GUN and _STATE.get("reaper_rocket_look", REAPER_ROCKET_LOOK):
        look, up = int(_STATE.get("reaper_rocket_look", REAPER_ROCKET_LOOK)), REAPER_ROCKET_UP
    sx, sy, sz = float(src[0]), float(src[1]) + up, float(src[2])
    tx, ty, tz = float(dst[0]), float(dst[1]) + aim_h, float(dst[2])
    d = (tx - sx, ty - sy, tz - sz)
    n = math.sqrt(sum(v * v for v in d)) or 1.0
    u = tuple(v / n for v in d)
    pitch = math.degrees(math.asin(max(-1.0, min(1.0, u[1]))))
    yaw = math.degrees(-math.atan2(u[0], u[2]))
    body = struct.pack("<9f", sx, sy, sz, pitch, yaw, 0.0, *u) + bytes(16)
    _GRENADES[obj] = {"thrower": ent, "weapon": weapon, "t": now, "shell": True, "bot_round": True}
    rate = float(_STATE.get("reaper_rocket_damage_rate") or 1.0)
    if weapon == REAPER_ROCKET_GUN and rate != 1.0 and rate > 0:
        # a Takeover Reaper's DART hits softer (login_flow "takeover_reaper_rocket_damage", a player Nov 20)
        _GRENADES[obj]["damage_of"] = lambda d, w=weapon, r=rate: explosive_damage(w, d) * r
    speed, longest, fuse = BOT_ROCKET_SPEED, BOT_ROCKET_MAX_FLIGHT, 15000
    if weapon in ROUND_FLIGHT and _STATE.get("reaper_dart_speed", True):
        speed, longest, fuse = ROUND_FLIGHT[weapon]
    tcp.append(b"\x9b" + struct.pack("<HI", look, obj) + body + b"\x01"
               + struct.pack("<II", fuse, ent) + b"\x00\x00")
    at = (tx, ty, tz)

    def boom(obj=obj, at=at):
        with _STATE["lock"]:
            g = _GRENADES.pop(obj, None)
        if g is None:
            return
        _WENT_OFF[obj] = time.monotonic()
        broadcast([b"\x99\x01" + struct.pack("<IIII", obj, 1, 0, _now_ms()),
                   b"\x8f" + struct.pack("<I3f3ffB", obj, *at, pitch, yaw, 0.0, 0.0, 0)])
        explode_at(obj, at, broadcast, g)
    _STATE["timers"].append((now + min(longest, n / speed), boom))
    return obj


SHELL_EXPIRE_SECONDS = 15.0     # a shell whose landing never came is forgotten

# Bots throw frag grenades (Nov 29, a player Nov 25; the owner's
# board pick: grenades). At the start of a burst, a bot whose enemy (a player or a bot) is
# BOT_GRENADE_RANGE away, about level with it, with no teammate within BOT_GRENADE_CLEAR of that spot, throws a
# frag instead of shooting, with BOT_GRENADE_CHANCE, at most once every BOT_GRENADE_COOLDOWN and
# BOT_GRENADE_PER_LIFE times a life. The throw is a player's own (on_throw: the 9b to everyone, our flight, and
# the blast at the fuse where the flight ends, as for a player whose game doesn't report it), lobbed on the low arc
# that lands at the enemy's feet (THROW_SPEED; a level throw reaches ~18 m), its fuse the flight plus
# BOT_GRENADE_ROLL. Not where the room bans grenades (Weapon options), nor in Melee-only rooms.
# match_settings "bot_grenades" (off unless set).
BOT_GRENADE = 220               # FRAG_GRENADE
BOT_GRENADE_RANGE = (700.0, 1700.0)
BOT_GRENADE_LEVEL = 250.0       # cm up or down
BOT_GRENADE_CLEAR = 600.0
BOT_GRENADE_CHANCE = 0.15
BOT_GRENADE_COOLDOWN = 25.0
BOT_GRENADE_PER_LIFE = 2
BOT_GRENADE_ROLL = 0.7
BOT_GRENADE_FUSE_MS = 2700        # the frag's gun_info durationtime ("bot_grenade_fuse_ms": 0 = flight + roll, as before)
# (Dec 3: bots threw frags in Team Sniper and Gun Game) only in the modes where players carry frags too:
# Team Deathmatch, Free For All, Search and Destroy (all three), Secure Point, Capture the Flag and their ranked
# versions; never in Sniper, Pistol, Crossbow, Shotgun, Rocketman, Melee, Gun Game or Snowball. login_flow sets
# _STATE["grenade_mode"] per match (match_settings "bot_grenade_modes" = another list).
BOT_GRENADE_MODES = (1, 2, 5, 14, 53, 57, 58, 59, 60)


def _grenade_throw(ent: int, src, dst, weapon: int = BOT_GRENADE):
    """The 64-byte UseThrowWeapon a bot at src (feet) throws at dst (feet) with, or None out of reach."""
    hx, hy, hz = float(src[0]), float(src[1]) + EYE_HEIGHT, float(src[2])
    dx, dz = float(dst[0]) - hx, float(dst[2]) - hz
    d = math.hypot(dx, dz)
    k = d * GRAVITY / (THROW_SPEED * THROW_SPEED)
    if d < 1.0 or k >= 1.0:
        return None
    th = 0.5 * math.asin(k)
    if _STATE.get("bot_grenade_ground"):
        # it comes down on the floor at dst, not at the height of the hand (grenade_ground_path)
        dy, v2 = float(dst[1]) + GRENADE_LIES_CM - hy, THROW_SPEED * THROW_SPEED
        root = v2 * v2 - GRAVITY * (GRAVITY * d * d + 2.0 * dy * v2)
        if root < 0.0:
            return None
        th = math.atan((v2 - math.sqrt(root)) / (GRAVITY * d))
    u = (math.cos(th) * dx / d, math.sin(th), math.cos(th) * dz / d)
    flight = d / (THROW_SPEED * math.cos(th))
    full = _STATE.get("bot_grenade_fuse_ms", BOT_GRENADE_FUSE_MS)
    if full:
        # (Dec 16) the frag's own fuse, as a player
        # who throws without cooking it (gun_info durationtime 2,700 ms), and never before it has landed and rolled
        fuse = int(min(6000, max(float(full), (flight + BOT_GRENADE_ROLL) * 1000)))
    else:
        fuse = int(max(1500, min(4000, (flight + BOT_GRENADE_ROLL) * 1000)))      # 0 / false: as before
    pitch = math.degrees(th)
    yaw = math.degrees(-math.atan2(u[0], u[2]))
    body = struct.pack("<9f", hx, hy, hz, pitch, yaw, 0.0, *u) + bytes(16)
    return b"\x9b\x00" + struct.pack("<IH", int(ent), int(weapon)) + body + struct.pack("<I", fuse)


def _bot_grenade(ent: int, bot: dict, target, tpos, dist: float, now: float, broadcast) -> bool:
    """A bot's frag instead of a burst (see above). Call with the lock held; the throw itself runs from the timers.
    True when it threw."""
    import random
    # a Mission NPC throws its own (npc_property throw: the frag) with "mission_npc_grenades" (on unless false)
    npc = int(bot.get("throws") or 0) if _STATE.get("npc_grenades", True) else 0
    if not (_STATE.get("bot_grenades") or npc) or bot.get("melee_only") or bot.get("hp", 0) <= 0:
        return False
    if int(_STATE.get("room_bans") or 0) & ROOM_BAN_LETHAL or room_melee_only(bot):
        return False            # a custom room with Lethal set Unused, or a bot left with only its knife (Dec 16)
    if not npc and not _STATE.get("grenade_mode", False):
        return False
    if not BOT_GRENADE_RANGE[0] <= dist <= BOT_GRENADE_RANGE[1] or abs(tpos[1] - bot["pos"][1]) > BOT_GRENADE_LEVEL:
        return False
    if now < bot.get("grenade_ready", 0.0) or int(bot.get("grenades_thrown", 0)) >= BOT_GRENADE_PER_LIFE:
        return False
    try:
        if room_banned(BOT_GRENADE):
            return False
    except Exception:
        pass
    hands = _STATE.get("bot_throw_hands") is True
    if hands and any(bot.get(k) for k in ("knife", "acting", "switch_subs", "reload_done", "climb", "throwing")):
        return False                                  # its hands are at something else
    bot["grenade_ready"] = now + 3.0                  # (look again in a few seconds)
    if random.random() >= BOT_GRENADE_CHANCE:
        return False
    team = bot.get("team")
    tgt = _STATE["bots"].get(target) or _PLAYERS.get(target) or {}
    if tgt.get("team") == team:
        team = None                                   # everyone for themselves: no teammates to spare
    for e, b in _STATE["bots"].items():
        if e != ent and b.get("hp", 0) > 0 and b.get("pos") is not None and team is not None and b.get("team") == team \
                and math.hypot(b["pos"][0] - tpos[0], b["pos"][2] - tpos[2]) < BOT_GRENADE_CLEAR:
            return False
    for e, p in _PLAYERS.items():
        if p.get("pos") is not None and team is not None and p.get("team") == team and not p.get("dead") \
                and math.hypot(p["pos"][0] - tpos[0], p["pos"][2] - tpos[2]) < BOT_GRENADE_CLEAR:
            return False
    throw = _grenade_throw(ent, bot["pos"], tpos, npc or BOT_GRENADE)
    if throw is None:
        return False
    bot["grenade_ready"] = now + BOT_GRENADE_COOLDOWN
    bot["grenades_thrown"] = int(bot.get("grenades_thrown", 0)) + 1
    _begin_throw(bot, target, tpos, throw, npc or BOT_GRENADE, now, broadcast)
    hook = _STATE.get("audit_log_hook")
    if hook is not None:
        try:
            hook(what="grenade", bot=int(ent), pos=[round(v) for v in bot["pos"]], dist=round(dist))
        except Exception:
            pass
    return True


# A throw takes a bot's hands (Dec 23). Ours sent the thrown grenade alone. No recording has
# an AI player and the original's behaviour files give theirs no throw, so these are the steps of every character's
# throw as the others were sent them (7,015 in 100 recordings, medians; the same for each grenade): its ammo 9c,
# ChangeWeapon 85 to its slot (2 = lethal) with animation 0x416 and ChangeSubAction f3 12; 0.193 s later 13 and 16 (pin
# out, arm back); at 0.616 s 17 (the arm forward); at 0.683 s the grenade (9b); at 1.03 s the gun again (9c, 85, 13, 14)
# and at 1.672 s idle (48). None of the 7,015 fired between the switch and the grenade; the first shot after came 0.84 s
# (p5) after it. Match setting "bot_throw_hands" (off unless set): a bot goes through them, and neither aims, fires,
# reloads nor stabs until its gun is up; one that dies, is knocked down or shocked before the grenade is out throws none.
THROW_STEPS = ((0.0, "take"), (0.193, "pin"), (0.616, "arm"), (0.683, "throw"), (1.03, "gun"), (1.672, "ready"))
THROW_SLOT = 2
THROW_TICK_EARLY = 0.035        # a step within this of now is due (the ticks come 10-60 times a second)


def _begin_throw(bot: dict, target, tpos, throw: bytes, weapon: int, now: float, broadcast) -> None:
    """The bot throws: with "bot_throw_hands" the grenade in its hands first (_throw_tick, from the next tick on)."""
    if _STATE.get("bot_throw_hands") is True:
        bot["throwing"] = {"t": now, "step": 0, "weapon": int(weapon), "target": target,
                           "spot": [float(v) for v in tpos[:3]], "first": throw, "cast": broadcast}
        bot["next_shot"] = now + THROW_STEPS[-1][0]
    else:
        bot["next_shot"] = now + 0.9                   # the throw takes its moment
        _STATE["timers"].append((now, lambda t=throw: on_throw(t, broadcast)))


def _throw_shown(ent: int, weapon: int) -> list[bytes]:
    """The 9c of the grenade in the bot's own slot; [] when that slot holds something else (its hands stay as they are)."""
    got = ammo_sync(ent, THROW_SLOT)
    return got if got and len(got[0]) >= 19 and struct.unpack_from("<H", got[0], 13)[0] == weapon else []


def _throw_gun(ent: int, bot: dict, out: list) -> None:
    """Its gun back in its hands after a throw (or one cut short)."""
    msg = _bot_ammo_msg(ent, bot) if extra("ammo") else None
    out.extend(([msg] if msg else []) + [b"\x85" + struct.pack("<IBIB", ent, int(bot.get("hold_slot", 0)), 0x414, 0),
                                         _sub(ent, 0x13), _sub(ent, 0x14)])


def _throw_stop(ent: int, bot: dict, now: float, out: list, gun: bool = True) -> None:
    """A throw cut short (knocked down, shocked, the match over): no grenade unless it is out already; its gun back
    (gun False: a ladder or the bomb has its hands, and gives the gun back itself)."""
    th = bot.pop("throwing", None)
    if not th:
        return
    if th["step"] <= 3:                               # not thrown: it still has it
        bot["grenades_thrown"] = max(0, int(bot.get("grenades_thrown", 0)) - 1)
    if 0 < th["step"] <= 4 and th.get("shown") and gun:
        _throw_gun(ent, bot, out)
        bot["idle_at"] = now + THROW_STEPS[5][0] - THROW_STEPS[4][0]
    bot["next_shot"] = max(bot.get("next_shot", 0.0), now + THROW_STEPS[5][0] - THROW_STEPS[4][0])


def _throw_aim(ent: int, bot: dict, th: dict) -> bytes:
    """The grenade as it leaves: at where its enemy is now if the bot still sees them in reach, else at where they were."""
    tgt = _STATE["bots"].get(th["target"]) or _PLAYERS.get(th["target"]) or {}
    p = tgt.get("pos")
    if p is not None and not tgt.get("dead") and tgt.get("hp", 1) > 0:
        d = math.hypot(p[0] - bot["pos"][0], p[2] - bot["pos"][2])
        if (BOT_GRENADE_RANGE[0] <= d <= BOT_GRENADE_RANGE[1] and abs(p[1] - bot["pos"][1]) <= BOT_GRENADE_LEVEL
                and line_of_sight(bot["pos"], p)):
            th["spot"] = [float(v) for v in p[:3]]
    return _grenade_throw(ent, bot["pos"], th["spot"], th["weapon"]) or th["first"]


def _throw_tick(ent: int, bot: dict, now: float, out: list) -> bool:
    """The steps of a throw (THROW_STEPS), each when it's due. True while its hands are busy. Call with the lock held."""
    th = bot.get("throwing")
    if not th:
        return False
    if bot.get("climb") or bot.get("acting") or bot.get("stunned_until", 0.0) > now:
        _throw_stop(ent, bot, now, out, not (bot.get("climb") or bot.get("acting")))     # on a ladder, at the bomb, or shocked
        return False
    while th["step"] < len(THROW_STEPS) and now >= th["t"] + THROW_STEPS[th["step"]][0] - THROW_TICK_EARLY:
        what = THROW_STEPS[th["step"]][1]
        th["step"] += 1
        if what == "take":
            th["t"] = now
            _trigger(ent, bot, False, now, out)
            bot.pop("idle_at", None)                  # (no idle in the middle of it)
            ammo = _throw_shown(ent, th["weapon"])
            th["shown"] = bool(ammo)
            if ammo:
                out.extend((ammo if extra("ammo") else [])
                           + [b"\x85" + struct.pack("<IBIB", ent, THROW_SLOT, 0x416, 0), _sub(ent, 0x12)])
        elif what == "pin" and th["shown"]:
            out.extend([_sub(ent, 0x13), _sub(ent, 0x16)])
        elif what == "arm":
            out.append(_sub(ent, 0x17))
        elif what == "throw":
            _STATE["timers"].append((now, lambda t=_throw_aim(ent, bot, th), cast=th["cast"]: on_throw(t, cast)))
        elif what == "gun" and th["shown"]:
            _throw_gun(ent, bot, out)
        elif what == "ready":
            out.append(_sub(ent, SUB_IDLE))
            bot.pop("throwing", None)
            return False
    bot["yaw"] = bot["aim_yaw"] = _yaw_to(bot["pos"], th["spot"])
    bot["pitch_deg"] = _pitch_to(bot["pos"], th["spot"])
    return True


# A bot's snowball can be seen (Nov 15): its throw was a bullet of
# ours. Now each one also goes out as a thrown snowball (9b, gun 252, the
# official thrown-grenade layout with the snowball's durationtime 2700 as
# its fuse), a little lobbed, and is taken away (99 01 <ball> 1) when it
# would have landed. The hit stays the bullet's. "bot_snowball_visible":
# false = the bullet alone.
SNOWBALL_GUN = 252
SNOWBALL_FUSE_MS = 2700
SNOWBALL_SPEED = 1500.0         # cm/s, for when it lands


# The hit of a bot's snowball comes when the ball gets there (Dec 23, a tester: a snowball hits on impact, like a knife or
# an axe). Ours hurt at once, as a bullet does, while the ball was still up to 1.3 s away, and for the 35 of an old table;
# a player's ball does gun_info's 50 near by and 33 from damagerangemax on. Match setting "bot_snowball_impact" (off unless
# set): the bot throws at where its enemy will be (their pace while its arm went back), and a throw that is on target hurts
# them when it lands, for what a player's does, unless they are SNOW_DODGE_CM from where it comes down or behind something
# by then.
SNOW_DODGE_CM = 150.0
SNOW_LEAD_MAX = 700.0            # cm/s: faster than that is somebody else, or a respawn
_SNOW_FLYING: list = _STATE.setdefault("snow_flying", [])


def _snow_lead(bot: dict, target: int, tpos, now: float) -> list:
    """Where the target will be when a ball thrown now gets there."""
    was = (bot.get("snow") or {}).get("was")
    at = [float(v) for v in tpos[:3]]
    if not was or was[0] != target or now - was[1] < 0.2:
        return at
    v = [(at[i] - was[2][i]) / (now - was[1]) for i in range(3)]
    if math.hypot(v[0], v[2]) > SNOW_LEAD_MAX:
        return at
    fly = math.dist(bot["pos"], at) / SNOWBALL_SPEED
    return [at[i] + v[i] * fly for i in range(3)]


def _snow_aimed(ent: int, bot: dict, kind: str, target: int, dst, part: int, now: float) -> None:
    n = math.dist((bot["pos"][0], bot["pos"][1] + EYE_HEIGHT, bot["pos"][2]), (dst[0], dst[1] + 120.0, dst[2]))
    if len(_SNOW_FLYING) < 200:
        _SNOW_FLYING.append({"due": now + n / SNOWBALL_SPEED, "from": ent, "src": list(bot["pos"]), "kind": kind,
                             "target": target, "dst": [float(v) for v in dst[:3]], "part": part, "cm": n,
                             "team": bot.get("team", 0)})


def _snow_land(now: float, tcp: list, tcp_out, respawn) -> None:
    """The balls that have come down. Takes the lock."""
    if not _SNOW_FLYING:
        return
    with _STATE["lock"]:
        due = [b for b in _SNOW_FLYING if now >= b["due"]]
        _SNOW_FLYING[:] = [b for b in _SNOW_FLYING if now < b["due"]]
        for b in due:
            ent, target, part = b["from"], b["target"], b["part"]
            victim = _PLAYERS.get(target) if b["kind"] == "player" else _STATE["bots"].get(target)
            if (not victim or victim.get("pos") is None or victim.get("dead") or victim.get("hp", PLAYER_HP) <= 0
                    or _protected(victim) or math.dist(victim["pos"], b["dst"]) > SNOW_DODGE_CM
                    or not line_of_sight(b["src"], victim["pos"])):
                continue
            dmg = gun_damage(SNOWBALL_GUN, part, b["cm"]) or 35.0
            if b["kind"] == "player" and shield_blocks(target, b["src"], part):
                continue
            dmg = live_damage(target, ent, dmg)
            victim["hp"] = victim.get("hp", PLAYER_HP) - dmg
            note_damage(target, ent)
            if b["kind"] == "player":
                knocked = knock_player(target, ent, SNOWBALL_GUN) if victim["hp"] <= 0 else None
                if SEND_ATTACK_FROM_BOTS and ent in _STATE["bots"]:
                    tcp.append(_bot_attack(target, ent, b["src"], victim["pos"], victim["hp"] if victim["hp"] > 0 else dmg,
                                           part, weapon=SNOWBALL_GUN))
                if knocked is not None:
                    tcp.extend(knocked)
                    continue
                tcp.append(change_hp(target, victim["hp"]))
                if victim["hp"] <= 0:
                    victim["dead"] = True
                    tcp.extend(kill_msgs(target, ent, SNOWBALL_GUN))
                    _add_team_point(b["team"], ent)
                    if RESPAWN:
                        _STATE["timers"].append((now + PLAYER_RESPAWN_SECONDS,
                                                 arm_respawn(target, _player_back(target, tcp_out, respawn))))
            else:
                victim["threat"] = (ent, now)
                tcp.append(change_hp(target, victim["hp"]))
                if victim["hp"] <= 0:
                    _kill_bot(target, ent, SNOWBALL_GUN, now, tcp, tcp_out)


def bot_snowball(ent: int, src, dst, aim_h: float, now: float, tcp: list, broadcast) -> int:
    """The thrown snowball a bot's throw shows (see above). Call with the lock held."""
    obj = new_object()
    sx, sy, sz = float(src[0]), float(src[1]) + EYE_HEIGHT, float(src[2])
    d = (float(dst[0]) - sx, float(dst[1]) + aim_h - sy, float(dst[2]) - sz)
    n = math.sqrt(sum(v * v for v in d)) or 1.0
    lob = min(0.3, n / 8000.0)
    u = (d[0] / n, d[1] / n + lob, d[2] / n)
    m = math.sqrt(sum(v * v for v in u)) or 1.0
    u = tuple(v / m for v in u)
    pitch = math.degrees(math.asin(max(-1.0, min(1.0, u[1]))))
    yaw = math.degrees(-math.atan2(u[0], u[2]))
    body = struct.pack("<9f", sx, sy, sz, pitch, yaw, 0.0, *u) + bytes(16)
    tcp.append(b"\x9b" + struct.pack("<HI", SNOWBALL_GUN, obj) + body + b"\x01"
               + struct.pack("<II", SNOWBALL_FUSE_MS, ent) + b"\x00\x00")

    lands = n / SNOWBALL_SPEED + 0.2
    if _STATE.get("bot_snowball_flight"):
        lands = _snow_flight(obj, (sx, sy, sz), d, n, now, broadcast)

    def gone(obj=obj):
        # (Dec 22) and PickupFieldObject b4, as for a player's ball (login_flow._snowball_gone): 99 01 alone left every
        # ball a bot threw lying in the other games
        broadcast([_state_msg(obj, 1), b"\xb4" + struct.pack("<II", ent, obj)])
    _STATE["timers"].append((now + min(SNOWBALL_FUSE_MS / 1000.0, lands), gone))
    return obj


# The ball flies (Dec 27, a tester). Somebody else's thrown object only moves in a game as the
# server says where it is (AllFieldObjectStateInfo ce; a player's own game reports it, 0x14039e8a0 / 0x1400b8760); a bot's ball
# had no such message, so it hung where it left the hand until it was taken away. With match setting "bot_snowball_flight" (off
# unless set) it goes to where it was thrown in an arc, and is gone where it meets something solid.
SNOW_FLIGHT_STEP = 0.1
SNOW_GONE_AFTER = 0.1


def _snow_flight(obj: int, src, d, n: float, now: float, broadcast) -> float:
    """The ball's places on its way, sent as they come due; the time until it is gone. Call with the lock held."""
    whole = n / SNOWBALL_SPEED
    rise = GRAVITY * whole * whole / 8.0
    grid = _STATE.get("sight3d")

    def at(t):
        s = min(1.0, t / whole) if whole > 0 else 1.0
        return (src[0] + d[0] * s, src[1] + d[1] * s + 4.0 * rise * s * (1.0 - s), src[2] + d[2] * s)
    end, t = whole, 0.0
    while grid is not None and t < whole:
        t += 0.01
        if t > 0.05 and grid.solid_at(at(t)):
            end = max(0.02, t - 0.01)
            break
    times = [k * SNOW_FLIGHT_STEP for k in range(int(end / SNOW_FLIGHT_STEP) + 1)]
    if end - times[-1] > 0.02:
        times.append(end)
    for i, t in enumerate(times):
        _STATE["timers"].append((now + t, lambda i=i, p=at(t): broadcast([object_state(obj, i, p)])))
    return end + SNOW_GONE_AFTER


# A bot's snowball is thrown, not fired (Dec 23). Ours sent a gun's shot with it: ChangeSubAction f3 03 (S_FIRE), the
# trigger f0 and a WeaponFire f1, so the arm never threw. In the game a snowball is a grenade in every respect that
# moves the arm (gun_info 252: slot 2, shoot_type 2 and every arm and frame time the frag's; action_state_ctb.xml: the
# fire key with a throwable in hand is S_THROW_READY, let go S_THROW). No recording has the mode, so the steps are those of
# the 335 frags in 100 recordings thrown by a player who already held one (medians): f3 16 (arm back), 0.44 s later 17 (arm
# forward), 0.07 s later the 9b; 0.35 s after that the next one in hand (9c, ChangeWeapon 85, f3 13, 14; our log of a
# player's snowballs has that ChangeWeapon after each throw too) and at 0.99 s idle (48). No f0, f1 or f3 03 in any of
# them; the next arm back came no sooner than 0.24 s after the 85. Match setting "bot_snowball_throw" (off unless set).
SNOW_ARM_S, SNOW_OUT_S = 0.43, 0.51          # after the arm went back (0.43: a tick before the ball at 10 ticks a second)
SNOW_NEXT_S, SNOW_IDLE_S = 0.35, 0.99        # after the ball left
SNOW_AGAIN_S = SNOW_NEXT_S + 0.24
SNOW_LET_GO_S = 0.15                         # its enemy gone by then: thrown at where they were


def _snow_wind(ent: int, bot: dict, tpos, now: float, out: list) -> bool:
    """A snowball bot with an enemy in sight: the arm back in time for its next throw. False when the ball leaves now."""
    s = bot.get("snow")
    due = bot.get("next_shot", 0.0)
    if s is None:
        if due - now > SNOW_OUT_S + THROW_TICK_EARLY:
            return True
        _trigger(ent, bot, False, now, out)
        bot.pop("idle_at", None)
        bot["snow"] = {"t": now, "spot": [float(v) for v in tpos[:3]], "was": (bot.get("target"), now, [float(v) for v in tpos[:3]])}
        bot["next_shot"] = max(due, now + SNOW_OUT_S)
        out.append(_sub(ent, 0x16))
        return True
    if s.get("thrown") is not None:
        return True                                   # the next one isn't in its hand yet
    if now < due - THROW_TICK_EARLY:
        return True                                   # (someone else by now: it reacts first, _snow_tick)
    s["spot"] = [float(v) for v in tpos[:3]]
    if now < s["t"] + SNOW_OUT_S - THROW_TICK_EARLY:
        return True
    _snow_arm(ent, s, out)
    return False


def _snow_arm(ent: int, s: dict, out: list) -> None:
    if not s.get("arm"):
        s["arm"] = True
        out.append(_sub(ent, 0x17))


def _snow_thrown(bot: dict, now: float) -> None:
    if bot.get("snow"):
        bot["snow"]["thrown"] = now
    bot["next_shot"] = max(bot.get("next_shot", 0.0), now + SNOW_AGAIN_S + SNOW_OUT_S)


def _snow_tick(ent: int, bot: dict, now: float, out: list, broadcast) -> None:
    """The rest of a snowball's throw, each step when it's due. Call with the lock held."""
    s = bot.get("snow")
    if s is None:
        return
    if bot.get("climb") or bot.get("acting") or bot.get("stunned_until", 0.0) > now:
        _snow_stop(ent, bot, now, out, not (bot.get("climb") or bot.get("acting")))
        return
    if s.get("thrown") is None:
        late = now >= s["t"] + SNOW_OUT_S + (0.02 if s.get("arm") else SNOW_LET_GO_S)
        if late or (now >= s["t"] + SNOW_ARM_S - THROW_TICK_EARLY
                    and bot.get("next_shot", 0.0) <= s["t"] + SNOW_OUT_S + THROW_TICK_EARLY):
            _snow_arm(ent, s, out)                    # (one that has someone else to throw at by now holds it a moment)
        if late:
            bot_snowball(ent, bot["pos"], s["spot"], 120.0, now, out, broadcast)
            _snow_thrown(bot, now)
        return
    if not s.get("back") and now >= s["thrown"] + SNOW_NEXT_S - THROW_TICK_EARLY:
        s["back"] = True
        _throw_gun(ent, bot, out)
        bot["idle_at"] = s["thrown"] + SNOW_IDLE_S
    if s.get("back") and now >= s["thrown"] + SNOW_AGAIN_S - THROW_TICK_EARLY:
        bot.pop("snow", None)


def _snow_stop(ent: int, bot: dict, now: float, out: list, hands: bool = True) -> None:
    """A throw cut short (knocked down, shocked, the match over): the ball stays in its hand."""
    s = bot.pop("snow", None)
    if s and hands and not s.get("back"):
        _throw_gun(ent, bot, out)
        bot["idle_at"] = now + SNOW_IDLE_S - SNOW_NEXT_S


# Thrown knives and tomahawks (Oct 24, the owner):
# object -> {"thrower", "weapon", "t", "hit", "landed"}. Kept while they lie
# on the ground to be picked up again (b3 -> b4).
_THROWN: dict = _STATE.setdefault("thrown", {})
THROWN_KEEP_SECONDS = 120.0
# The official server took every thrown knife and tomahawk away itself 20 s
# after the throw, unless its thrower had picked it up (ChangeObjectState
# 99 01 <knife> 1; official, Nov 4: 99:01 at 19.8-20.0 s after the 9b, in
# hits and misses alike, none after a b4). A knife in a body falls when the
# body goes (the thrower's game: fb, then f5 where it lands), and then the
# 99 clears it. Ours never did: knives that hit someone were left hanging
# in the air where the body had been, for the whole match (Nov 4).
# "thrown_remove_seconds" in match settings (0 = never, the old way).
THROWN_REMOVE_SECONDS = 20.0
THROWN_REMOVE_WEAPONS = (226, 227)     # THROWING_KNIFE, THROWING_TOMAHAWK (not the Snowball)
# Crossbow bolts go the same way (Nov 12, a player's report: a newer launcher gives bolts the pickup
# octagon, and ours were never taken away). Official: 987 of 1,020 bolts
# (gun 194) got 99 01 <bolt> 1 19.8-21 s after their 9b, as the knives.
# "bolt_expire": false = bolts stay as before.
BOLT_EXPIRE_WEAPONS = (194, 201)       # CROSSBOW, CROSSBOW_M


# How a thrown knife is taken away (Nov 15, two players: knives
# "didn't despawn" at the respawn, though 99 01 <knife> 1 went out with it;
# the 20 s removal the same). Official, all 261 knife / tomahawk / bolt
# removals in the recordings: 99 01 <knife> 1 and, in the same moment,
# Explode 8f <knife> <where it lay, whole cm> <3 x f32 angles> <f32 10> 00
# (34 bytes) - the 8f is what takes it out of the game. Ours sent the 99
# alone. Where it lay is the thrower's f5 (login_flow.knife_hit, g["at"]).
# "thrown_gone_8f": false = the 99 alone.
THROWN_GONE_RADIUS = 10.0


def _thrown_gone(obj: int, g: dict | None) -> list[bytes]:
    out = [_state_msg(obj, 1)]
    at = (g or {}).get("at")
    if at is not None and _STATE.get("thrown_gone_8f", True):
        out.append(b"\x8f" + struct.pack("<I3f3ffB", obj, *(float(v) for v in at), 0.0, 0.0, 0.0,
                                          THROWN_GONE_RADIUS, 0))
    return out


def _expires(wid: int) -> bool:
    return wid in THROWN_REMOVE_WEAPONS or (wid in BOLT_EXPIRE_WEAPONS and _STATE.get("bolt_expire", True))


def _thrown_expire_later(obj: int, broadcast=None) -> None:
    # only this knife: a new one under the same id (a new match starts the
    # ids over) is not dropped by the old one's timer; it was, and a bolt
    # thrown in the test suite 120 s after an earlier test's knife of that id
    # now and then did no damage
    def gone(obj=obj, t=_THROWN.get(obj, {}).get("t")):
        with _STATE["lock"]:
            g = _THROWN.get(obj)
            if g is not None and g.get("t") == t:
                _THROWN.pop(obj, None)
    _STATE["timers"].append((time.monotonic() + THROWN_KEEP_SECONDS, gone))
    remove_after = _STATE.get("thrown_remove_seconds", THROWN_REMOVE_SECONDS)
    if broadcast is not None and obj in _THROWN:
        _THROWN[obj]["bc"] = broadcast       # for _thrown_on_death's late removal
    if broadcast is None or not remove_after:
        return

    def remove(obj=obj, t=_THROWN.get(obj, {}).get("t")):
        with _STATE["lock"]:
            g = _THROWN.get(obj)
            if g is None or g.get("t") != t:
                return              # picked up (b4), or a new match / a new knife with that id
            _THROWN.pop(obj, None)
        broadcast(_thrown_gone(obj, g))
    _STATE["timers"].append((time.monotonic() + float(remove_after), remove))


# Thrown knives, tomahawks and bolts go when their thrower dies (Nov 14,
# the owner's call on a player's Nov 12): the game offers the pickup only to the life that threw
# it, so after a death they only lay there until the 20 s removal. A change
# from the official server: of 1,274 whose thrower died before they went,
# 1,218 stayed until that removal. One still in flight at the death gets
# THROWN_DEATH_GRACE_S from its throw to land, so its hit still counts.
# "thrown_remove_on_death": false = only the 20 s removal, as official.
THROWN_DEATH_GRACE_S = 1.5


def _thrown_on_death(victim: int, killer: int) -> list[bytes]:
    if not _STATE.get("thrown_remove_on_death", False):
        return []
    out = []
    now = time.monotonic()
    dead = current_entity(victim)
    with _STATE["lock"]:
        for obj, g in list(_THROWN.items()):
            if not _expires(int(g.get("weapon") or 0)) or current_entity(g.get("thrower")) != dead:
                continue
            if g.get("hit") or g.get("landed") or now - float(g.get("t") or 0.0) >= THROWN_DEATH_GRACE_S:
                _THROWN.pop(obj, None)
                out += _thrown_gone(obj, g)
                continue
            bc = g.get("bc")
            if bc is None:
                continue

            def late(obj=obj, g=g, bc=bc):
                with _STATE["lock"]:
                    if _THROWN.get(obj) is not g:
                        return          # picked up, or gone already
                    _THROWN.pop(obj, None)
                bc(_thrown_gone(obj, g))
            _STATE["timers"].append((float(g.get("t") or now) + THROWN_DEATH_GRACE_S, late))
    return out


_STATE.setdefault("death_hooks", {})["thrown"] = _thrown_on_death


# ... and now when their thrower respawns (Nov 15, "Not
# working"): the removal at the death went out (their bolt and
# tomahawk: 99 01 <object> 1 with the KillPlayer, the same message as the
# 20 s removal), yet they stayed in their game. Sent with the respawn
# (login_flow._respawn_everywhere) they go while their thrower is alive
# again. "thrown_remove_at_respawn" (login_flow); with it on, the death
# hook leaves them ("thrown_remove_on_death" default off).
def thrown_left_behind(old: int) -> list[bytes]:
    """99 01 <object> 1 for every knife, tomahawk or bolt the life `old`
    threw that still lies there (call before or after rekey_player)."""
    out = []
    life = current_entity(old)
    with _STATE["lock"]:
        for obj, g in list(_THROWN.items()):
            if not _expires(int(g.get("weapon") or 0)):
                continue
            thrower = g.get("thrower")
            if thrower != old and current_entity(thrower) != life:
                continue
            _THROWN.pop(obj, None)
            out += _thrown_gone(obj, g)
    return out


def knife_attack(target: int, thrower: int, weapon: int, obj: int, at, d1, d2, part: int,
                 hp_left: float, distance: float) -> bytes:
    """Attack bf for a thrown knife (official: part, the hit point and the
    knife's two direction vectors from the thrower's f5, flags 0x400; 66
    bytes, 261 of 261 knife hits). Ours added the knife's id after them: the
    game reads a u32 there (0x140311688) as the source of the hit for the
    victim's damage marker, in place of the attacker (0x1400caf4f), so the
    marker pointed at the knife and not at its thrower."""
    return (b"\xbf" + struct.pack("<IBfII", target, part, max(hp_left, 0.0), 0, thrower)
            + struct.pack("<HfI", weapon, distance, 0x400)
            + struct.pack("<9f", *at, *d2, *d1) + bytes([hit_material(target), hit_kind(weapon, 5)]))


def contact_attack(target: int, thrower: int, weapon: int, at, d1, d2, hp_left: float,
                   distance: float) -> bytes:
    """Attack bf for a grenade that hit someone on its way (official: 66
    bytes, flags 0x400, the hit point and the thrower's two vectors, then
    u8 3 and the damage kind; no object id)."""
    kind = DAMAGE_KIND.get((GUNS.get(weapon) or {}).get("type"), 0x07)
    return (b"\xbf" + struct.pack("<IBfII", target, 2, max(hp_left, 0.0), 0, thrower)
            + struct.pack("<HfI", weapon, distance, 0x400)
            + struct.pack("<9f", *at, *d2, *d1) + bytes([hit_material(target), kind]))


def _expire_later(obj: int) -> None:
    def gone(obj=obj):
        with _STATE["lock"]:
            g = _GRENADES.get(obj)
            if g is not None and g.get("shell"):
                _GRENADES.pop(obj, None)
    _STATE["timers"].append((time.monotonic() + SHELL_EXPIRE_SECONDS, gone))


def reset_projectiles() -> None:
    """A new match: no grenades, shells, knives or salvos left from the last one."""
    with _STATE["lock"]:
        _GRENADES.clear()
        _FIRES.clear()
        _THROWN.clear()
        _DECOYS.clear()
        _HEALS.clear()
        _STATE.pop("salvo", None)
        _STATE.setdefault("rounds_out", {}).clear()       # (roundend.py) nothing of the last match to end


def drone_shell(owner: int, weapon: int, drone: int, shell_obj: int) -> None:
    """A drone's shell (drones.shell): it hurts like a grenade when the
    owner's game reports where it went off; the owner gets the kills, the
    drone is the second killer, the owner is not hurt."""
    with _STATE["lock"]:
        _GRENADES[shell_obj] = {"thrower": owner, "weapon": weapon, "t": time.monotonic(),
                                "via": drone, "shell": True}
        _expire_later(shell_obj)


def player_shell(shooter: int, weapon: int, obj: int) -> None:
    """A player's launcher round (login_flow._player_shell, the EMP
    Launcher): it hurts like a grenade, the shooter too, when the shooter's
    game reports where it went off."""
    with _STATE["lock"]:
        _GRENADES[obj] = {"thrower": shooter, "weapon": weapon, "t": time.monotonic(), "shell": True}
        _expire_later(obj)


def next_id() -> int:
    """The next id for anything in the match: a character (a respawn) or an
    object (dropped gun or magazine, grenade, shell, drone, flag). One
    counter, as on the official server (00.rep: respawns 0x58c, 0x5af, drones
    0x5ad, 0x5b8... in one sequence). Ours kept two, objects from 0x700 and
    characters from 0x2000, and after a few hours the objects reached the
    characters' numbers: Oct 28, a Metal Reaper got 0x3bac, the id
    its caller had had one life before, and the match on Island went to the
    spectator view for both players (a player). Objects also took the
    ids of live bots this way."""
    with _STATE["lock"]:
        n = max(_STATE["serial"], _STATE["object"], ENTITY_BASE) + 1
        _STATE["serial"] = _STATE["object"] = n
        return n


def new_object() -> int:
    return next_id()


def _counted(k) -> bool:
    """An id next_id gave out (the fixed ones, players' slots and the
    recorded bots, are all below ENTITY_BASE)."""
    return isinstance(k, int) and not isinstance(k, bool) and k > ENTITY_BASE


def restart_ids() -> bool:
    """A new match while nobody is left in the last one: next_id starts over
    at ENTITY_BASE, as the official server's ids were small in every match
    (0x5xx). Ours ran on for the server's whole life (one server passed 0x10000 on
    Nov 1, 26 h after a restart). Everything the last match kept under an
    id from the counter goes with it, so no new character or object gets an
    old one's kills, assists, drops or timers. Returns False (nothing done)
    if someone else is in the match after all."""
    with _STATE["lock"]:
        if len(matchstate.MATCH.players) > 1:
            return False
        _STATE["serial"] = _STATE["object"] = ENTITY_BASE
        _STATE.setdefault("join_ids", set()).clear()      # fresh_join_entity: a new match
        for table in (_PIDS, _LAST_PART, _LAST_HIT, _DROPS, _WEAPON_DROPS, _DROP_AMMO, _PICKED, _PICKED_SIDE, _DECOYS,
                      _GRENADES, _WENT_OFF, _FIRES, _REPORTED, _THROWN, _PLAYERS, _RESERVED,
                      _READY_AT,
                      # (Dec 23) the items nobody took: after a Cyborg or Battle Royale match the next match's kill drops
                      # with their numbers gave a grenade, a sight or a drone instead of ammo
                      _DROP_ITEMS, _DROP_MSGS, _DROP_POS, _SET_OFF, _SMOKES, _HEALS, _REGEN_RUNS):
            for k in [k for k in table if _counted(k)]:
                del table[k]
        # thrown_by (object -> thrower) was missed at first: a drone that got
        # an old grenade's id had its state messages taken for that grenade's
        # and swallowed (Nov 1 review of f75aae6f); contact_seen and
        # last_throw are keyed the same way
        for name in ("thrown_by", "contact_seen", "last_throw", "picked_slot"):
            table = _STATE.get(name)
            if isinstance(table, dict):
                for k in [k for k in table if _counted(k)]:
                    del table[k]
        for k in [k for k, v in _RENAMED.items() if _counted(k) or _counted(v)]:
            del _RENAMED[k]
        for k in list(_DAMAGE):
            if _counted(k):
                del _DAMAGE[k]
                continue
            hits = _DAMAGE[k]
            if isinstance(hits, dict):
                for a in [a for a in hits if _counted(a)]:
                    del hits[a]
        # the last match's timers (drops expiring, fires, respawns): they
        # run only while someone plays, so they would go off in this one
        _STATE["timers"].clear()
        return True


def drone_blast(owner: int, weapon: int, drone: int, at, broadcast) -> int:
    """A self-destructing drone went off at `at` (drones.blow_up): blast
    damage with the drone's gun, the drone as the kills' object."""
    g = {"thrower": owner, "weapon": weapon, "t": time.monotonic(), "kill_obj": drone}
    return explode_at(drone, at, broadcast, g)


# Grenade flight. Units look like centimetres with y up: a recorded frag left
# the hand at ~1350 units/s along the throw direction, landed level with the
# hand and rolled on. CE AllFieldObjectStateInfo carries the position as
# whole units (i16), recorded every ~0.1 s.
THROW_SPEED = 1350.0
GRAVITY = 980.0
BOUNCE = 0.3
ROLL = 0.6
STEP = 0.1


def grenade_path(pos, direction, duration):
    x, y, z = pos
    vx, vy, vz = (c * THROW_SPEED for c in direction)
    ground = y
    out, t = [], 0.0
    while t + STEP <= duration:
        t += STEP
        vy -= GRAVITY * STEP
        x, y, z = x + vx * STEP, y + vy * STEP, z + vz * STEP
        if y < ground:
            y = ground
            vy = -vy * BOUNCE
            vx, vz = vx * ROLL, vz * ROLL
        out.append((t, (x, y, z)))
    return out


# A bot's grenade on the ground (Dec 27, a tester). The flight above bounces at the
# height it left the hand, 1.5 m over the floor, and goes through walls: a bot's frag stopped in the air and lay there until it
# went off. A player's own game works its flight out and tells us (_REPORTED); a bot has none. In the recordings a frag comes to
# rest on the floor (hand at y 160, at rest at 80; hand at 653, at rest 515). With match setting "bot_grenade_ground" (off
# unless set) a bot's grenade falls to the floor, bounces off walls and rolls out, on the map's sight grid.
GRENADE_LIES_CM = 5.0
GROUND_STEP = 0.01          # s: 13 cm at most, a voxel of the grid
SKID, ROLL_DRAG = 0.4, 6.0  # what a bounce on the floor leaves of its pace, and 1/s once it rolls: it ends up as far past where it
#                             was thrown as before (1 to 3.7 m), so it hurts as it did
NO_FLOOR_CM = 3000.0        # nothing solid that far down: the grid has a gap there


def grenade_ground_path(pos, direction, duration):
    """grenade_path, on the map as it is."""
    grid = _STATE.get("sight3d")
    x, y, z = (float(v) for v in pos)
    vx, vy, vz = (c * THROW_SPEED for c in direction)
    feet = y - EYE_HEIGHT + GRENADE_LIES_CM
    solid = grid.solid_at if grid is not None else (lambda p: False)
    free = not solid((x, y, z))          # a hand in a wall: until it is out, nothing stops it
    out, t, n = [], 0.0, 0
    per = int(round(STEP / GROUND_STEP))
    while t + STEP <= duration + 1e-9:
        for _ in range(per):
            vy -= GRAVITY * GROUND_STEP
            nx, ny, nz = x + vx * GROUND_STEP, y + vy * GROUND_STEP, z + vz * GROUND_STEP
            hit = solid((nx, ny - GRENADE_LIES_CM, nz))
            if not free:
                free, hit = not hit, False
            if not hit and vy < 0 and ny < feet and (grid is None or grid.floor_below(nx, y, nz, NO_FLOOR_CM) is None):
                hit = True               # no floor known here: as high as the thrower stood
                floor = True
            elif hit:
                floor = solid((x, ny - GRENADE_LIES_CM, z))
            if not hit:
                x, y, z = nx, ny, nz
                continue
            if not floor:                # a wall
                vx, vz = -vx * BOUNCE, -vz * BOUNCE
                y = ny
                continue
            if vy < 0 and -vy < 150.0:   # it rolls
                vy = 0.0
                k = max(0.0, 1.0 - ROLL_DRAG * GROUND_STEP)
                vx, vz = vx * k, vz * k
            else:
                vy = -vy * BOUNCE
                vx, vz = vx * SKID, vz * SKID
            if not solid((nx, y - GRENADE_LIES_CM, nz)):
                x, z = nx, nz
            else:
                vx = vz = 0.0
        n += 1
        t = n * STEP
        out.append((t, (x, y, z)))
    return out


def _i16(v: float) -> int:
    return max(-32768, min(32767, int(round(v))))


def object_state(obj: int, tick: int, pos) -> bytes:
    """CE with one record: u8 mask 0x10, u32 object, u8 tick, f32, 3 x i16
    position, 3 x u16 (rotation), u32 time."""
    return (b"\xce\x10" + struct.pack("<IBf3h3HI", obj, (tick * 11) & 0xFF, 0.0,
                                      _i16(pos[0]), _i16(pos[1]), _i16(pos[2]), 0, 0, 0, _now_ms()))


# A fault in one bot stays that bot's (Dec 24, a security check: 25,000 made-up messages, and the bots stood wrong for everybody).
# The two loops over the bots (combat_tick: they fight, state_inner: they move and are shown) ended at the first exception,
# so whoever came after it in the list neither fought nor was sent, tick after tick, and nothing was logged. Now each bot's turn is
# guarded: the fault goes to _STATE["fault_hook"] (login_flow: the error log, each place once a minute), the bot is put right
# (_mend) and the next one has its turn. Under unittest it is raised as before (_STATE "faults_raise" says otherwise).
def _faults_raise() -> bool:
    want = _STATE.get("faults_raise")
    return "unittest" in sys.modules if want is None else bool(want)


def note_fault(where: str, exc: BaseException) -> None:
    hook = _STATE.get("fault_hook")
    if hook is not None:
        try:
            hook(where, exc)
        except Exception:
            pass


def _sound(v) -> bool:
    return isinstance(v, (int, float)) and math.isfinite(v) and abs(v) < 1e6


def _mend(bot: dict) -> None:
    """A bot whose turn failed: numbers that aren't any out, and what it was about to do forgotten."""
    pos = bot.get("pos")
    if pos is not None and not (len(pos) >= 3 and all(_sound(v) for v in pos[:3])):
        home = bot.get("spawn") or next(iter(_NAV.get("nodes") or []), None)
        bot["pos"] = [float(v) for v in home[:3]] if home else [0.0, 0.0, 0.0]
    if not _sound(bot.get("hp", 0)):
        bot["hp"] = bot_full_hp(bot)
    for k in ("yaw", "aim_yaw", "shown_yaw", "pitch_deg"):
        if bot.get(k) is not None and not _sound(bot[k]):
            bot[k] = 0 if k in ("yaw", "pitch_deg") else None
    bot["path"], bot["target"], bot["push"], bot["last"] = [], None, False, time.monotonic()
    for k in ("threat", "heard", "last_seen", "held", "knife", "throwing", "cover_until", "climb", "climb_to"):
        bot.pop(k, None)


class _turn:
    """with lock, _turn("moves", bot): one bot's turn in a loop over all of them."""
    __slots__ = ("where", "bot")

    def __init__(self, where: str, bot: dict):
        self.where, self.bot = where, bot

    def __enter__(self):
        return self

    def __exit__(self, kind, exc, tb) -> bool:
        if exc is None or not isinstance(exc, Exception) or _faults_raise():
            return False
        note_fault("bot " + self.where, exc)
        try:
            _mend(self.bot)
        except Exception as again:
            note_fault("bot mend", again)
        return True


def run_timers() -> None:
    """Fire due timers (called from the regular player update stream)."""
    now = time.monotonic()
    with _STATE["lock"]:
        due = [t for t in _STATE["timers"] if t[0] <= now]
        _STATE["timers"][:] = [t for t in _STATE["timers"] if t[0] > now]
    for _t, fn in due:
        try:
            fn()
        except Exception as exc:
            note_fault("timer", exc)
    hook = _STATE.get("rounds_hook")          # login_flow._rounds_end: rounds whose shooter's game never ended them
    if hook is not None:
        try:
            hook(now)
        except Exception as exc:
            note_fault("rounds hook", exc)


# ---------------------------------------------------------------------------
# Combat (step 3): bots that see an enemy player stop, face them and fire
# bursts. A shot is shown with WeaponFire F1 sent as if from the bot
# (client layout: u32 shooter, 3 x i16 muzzle position, 3 x i16 impact
# point, 10 bytes) and, when it hits (accuracy from npc_modifier.xml's
# ai_accuracy: easy 5-20 %, normal higher), lowers the player's HP with
# ChangeHP B9. At 0 HP the player gets KillPlayer AE and is brought back
# after PLAYER_RESPAWN_SECONDS by the respawn callback (CharacterResurrection).
BOTS_SHOOT = True
# Search and Destroy (snd.py) turns respawning off: the dead wait for the next
# round, and "paused" in _STATE stops the shooting between rounds.
RESPAWN = True
BURST_SHOTS = (6, 12)         # official low-level players: ~9 a burst
SHOT_INTERVAL = 0.095         # s between shots in a burst (AK-12 ~90 ms)
BURST_PAUSE = (1.1, 2.2)      # s between bursts (official ~1.6 s)
PLAYER_HP = 100.0
PLAYER_RESPAWN_SECONDS = 5.0
EYE_HEIGHT = 150

_PLAYERS = _STATE.setdefault("players", {})   # entity -> {pos, hp, team, t}
_STATE.setdefault("modifier", None)


def note_player(entity: int, pos, team: int = 1) -> None:
    p = _PLAYERS.setdefault(entity, {"hp": PLAYER_HP, "team": team, "dead": False})
    # The round really starts when the player can move (after loading and
    # the start countdown). Each game counts down from when it finished
    # loading, so the bots go once every player in the match has moved
    # (Oct 28, a player's report: the first player to load set them off
    # while slower ones were still counting down, e.g. Oct 29,
    # 17 s apart). A player who never moves holds them at most until
    # LIVE_FALLBACK_SECONDS after the round start.
    now = time.monotonic()
    prev, prev_t = p.get("pos"), p.get("t")
    # A jump faster than anyone runs before the start is the game putting
    # the player somewhere (a spawn, a respawn), not them moving: where they
    # are counts from there (Nov 10).
    teleport = (prev is not None and prev_t is not None and 0.0 <= now - prev_t < 1.0
                and math.hypot(pos[0] - prev[0], pos[2] - prev[2]) > max(START_JUMP_CM,
                                                                          MAX_RUN_SPEED * (now - prev_t) * 1.5))
    if p.get("start") is None or (teleport and not is_live()):
        p["start"] = list(pos)
    elif not is_live() and math.hypot(pos[0] - p["start"][0], pos[2] - p["start"][2]) > 30:
        p["moved"] = True  # horizontal move only: settling onto the ground doesn't count
    anchor = p.get("still_at")
    if anchor is None or math.hypot(pos[0] - anchor[0], pos[2] - anchor[2]) > STILL_CM:
        p["still_at"] = list(pos)           # moved: standing still counts from here
        p["still_since"] = now
    p["pos"] = list(pos)
    p.pop("pos_stale", None)        # this life's own position (zone_holder)
    p["t"] = now
    if not is_live():
        check_ready(now)


MAX_RUN_SPEED = 1200.0       # cm/s: faster than any run or slide is a teleport
START_JUMP_CM = 150.0        # before the start, a jump at least this far is a placement (note_player)


# A respawned real player comes back under a new entity id, as on the
# official server (01.rep: killed as 0x46f, the 8D answer named
# 0x52b and the client moved over to it; others got bd 46f -> 52b). Keeping
# the old id let the client mix the new character up with the dead body:
# ~12-17 s after a respawn it put the player back on the death spot or the
# spawn while they walked (Oct 21 FFA tests).
_RENAMED = _STATE.setdefault("renamed", {})   # old player entity -> next one


def new_player_entity() -> int:
    return next_id()


def rekey_player(old: int, new: int) -> None:
    """Move a player's server-side state from entity old to new."""
    with _STATE["lock"]:
        if old in _PLAYERS:
            _PLAYERS[new] = _PLAYERS.pop(old)
        if old in _PIDS:
            _PIDS[new] = _PIDS.pop(old)
        if old in _LAST_HIT:
            _LAST_HIT[new] = _LAST_HIT.pop(old)
        for d in _DAMAGE.values():           # assists: the hits this player made
            if old in d:
                d[new] = d.pop(old)
        for b in _STATE["bots"].values():
            if b.get("target") == old:
                b["target"] = None
        _RENAMED[old] = new


def claim_entity(entity: int) -> None:
    """A player joins under a slot's entity id: an earlier rename of that id
    in this match (someone who had the slot and respawned) is someone else's.
    Kept, it sent this player's first death to that old character, so the
    player never respawned and the game stayed on the spectator view (Oct 25: players; players leaving and joining a match under
    way in custom rooms)."""
    with _STATE["lock"]:
        _RENAMED.pop(entity, None)


def fresh_join_entity(entity: int) -> int:
    """The id a joining player gets: the slot's own id the first time it is
    handed out in this match, a new one from the counter (next_id) after that.
    The official server never gave a player an id another character had had
    in the match: 358 leaves and 1,296 AddPlayers in 125 recorded matches,
    every joiner's id the next on the counter (a late joiner at 274 s: 0x87f),
    and 17 players who came back got a new one. Ours handed a late joiner the
    slot's id, the one player who had left had had (Nov 15, a player's
    Observatory replay: a player joined as 0x4d1 at 17.6 s and left at
    141.8 s, a player joined as 0x4d1 at 154.3 s, and showed with no name and
    stood still on their spawn on a player's screen while their kills counted)."""
    with _STATE["lock"]:
        used = _STATE.setdefault("join_ids", set())
        if entity in used:
            entity = next_id()
        used.add(entity)
        return entity


def forget_player(entity: int) -> None:
    """Drop a player's server-side state (a re-joining launch's old entity)."""
    with _STATE["lock"]:
        for table in (_PLAYERS, _PIDS, _LAST_HIT, _DAMAGE):
            table.pop(entity, None)


def current_entity(entity: int) -> int:
    """The id a player's character has now (follows respawns)."""
    seen = set()
    while entity in _RENAMED and entity not in seen:
        seen.add(entity)
        entity = _RENAMED[entity]
    return entity


def max_hp(entity: int) -> float:
    """A real player's full health: PLAYER_HP, or what their perks make it
    (login_flow's "max_hp_hook": the Sprint perk's 80, when switched on)."""
    hook = _STATE.get("max_hp_hook")
    if hook is not None:
        try:
            v = hook(entity)
            if v:
                return float(v)
        except Exception:
            pass
    return PLAYER_HP


# Dec 17, a player (the test server): a report. A player brought back to life (reset_player) keeps the last life's position, where they
# died, until the respawn puts them at the spawn (login_flow._respawn_player, "respawn_pos_known") or their game
# reports a state. In between, and for good when a respawn never went out, the zones counted them standing on their
# corpse. "pos_stale" marks that position; zone_holder leaves such a player out, as it does the dead.
def zone_holder(p: dict) -> bool:
    """A player who can stand in a capture zone: alive, HP left, and a position of this life."""
    return (not p.get("dead") and p.get("pos") is not None and not p.get("pos_stale")
            and float(p.get("hp", PLAYER_HP) or 0.0) > 0.0)


def reset_player(entity: int) -> None:
    p = _PLAYERS.setdefault(entity, {"team": 1})
    p["pos_stale"] = p.get("pos") is not None       # the last life's spot until set or reported (zone_holder)
    if p.get("dead") and p.get("dead_at") is not None:
        # a respawn before the mode's respawn_delay (Nov 20, Resource Takeover): login_flow logs it (respawn_early)
        since = time.monotonic() - float(p["dead_at"])
        hook = _STATE.get("early_respawn_hook")
        if hook is not None and since < RESPAWN_DELAY_SECONDS - 0.3:
            try:
                hook(entity, since)
            except Exception:
                pass
    full = max_hp(entity)
    p.update(hp=full, max_hp=full, dead=False, knocked=None, start=None, spawned_at=time.monotonic(), stance=0,
             regen_rates=regen_rates(entity),
             syringes=0,     # a new life brings the syringes back
             ammo=None, ammo_slot=0, ammo_prev=None,   # and full guns (login_flow's magazine tracking)
             slot_guns=None,           # (login_flow's shot count where no magazines are kept)
             life_block=None)          # and the active loadout (a class change kept for it)


def reset_ammo(entity: int) -> None:
    """A new class in the same life (ChangeCharacterSlot): full guns again."""
    with _STATE["lock"]:
        p = _PLAYERS.get(entity)
        if p is not None:
            p["ammo"], p["ammo_slot"], p["ammo_prev"] = None, 0, None
            p["slot_guns"] = None


# where a bot's bullet that hits this part goes, cm above the target's feet
PART_AIM_HEIGHT = {0: 155, 1: 145, 2: 120, 3: 100, 4: 125, 5: 45, 6: 105}


def _fire(bot_ent: int, src, dst, height: float = 120) -> bytes:
    """WeaponFire F1 as the server sends it: 39 bytes (official replays, all
    71,845 of them), the client's 27 plus 12 zero bytes. Ours were 27 until
    Oct 22: the game read 12 bytes past every bot shot, and with 8 bots
    firing it stuttered and showed kills late."""
    def h(v):
        return max(-32768, min(32767, int(v)))
    return (b"\xf1" + struct.pack("<I3h3h", bot_ent, h(src[0]), h(src[1] + EYE_HEIGHT), h(src[2]),
                                  h(dst[0]), h(dst[1] + height), h(dst[2])) + bytes(22))


# Line of sight: the map's walkable area (navmesh) rasterised into 50 cm
# cells (map_walkgrid.json). Walls, buildings and large props are holes in
# it, so a line that crosses LOS_BLOCK_CELLS non-walkable cells in a row, or
# links points on different floors, is treated as blocked.
LOS_BLOCK_CELLS = 1      # 50 cm of non-walkable in a row blocks sight (was 1.5 m: bots shot through walls, Oct 22)
LOS_MAX_HEIGHT_GAP = 250
_GRID: dict = _STATE.setdefault("walkgrid", {})     # kept across hot reloads (see _NAV)

# Maps with a 3D sight grid (sight3d.py, map_sight/<name>.bin, built from
# the map's own meshes) use it instead: the line runs from the looker's eyes
# to the other's head or chest, through the real walls, floors, crates and
# windowsills. On Tower the 2D grid called 54% of the official servers'
# hit lines (shooter's eyes to the spot hit) blocked; the 3D grid 7%.
USE_SIGHT3D = True
SIGHT_TARGET_HEIGHTS = (140.0, 90.0)   # cm above the feet: head standing, chest (or a crouched head)
BLAST_RISE = 25.0                      # a grenade lying on the floor
BLAST_BODY_HEIGHTS = (float(GRENADE_BODY_HEIGHT), 30.0, 150.0)
STALKER_EYE = 40.0                     # a ground drone's camera


def set_walkgrid(grid: dict | None) -> None:
    import base64
    _GRID.clear()
    _STATE["sight3d"] = None             # set_sight() after this, for the same map
    if grid:
        _GRID.update(grid)
        _GRID["data"] = base64.b64decode(grid["bits"])


# Nov 29 (20 h: "bot setup: path checks" p50 ~200 ms, up to 270 ms, every match
# start): the prunes below give the same graph every time for the same map graph, grid, climbs and settings,
# so the result is kept for the last NAV_PRUNED_KEPT maps and a later match on one of them gets a copy of it
# (nodes and links copied: the press and lift heights change nodes in place). The key holds the very
# objects it came from (the loaded file's graph, the grid, weakly) and the climbs' value, so a changed file or grid
# is a miss.
# "nav_prune_cache": false = every match prunes again.
NAV_PRUNED_KEPT = 40             # (a graph is 0.1-1 MB; 25 maps rotate on one server)
_NAV_PRUNED: list = _STATE.setdefault("nav_pruned", [])     # [(key, objects, snapshot)], newest last


def _nav_prune_key(name, grid):
    nodes = _NAV.get("nodes")
    objs = (nodes, _NAV.get("edges"), _grid_ref(grid))
    climbs = _STATE.get("climbs")
    pm = (_STATE.get("nav_pocket_max_maps") or {}).get(str(_STATE.get("map_name")))
    key = (str(name), str(_STATE.get("map_name")), len(nodes or ()), bool(USE_SIGHT3D),
           bool(_STATE.get("nav_air_prune", True)), repr(_STATE.get("grounded_max_drop")), _air_up_on(),
           bool(_STATE.get("ramp_floor_check", True)), repr(pm), bool(_STATE.get("nav_inside_pockets", True)),
           bool(_STATE.get("nav_extra_wall_check", True)), repr(_STATE.get("nav_extra_float_drop", EXTRA_FLOAT_DROP)),
           bool(_STATE.get("nav_edge_pull", True)), bool(_STATE.get("nav_ground_drops", False)),
           None if climbs is None else frozenset(climbs))
    return key, objs


def _nav_snapshot(src: dict | None = None) -> dict:
    """A copy of the nav graph (of src, else _NAV) whose nodes and links can change without touching it."""
    out = {}
    for k, v in (_NAV if src is None else src).items():
        if k == "nodes":
            out[k] = [list(n) for n in v]
        elif k == "edges":
            out[k] = [list(e) for e in v]
        elif isinstance(v, list):
            out[k] = list(v)
        elif isinstance(v, dict):
            out[k] = dict(v)
        else:
            out[k] = v
    return out


def _grid_ref(grid):
    """The grid held weakly (a kept graph mustn't keep a 20-45 MB grid alive after sight3d lets it go)."""
    if grid is None:
        return None
    try:
        import weakref
        return weakref.ref(grid)
    except TypeError:
        return grid


def _same_obj(a, b) -> bool:
    import weakref
    if isinstance(a, weakref.ref) and isinstance(b, weakref.ref):
        x = a()
        return x is not None and x is b()
    return a is b


def _nav_cached(key, objs):
    for i, (k, o, snap) in enumerate(_NAV_PRUNED):
        if k == key and len(o) == len(objs) and all(_same_obj(a, b) for a, b in zip(o, objs)):
            _NAV_PRUNED.append(_NAV_PRUNED.pop(i))     # most recently used last
            return snap
    return None


def set_sight(name) -> None:
    """Load the map's 3D sight grid (None: no grid for that map, the 2D one
    is used), and take the bots' paths through walls out of its nav graph."""
    grid = None
    _STATE["sight3d_error"] = None
    # the per-match log caps start again (bot_jump, bot_air, bot_stuck): set_sight runs once a match
    _STATE["jump_logs"] = 0
    _STATE["audit"] = {"air": set(), "air_n": 0, "stuck": {}, "stuck_n": 0}
    if USE_SIGHT3D and name:
        try:
            from . import sight3d
            grid = sight3d.grid_for(name)
            if grid is None:
                _STATE["sight3d_error"] = sight3d.LAST_ERROR.get(str(name))
        except Exception as exc:          # logged with the match (login_flow match_map)
            grid = None
            _STATE["sight3d_error"] = repr(exc)[:200]
    _STATE["sight3d"] = grid
    drop_floating_holds(grid)
    key = objs = None
    if _STATE.get("nav_prune_cache", True) and _NAV.get("nodes"):
        try:
            key, objs = _nav_prune_key(name, grid)
            hit = _nav_cached(key, objs)
        except Exception:
            key = hit = None
        if hit is not None:
            snap, pockets = hit
            _NAV.clear()
            _NAV.update(_nav_snapshot(snap))
            if pockets is not None:
                _STATE["nav_pockets"] = pockets
            return
    # pull_edge_points leaves map_nav.json's "grounded" points alone: by where they stand, since the prunes below
    # number the points again
    try:
        nodes0 = _NAV.get("nodes") or []
        grounded_at = {tuple(round(float(c)) for c in nodes0[i][:3]) for i in (_NAV.get("grounded") or ())
                       if 0 <= i < len(nodes0)}
    except Exception:
        grounded_at = set()
    try:
        prune_air_layer()               # before prune_floating: "grounded" is in the file's numbering
    except Exception:
        pass
    if grid is not None:
        try:
            prune_floating(grid)
        except Exception:
            pass
        try:
            prune_nav(grid)
        except Exception:
            pass
        try:
            pull_edge_points(grid, name, grounded_at)   # after prune_nav (its pockets gone), before the climbs
        except Exception:
            pass
    try:
        one_way_drops()
    except Exception:
        pass
    if grid is not None:
        try:
            ground_drop_ends(grid, name)    # after the drops are one way
        except Exception:
            pass
    if key is not None:
        try:
            _NAV_PRUNED.append((key, objs, (_nav_snapshot(), _STATE.get("nav_pockets"))))
            del _NAV_PRUNED[:-NAV_PRUNED_KEPT]
        except Exception:
            pass


# Drops are one way (Oct 26). The nav graph comes from the
# official players' movement with every link both ways; a link that rises
# more than CLIMB_MAX_RISE and is steeper than CLIMB_MAX_SLOPE is a jump
# down, and bots went up it through the air. They now only go down it,
# unless that would leave them no way back from where it lands.
CLIMB_MAX_RISE = 120.0       # cm
CLIMB_MAX_SLOPE = 1.0        # rise over horizontal distance (45 degrees)


# Climbs players really made (Oct 31). Keeping a climb when it was "the only way up" let bots
# fly up to places players only ever came down from: since the crane rides
# were taken out (Oct 30), the roofs the cranes carried players to were left
# with only their jump-down links, and 39 of Dam's 42 remaining climbs had
# never been climbed by anyone. map_climbs.json (tools/nav_climbs.py) lists,
# per map, the path cells official players went UP from one to the next, at
# least twice (ladders, stairs, jumps up): with it (_STATE["climbs"], set
# with the map), a steep link goes up only if it is one of those, and the
# bots keep only the part of the map they can both reach and leave (the
# largest strongly connected part): no roof they'd have to fly up to, no pit
# they couldn't walk out of. Without it, the old rule (the only way up stays).
NAV_CELL, NAV_Y_CELL = 200.0, 150.0      # tools/nav_from_replays.py's cells


def nav_cell(p) -> tuple:
    return (int(p[0] // NAV_CELL), int(p[1] // NAV_Y_CELL), int(p[2] // NAV_CELL))


# A long link up can pass the slope test (rise under its length) and still
# go straight up a wall: Duel's two 2.2 m crates had links from the floor 2.3
# m away right onto their tops, so bots got up without the crate ramps
# (a player, Nov 4 and Nov 7). Where the 3D grid's
# floor along a link jumps by more than RAMP_MAX_STEP, it's a climb, not a
# ramp. "ramp_floor_check": false goes back.
RAMP_MAX_STEP = 90.0         # cm between floor samples 20 cm apart
# Rises under CLIMB_MAX_RISE weren't checked at all, and Duel's lower crates
# (75-112 cm sides) had 15 links from the floor 2.5 m away onto them, Dam 78,
# Paloo 23 (a player, Nov 7: "not working"). A link up whose
# floor jumps by more than STEP_MAX_JUMP is kept only where official players
# climbed it (their own climbs: 90 % have no jump over 25 cm).
STEP_MAX_JUMP = 70.0
STEP_CHECK_RISE = 40.0       # rises below this are steps and kerbs


def _floor_step(a, b) -> float:
    """The biggest jump in floor height along the straight line a -> b (the
    3D grid's floor, sampled every 20 cm), or 0 without a grid."""
    g = _STATE.get("sight3d")
    if g is None:
        return 0.0
    top = max(a[1], b[1]) + 30.0
    depth = abs(b[1] - a[1]) + 200.0
    n = max(2, int(math.hypot(b[0] - a[0], b[2] - a[2]) / 20.0))
    prev, worst = None, 0.0
    for i in range(n + 1):
        t = i / n
        try:
            f = g.floor_below(a[0] + (b[0] - a[0]) * t, top, a[2] + (b[2] - a[2]) * t, depth)
        except Exception:
            return 0.0
        if f is None:
            continue
        if prev is not None:
            worst = max(worst, abs(f - prev))
        prev = f
    return worst


# Up into the air (Dec 13, Dam's "raised walkway" bot_air alarms, bot-check-1126): the spot by (550, -950), 2.5-5.7 m
# over the floor, is no walkway. Nothing is there in the level meshes, the AI navmesh or the placed props (map_dam.wpg,
# prop_map.wpg); the official players went through it in a third of a second, mostly going down (16 recordings: 216
# of 421 steps down, 49 up): jumps off the roof at 9 m. Its path points rise gently from point to point, so each link
# passed as a ramp, and keep_bridges kept them as the roof's only way up: bots walked up an invisible ramp to the roof
# and floated. A link going up to a point more than AIR_UP_MIN over the 3D grid's floor (or with none under it within
# AIR_UP_DEPTH) now counts as a climb: kept only where players climbed it (map_climbs.json), as a steep one. Maps in
# match_settings "nav_air_up_maps" (names; [] = none, as before).
AIR_UP_MIN = 200.0
AIR_UP_DEPTH = 1500.0


def _air_up_on() -> bool:
    maps = _STATE.get("nav_air_up_maps") or ()
    return str(_STATE.get("map_name")) in {str(m) for m in maps}


def _in_air(grid, n) -> bool:
    if grid is None:
        return False
    x, y, z = n[0], n[1], n[2]
    f = grid.floor_below(x, y + 30.0, z, AIR_UP_DEPTH)
    return f is None or y - f > AIR_UP_MIN


# Straight up a wall from an added point (Dec 15, Skypark FFA). The Dec 6 rule above kept every climb to or from a point added from the
# players' tracks; but those points also get joined to the nearest mesh point (tools/nav_extra_from_replays.py,
# up to 4.5 m across), and some joins run up a wall: Skypark's (80, 377, -3897) -> (465, 646, -3825), 2.7 m up with
# a 4.5 m jump in the floor along it, never climbed by anyone; 27 such links on Skypark. A link from or to an added
# point that rises more than STEP_CHECK_RISE with a floor jump over EXTRA_WALL_STEP along it now gets the mesh's
# rule (kept only where players climbed it). match_settings "nav_extra_wall_check" (bots._STATE) false: as before.
EXTRA_WALL_STEP = 300.0      # cm


def _extra_wall(a, b, rise: float) -> bool:
    if not _STATE.get("nav_extra_wall_check", True) or rise <= STEP_CHECK_RISE:
        return False
    return _floor_step(a, b) > EXTRA_WALL_STEP


def one_way_drops() -> int:
    """Take the climbing direction off the nav graph's jump-down links.
    Returns how many went."""
    nodes, edges = _NAV.get("nodes") or [], _NAV.get("edges") or []
    if not nodes or len(edges) != len(nodes):
        return 0
    climbs = _STATE.get("climbs")
    air_grid = _STATE.get("sight3d") if _air_up_on() else None
    air: dict = {}
    ramp_check = _STATE.get("ramp_floor_check", True)
    extra_base = _NAV.get("extra_base")
    if not isinstance(extra_base, int) or not 0 < extra_base <= len(nodes):
        extra_base = None
    out = [set(e) for e in edges]
    removed = 0
    for u, a in enumerate(nodes):
        for v in sorted(out[u]):
            if not 0 <= v < len(nodes):
                continue
            b = nodes[v]
            rise = b[1] - a[1]
            h = math.hypot(b[0] - a[0], b[2] - a[2])
            if air_grid is not None and rise > STEP_CHECK_RISE:
                if v not in air:
                    air[v] = _in_air(air_grid, b)
                if air[v]:
                    if climbs is not None and (nav_cell(a), nav_cell(b)) in climbs:
                        continue        # players climbed it
                    out[u].discard(v)
                    removed += 1
                    continue
            if rise <= CLIMB_MAX_RISE:
                if not (ramp_check and rise > STEP_CHECK_RISE and _floor_step(a, b) > STEP_MAX_JUMP):
                    continue        # a step, or a jump players can make
            elif rise <= CLIMB_MAX_SLOPE * h and not (ramp_check and _floor_step(a, b) > RAMP_MAX_STEP):
                continue            # a ramp or stairs
            if climbs is not None:
                if (nav_cell(a), nav_cell(b)) in climbs:
                    continue            # players climbed it
                if extra_base is not None and (u >= extra_base or v >= extra_base) and not _extra_wall(a, b, rise):
                    # (Dec 6) a link to or from a point added from the players' tracks (map_nav_extra.json) is one
                    # they walked that way: map_climbs.json knows only the mesh's points, so without this the
                    # added climbs went, after the mesh's own climb there had gone for having another way up
                    # (through the added points), and that part of the map was cut off (Titan, Island, Rust)
                    continue
                out[u].discard(v)
                removed += 1
                continue
            out[u].discard(v)
            if _linked(out, u, v, limit=4000):
                removed += 1
            else:
                out[u].add(v)           # the only way up from there: keep it
    _NAV["edges"] = [sorted(x) for x in out]
    if climbs is not None:
        keep_strongly_connected()
    return removed



def _extra_base_after(keep) -> None:
    """After points were taken out of the nav graph (keep: the old numbers kept, ascending): where the points added
    from the players' tracks (map_nav_extra.json) now start."""
    base = _NAV.get("extra_base")
    if isinstance(base, int):
        _NAV["extra_base"] = sum(1 for i in keep if i < base)
    end = _NAV.get("extra_end")
    if isinstance(end, int):
        _NAV["extra_end"] = sum(1 for i in keep if i < end)

def _strong_parts(edges: list) -> list:
    """The strongly connected parts of a directed graph (iterative Tarjan)."""
    n = len(edges)
    index, low, on, stack, parts = [-1] * n, [0] * n, [False] * n, [], []
    counter = 0
    for s in range(n):
        if index[s] != -1:
            continue
        work = [(s, 0)]
        index[s] = low[s] = counter
        counter += 1
        stack.append(s)
        on[s] = True
        while work:
            u, i = work[-1]
            es = edges[u]
            if i < len(es):
                work[-1] = (u, i + 1)
                v = es[i]
                if not 0 <= v < n:
                    continue
                if index[v] == -1:
                    index[v] = low[v] = counter
                    counter += 1
                    stack.append(v)
                    on[v] = True
                    work.append((v, 0))
                elif on[v]:
                    low[u] = min(low[u], index[v])
                continue
            work.pop()
            if work:
                low[work[-1][0]] = min(low[work[-1][0]], low[u])
            if low[u] == index[u]:
                part = []
                while True:
                    w = stack.pop()
                    on[w] = False
                    part.append(w)
                    if w == u:
                        break
                parts.append(part)
    return parts


def keep_strongly_connected() -> int:
    """Keep the nav graph's largest strongly connected part (see the climbs
    above). Returns the points removed."""
    nodes, edges = _NAV.get("nodes") or [], _NAV.get("edges") or []
    if not nodes or len(edges) != len(nodes):
        return 0
    parts = _strong_parts(edges)
    best = max(parts, key=len) if parts else []
    if len(best) == len(nodes):
        return 0
    keep = sorted(best)
    index = {old: new for new, old in enumerate(keep)}
    _NAV["nodes"] = [list(nodes[i]) for i in keep]
    _extra_base_after(keep)
    _NAV["edges"] = [sorted(index[v] for v in edges[i] if v in index) for i in keep]
    return len(nodes) - len(keep)


# Bots walk straight from one path point to the next (map_nav.json, from the
# official players' movement). A few links went through a wall or a floor
# (Dam 74 of 7,230, Island 28: points merged across a wall), and bots walked
# through there (Oct 25). A link whose line is blocked at
# both waist and head height goes, unless it is the only way between its ends.
NAV_CHECK_HEIGHTS = (100.0, 150.0)
# Low things in the way (Oct 29: on Rust a bot walked into a rusted
# van and got stuck there). Players went over or around cars, crates and low
# walls, and points merged on both sides of them; bots don't jump, so they
# walked through. A level link (under NAV_LOW_RISE up or down) blocked at
# both these heights goes too, unless it is the only way between its ends.
NAV_LOW_HEIGHTS = (50.0, 80.0)
NAV_LOW_RISE = 40.0
# Windows (Oct 30: bots walked through Paloo's storefront
# window). Window glass in a separate prop isn't in the sight grid, only the
# sill under it (Paloo's store front: solid to ~1.2 m, open above). One path
# point sat on that sill (players' positions averaged across it), so the way
# through was two short links, each leaving out its first and last 20 cm and
# so clear of the 20 cm sill. A link to a point standing inside a low wall
# (solid at both NAV_LOW_HEIGHTS) is checked from that point itself: 38
# points on all the maps (Paloo 6, Rust 15).


def _linked(adj: list, a: int, b: int, limit: int = 20000) -> bool:
    seen, queue = {a}, [a]
    for u in queue:
        if u == b:
            return True
        if len(seen) > limit:
            return True            # too far to tell: keep the link
        for v in adj[u]:
            if v not in seen:
                seen.add(v)
                queue.append(v)
    return False


# Pockets behind a wall (Nov 1: on Paloo bots of both
# teams walked through a wall). A link through a wall stayed when it was the
# only way to the points on its far side; on Paloo two of them: 2 points
# behind a 20 cm wall that stands 2.75 m high (x -540, z -505), and 1 point
# inside a 2.4 m block (x -100, z -1155), positions official players merged
# in from somewhere no bot can walk to. A level link (NAV_LOW_RISE) blocked
# at both NAV_CHECK_HEIGHTS whose far side holds at most NAV_POCKET_MAX points
# goes anyway, and those points with it (the largest connected part stays).
# Climbs (ladders, hatches) are left alone.
NAV_POCKET_MAX = 3      # all maps: 70 points go (Rust's 12 m roofs 27, Outpost 14, Island 15, Paloo 4)


def _part_size(adj: list, s: int, limit: int) -> int:
    seen, queue = {s}, [s]
    for u in queue:
        for v in adj[u]:
            if v not in seen:
                seen.add(v)
                if len(seen) > limit:
                    return len(seen)
                queue.append(v)
    return len(seen)


# Points inside a car (Dec 4, a player Nov 28: [BOT] Mason stood inside Rust's box truck and shot from in it). Two
# path points lay inside the wrecked truck at (3456..3560, -2196..-2167) and one inside a wall at (510, 745): a
# dead end reached by one link that is blocked low (NAV_LOW_HEIGHTS) but clear at head height, over the truck's
# roof, so the wall rule above didn't take it and it was the only way to them. A level link blocked low whose far
# side is at most the pocket size and every point there stands inside something solid (both NAV_LOW_HEIGHTS) goes,
# with those points. match_settings "nav_inside_pockets": false = as before.
def _part_upto(adj: list, s: int, limit: int):
    """The points joined to s, or None when there are more than limit."""
    seen, queue = {s}, [s]
    for u in queue:
        for v in adj[u]:
            if v not in seen:
                seen.add(v)
                if len(seen) > limit:
                    return None
                queue.append(v)
    return seen


def _pocket_max() -> int:
    """NAV_POCKET_MAX, or this map's own from the match setting "nav_pocket_max_maps" (Nov 23, Rust:
    bots walked through the wall of the hangar's corner room. Its 7 points, the room and the strip behind it, joined
    the map by one link through the room's south wall and no other: over the 3-point pocket limit, so it stayed)."""
    try:
        v = (_STATE.get("nav_pocket_max_maps") or {}).get(str(_STATE.get("map_name")))
        return max(NAV_POCKET_MAX, min(int(v), 30)) if v is not None else NAV_POCKET_MAX
    except (TypeError, ValueError):
        return NAV_POCKET_MAX


def prune_nav(grid) -> int:
    """Drop the nav links that go through walls (see above). Returns how many."""
    pocket_max = _pocket_max()
    nodes, edges = _NAV.get("nodes") or [], _NAV.get("edges") or []
    if not nodes or len(edges) != len(nodes):
        return 0
    adj = [set(e) for e in edges]
    for u, es in enumerate(edges):            # links work both ways
        for v in es:
            if 0 <= v < len(adj):
                adj[v].add(u)
    # a point standing in a windowsill or a low wall (see NAV_IN_SILL)
    in_sill = [all(grid.solid_at((n[0], n[1] + h, n[2])) for h in NAV_LOW_HEIGHTS) for n in nodes]
    # links players really took through what the grid has as solid (Rust's
    # launch up the hill: map_nav.json "keep_links", [ax, ay, az, bx, by, bz])
    trusted = set()
    for r in _NAV.get("keep_links") or ():
        pa, pb = tuple(round(float(c)) for c in r[0:3]), tuple(round(float(c)) for c in r[3:6])
        trusted.update(((pa, pb), (pb, pa)))
    removed = pockets = 0
    inside = _STATE.get("nav_inside_pockets", True)
    for u in range(len(nodes)):
        a = nodes[u]
        for v in sorted(adj[u]):
            if v <= u:
                continue
            b = nodes[v]
            if trusted and (tuple(round(float(c)) for c in a), tuple(round(float(c)) for c in b)) in trusted:
                continue
            sa, sb = (0.0 if in_sill[u] else 20.0), (0.0 if in_sill[v] else 20.0)
            wall = not any(grid.clear((a[0], a[1] + h, a[2]), (b[0], b[1] + h, b[2]), 20.0, 20.0)
                           for h in NAV_CHECK_HEIGHTS)
            if not wall and not (
                    abs(b[1] - a[1]) <= NAV_LOW_RISE
                    and not any(grid.clear((a[0], a[1] + h, a[2]), (b[0], b[1] + h, b[2]), sa, sb)
                                for h in NAV_LOW_HEIGHTS)):
                continue
            adj[u].discard(v)
            adj[v].discard(u)
            if _linked(adj, u, v):
                removed += 1
            elif (wall and abs(b[1] - a[1]) <= NAV_LOW_RISE      # level: not a ladder or a hatch
                  and min(_part_size(adj, u, pocket_max), _part_size(adj, v, pocket_max)) <= pocket_max):
                removed += 1
                pockets += 1
            elif (inside and abs(b[1] - a[1]) <= NAV_LOW_RISE
                  and any(p is not None and all(in_sill[i] for i in p)
                          for p in (_part_upto(adj, u, pocket_max), _part_upto(adj, v, pocket_max)))):
                removed += 1
                pockets += 1
            else:
                adj[u].add(v)
                adj[v].add(u)
    if pockets:
        # the points left on the far side of those walls go
        best: set = set()
        seen: set = set()
        for s in range(len(nodes)):
            if s in seen:
                continue
            part, queue = {s}, [s]
            seen.add(s)
            for x in queue:
                for y in adj[x]:
                    if y not in seen:
                        seen.add(y)
                        part.add(y)
                        queue.append(y)
            if len(part) > len(best):
                best = part
        keep = sorted(best)
        index = {old: new for new, old in enumerate(keep)}
        _NAV["nodes"] = [list(nodes[i]) for i in keep]
        _extra_base_after(keep)
        _NAV["edges"] = [sorted(index[v] for v in adj[i] if v in index) for i in keep]
        _STATE["nav_pockets"] = pockets
        return removed
    _NAV["edges"] = [sorted(x) for x in adj]       # a new list: the loaded file stays as it was
    return removed


# Points in the open air: no floor within NAV_FLOAT_DROP under them (or 40 cm
# to either side) and nothing solid within NAV_FLOAT_CLEAR around (the grid's
# 1 m blocks). The official players stood there only riding something that
# moves: Dam's two crane platforms, 85 points over the water (Oct 30: bots ran in the air where the platforms swing). A bot
# can't ride it, so those points go, with whatever only they joined to the
# rest. No other map has any.
NAV_FLOAT_DROP = 150.0
NAV_FLOAT_CLEAR = 300.0
# Points added from the players' tracks (map_nav_extra.json) where the players rode something that moves (Dec 15,
# the bot check, 48 h of bot_air on every region: 41 of 45 were bots on links to or between added points, 2-8 m over
# the sight grid's floor: Hide's cable cars (141 of its 220 added points float, in straight lines 2-8 m up), Cloud 9's
# gondola, Cruise, Tower's turning centre, Island's lifts). Walls or the car's own track within 3 m kept them past
# _floating's "anything solid near". An added point with no floor within EXTRA_FLOAT_DROP under it (or 40 cm to a
# side) now goes too, whatever is near; the map's own points keep the old rule (Dam's are on floors the grid lacks).
# Match setting "nav_extra_float_drop" (cm, 0 = the old rule).
EXTRA_FLOAT_DROP = 150.0


def _block_solid(grid, bx: int, by: int, bz: int) -> bool:
    if not (0 <= bx < grid.bx and 0 <= by < grid.by and 0 <= bz < grid.bz):
        return False
    i = (bx * grid.by + by) * grid.bz + bz
    return bool((grid.blocks[i >> 3] >> (7 - (i & 7))) & 1)


def _over_floor(grid, n, drop: float) -> bool:
    """The grid has a floor at most drop cm under n (or a step around it)."""
    x, y, z = n
    return any(grid.floor_below(x + dx, y, z + dz, drop) is not None
               for dx in (-40.0, 0.0, 40.0) for dz in (-40.0, 0.0, 40.0))


def _floating(grid, n) -> bool:
    x, y, z = n
    for dx in (-40.0, 0.0, 40.0):
        for dz in (-40.0, 0.0, 40.0):
            if grid.floor_below(x + dx, y, z + dz, NAV_FLOAT_DROP) is not None:
                return False
    size = grid.v * grid.k
    cx, cy, cz = (int(math.floor((c - o) / size)) for c, o in ((x, grid.ox), (y, grid.oy), (z, grid.oz)))
    r = int(math.ceil(NAV_FLOAT_CLEAR / size))
    return not any(_block_solid(grid, cx + i, cy + j, cz + k)
                   for i in range(-r, r + 1) for j in range(-r, r + 1) for k in range(-r, r + 1))


# Jump layers (Nov 12: on Dam [BOT] Bear stood in the air beside
# a box truck, at a concrete barrier's height). The paths come from where the
# official players were, mid-jump included, and where they hopped a lot a
# second layer of points lies ~85 cm over the floor (official C7 states: all
# airborne, movement bit 0x1000). map_nav.json "airborne"
# (tools/nav_air_layer.py) lists the points over a floor point at jump
# height where the recordings were airborne; they go at load, with whatever
# only they joined to the rest. "nav_air_prune": false keeps them.
def prune_air_layer() -> int:
    """Take map_nav.json's "airborne" points out of the nav graph and keep
    its largest connected part; "grounded" follows the new numbering.
    Returns the points removed."""
    if not _STATE.get("nav_air_prune", True):
        return 0
    nodes, edges = _NAV.get("nodes") or [], _NAV.get("edges") or []
    gone = {i for i in (_NAV.get("airborne") or ()) if 0 <= i < len(nodes)}
    if not gone or len(edges) != len(nodes):
        return 0
    full = [set() for _ in nodes]
    adj = [set() for _ in nodes]
    for u, es in enumerate(edges):
        for v in es:
            if 0 <= v < len(nodes):
                full[u].add(v)
                full[v].add(u)
                if u not in gone and v not in gone:
                    adj[u].add(v)
                    adj[v].add(u)

    def parts(links, skip):
        seen, out = set(skip), []
        for s0 in range(len(nodes)):
            if s0 in seen:
                continue
            part, queue = {s0}, [s0]
            seen.add(s0)
            for u in queue:
                for v in links[u]:
                    if v not in seen:
                        seen.add(v)
                        part.add(v)
                        queue.append(v)
            out.append(part)
        return out
    # of each part the file already had on its own (Oceanfront's ship deck),
    # the largest piece left once the listed points are out
    whole_of = {}
    for k, whole in enumerate(parts(full, ())):
        for u in whole:
            whole_of[u] = k
    best_of: dict = {}
    for piece in parts(adj, gone):
        k = whole_of[next(iter(piece))]
        if len(piece) > len(best_of.get(k, ())):
            best_of[k] = piece
    keep = sorted(u for piece in best_of.values() for u in piece)
    index = {old: new for new, old in enumerate(keep)}
    _NAV["nodes"] = [list(nodes[i]) for i in keep]
    _extra_base_after(keep)
    _NAV["edges"] = [sorted(index[v] for v in adj[i] if v in index) for i in keep]
    if _NAV.get("grounded"):
        _NAV["grounded"] = [index[i] for i in _NAV["grounded"] if i in index]
    _NAV["airborne"] = []               # done (a later set_sight on this graph leaves it)
    return len(nodes) - len(keep)


EXTRA_AIR_SEEN = 3000.0     # cm: the grid must have a floor this far under a spot to call it open air (an empty
                            # column is a hole in the grid where players stood on something it lacks, not air)


def _no_floor(grid, x, y, z, drop) -> bool:
    """Open air: no floor within drop under (x, y, z) or 40 cm to a side, and the grid's floor further down."""
    if grid.floor_below(x, y + 20.0, z, EXTRA_AIR_SEEN) is None:
        return False
    return all(grid.floor_below(x + dx, y + 20.0, z + dz, drop + 20.0) is None
               for dx in (-40.0, 0.0, 40.0) for dz in (-40.0, 0.0, 40.0))


EXTRA_LINK_STEP = 50.0      # cm between the spots a link to an added point is checked at
EXTRA_LINK_END = 40.0       # cm at each end left out (the points themselves are checked on their own)


def _extra_air_links(grid, nodes, edges, gone) -> set:
    """Links to or from an added point that cross open air: a spot along them, walked straight as a bot walks it,
    with no floor within nav_extra_float_drop (Titan: two added points on either side of a 3 m drop, the bots
    walking from one to the other over it)."""
    if getattr(grid, "floor_below", None) is None:
        return set()
    drop = _STATE.get("nav_extra_float_drop", EXTRA_FLOAT_DROP)
    base, end = _NAV.get("extra_base"), _NAV.get("extra_end")
    if not drop or not isinstance(base, int) or not 0 < base <= len(nodes):
        return set()
    end = end if isinstance(end, int) and base <= end <= len(nodes) else len(nodes)
    added = lambda i: base <= i < end
    out, memo = set(), {}
    for u, es in enumerate(edges):
        if u in gone:
            continue
        for v in es:
            if not 0 <= v < len(nodes) or v in gone or not (added(u) or added(v)) or max(u, v) >= end:
                continue
            k = (min(u, v), max(u, v))
            if k not in memo:
                a, b = nodes[k[0]], nodes[k[1]]
                length = math.dist(a[:3], b[:3])
                bad = False
                s = EXTRA_LINK_END
                while not bad and s <= length - EXTRA_LINK_END:
                    f = s / length
                    bad = _no_floor(grid, *(a[i] + f * (b[i] - a[i]) for i in range(3)), drop)
                    s += EXTRA_LINK_STEP
                memo[k] = bad
            if memo[k]:
                out.add((u, v))
    return out


def _extra_floating(grid, nodes, grounded) -> set:
    """The added points (map_nav_extra.json's: extra_base up to extra_end) with no floor within
    nav_extra_float_drop under them (EXTRA_FLOAT_DROP above)."""
    if getattr(grid, "floor_below", None) is None:
        return set()
    drop = _STATE.get("nav_extra_float_drop", EXTRA_FLOAT_DROP)
    base, end = _NAV.get("extra_base"), _NAV.get("extra_end")
    if not drop or not isinstance(base, int) or not 0 < base <= len(nodes):
        return set()
    end = end if isinstance(end, int) and base <= end <= len(nodes) else len(nodes)
    out = set()
    for i in range(base, end):
        if i in grounded:
            continue
        if _no_floor(grid, *nodes[i][:3], drop):
            out.add(i)
    return out


def prune_floating(grid) -> int:
    """Take the points in the open air out of the nav graph (see above), and
    keep its largest connected part. Returns the points removed."""
    nodes, edges = _NAV.get("nodes") or [], _NAV.get("edges") or []
    if not nodes or len(edges) != len(nodes):
        return 0
    # points that are where players stood on ground the grid doesn't have
    # (Rust's hill above ~1,300: map_nav.json "grounded", tools/rust_hill_nav.py)
    grounded = set(_NAV.get("grounded") or ())
    # Nov 26, a player (Rust FFA): [BOT] Mason went from the yard
    # (sight grid floor 1,175) straight up to a hill point at 1,759 and stood
    # and shot from the open air over the fence. The grid's ground there is
    # 1,100-1,400 cm and nothing shows above it, so a "grounded" point more
    # than "nav_grounded_max_drop" over the grid's floor goes too.
    # (Those points have the hill's side or the pipe towers within 3 m, so
    # _floating's "anything solid near" would keep them: they go outright.)
    drop = _STATE.get("grounded_max_drop", 0.0) or 0.0
    high = set()
    if drop > 0 and grounded:
        high = {i for i in grounded if 0 <= i < len(nodes) and not _over_floor(grid, nodes[i], drop)}
        grounded -= high
    gone = high | {i for i, n in enumerate(nodes) if i not in grounded and _floating(grid, n)}
    gone |= _extra_floating(grid, nodes, grounded)
    cut = _extra_air_links(grid, nodes, edges, gone)
    if not gone and not cut:
        return 0
    base = _NAV.get("extra_base")
    if isinstance(base, int) and 0 < base <= len(nodes) and min(gone, default=base) >= base:
        # (Dec 6) only points added from the players' tracks (map_nav_extra.json) float: they go, with the added
        # points cut off from the map's own ones; the map's own graph stays exactly as it was (taking only the
        # largest part here dropped a separate part of Titan's own paths the moment an added point floated)
        und = [set() for _ in nodes]
        for u, es in enumerate(edges):
            for v in es:
                if 0 <= v < len(nodes) and u not in gone and v not in gone and (u, v) not in cut:
                    und[u].add(v)
                    und[v].add(u)
        keep_set = set(range(base))
        queue = list(range(base))
        for u in queue:
            for v in und[u]:
                if v not in keep_set:
                    keep_set.add(v)
                    queue.append(v)
        keep = sorted(keep_set)
        index = {old: new for new, old in enumerate(keep)}
        _NAV["nodes"] = [list(nodes[i]) for i in keep]
        _extra_base_after(keep)
        _NAV["edges"] = [[index[v] for v in edges[i] if v in index and (i, v) not in cut] for i in keep]
        return len(nodes) - len(keep)
    adj = [set() for _ in nodes]
    for u, es in enumerate(edges):
        for v in es:
            if 0 <= v < len(nodes) and u not in gone and v not in gone and (u, v) not in cut:
                adj[u].add(v)
                adj[v].add(u)
    best: set = set()
    seen: set = set(gone)
    for s in range(len(nodes)):
        if s in seen:
            continue
        part, queue = {s}, [s]
        seen.add(s)
        for u in queue:
            for v in adj[u]:
                if v not in seen:
                    seen.add(v)
                    part.add(v)
                    queue.append(v)
        if len(part) > len(best):
            best = part
    keep = sorted(best)
    index = {old: new for new, old in enumerate(keep)}
    _NAV["nodes"] = [list(nodes[i]) for i in keep]
    _extra_base_after(keep)
    _NAV["edges"] = [sorted(index[v] for v in adj[i] if v in index) for i in keep]
    return len(nodes) - len(keep)


# Points past a ledge's edge (Dec 17: the bot check of every map with the main servers'
# settings). 28 of the map's own points on 6 maps stand 2-6 m over the grid's floor, almost all 0.5-2.5 m out past
# the edge of a floor at their own height (Dam's two catwalks, Mart, Observatory, Hide, Broadcast): cells where
# official players stepped off a ledge or jumped, whose average lands in the air. A bot sent there walks off the
# edge and stands in the air (bot_air). prune_floating keeps them (a wall or the ledge is near; most are the map's
# own points, not added ones). A point more than AUDIT_AIR_CM over the floor (the bot check's own test) with a floor
# within EDGE_FLOOR_DY of its height at most EDGE_PULL_MAX away moves onto that floor, EDGE_PULL_IN further in when
# the floor goes on; one with no such floor and a single link (a dead end over the drop) goes. Points on moving
# parts (the "nav_moving_hook": Dam's lifts, the press, Tower's centre, Oceanfront's deck and gangways) and within
# AUDIT_MOVING_CM of them, "grounded" points, points with no floor under them at all and points linked to one
# (grid holes: Cruise's bar) stay. A point with no floor near at its height in the middle of a chain goes when its
# neighbours stay joined without it. Match setting "nav_edge_pull" (default on, both versions: official bots never
# stood in the air); false = as before.
EDGE_PULL_MAX = 250.0
EDGE_PULL_STEP = 25.0
EDGE_PULL_IN = 30.0
EDGE_FLOOR_DY = (-60.0, 15.0)        # the floor's top from the point's height: 60 cm under to 15 cm over


def _edge_floor_at(grid, x, y, z):
    """The floor's top at (x, z) within EDGE_FLOOR_DY of height y, or None."""
    f = grid.floor_below(x, y + EDGE_FLOOR_DY[1], z, EDGE_FLOOR_DY[1] - EDGE_FLOOR_DY[0])
    if f is None or grid.solid_at((x, f + 60.0, z)) or grid.solid_at((x, f + 120.0, z)):
        return None                      # no floor there, or no room to stand
    return f


def _edge_pull_spots(grid, x, y, z):
    """Where a point past a ledge can go, nearest first: [x, y, z] on a floor at its height (EDGE_PULL_IN further
    in when the floor goes on), at most EDGE_PULL_MAX away."""
    r = EDGE_PULL_STEP
    while r <= EDGE_PULL_MAX:
        ring = []
        for k in range(24):
            a = math.radians(15.0 * k)
            dx, dz = math.cos(a), math.sin(a)
            f = _edge_floor_at(grid, x + r * dx, y, z + r * dz)
            if f is None:
                continue
            r2 = r + EDGE_PULL_IN
            f2 = _edge_floor_at(grid, x + r2 * dx, y, z + r2 * dz)
            if f2 is not None and abs(f2 - f) <= 15.0:
                ring.append((abs(f2 - y), [x + r2 * dx, f2, z + r2 * dz]))
            else:
                ring.append((abs(f - y), [x + r * dx, f, z + r * dz]))
        for _dy, spot in sorted(ring, key=lambda c: c[0]):
            yield spot
        r += EDGE_PULL_STEP


def _nav_link_blocked(grid, a, b) -> bool:
    """prune_nav's test for one link: through a wall, or level through a low wall (a point in a windowsill
    checked from its own spot)."""
    in_sill = [all(grid.solid_at((n[0], n[1] + h, n[2])) for h in NAV_LOW_HEIGHTS) for n in (a, b)]
    sa, sb = (0.0 if in_sill[0] else 20.0), (0.0 if in_sill[1] else 20.0)
    if not any(grid.clear((a[0], a[1] + h, a[2]), (b[0], b[1] + h, b[2]), 20.0, 20.0) for h in NAV_CHECK_HEIGHTS):
        return True
    return (abs(b[1] - a[1]) <= NAV_LOW_RISE
            and not any(grid.clear((a[0], a[1] + h, a[2]), (b[0], b[1] + h, b[2]), sa, sb) for h in NAV_LOW_HEIGHTS))


# A drop's low end recorded mid-jump (Dec 18; the one bot_air in 17 main-server bot
# matches on 13 maps, two servers Dec 17-18: Mart (692, 554, -3592), 267 cm up). Players jumping down from a ledge were
# caught in the air, so the drop's low point hangs over its floor (Mart's 590 at y 433, 146 cm over the floor at 287,
# below the 2 m the other checks call air); a bot going down the drop link stays up at the link's height past the
# ledge, because _grounded looks for the floor only down to 1 m under the link's lower end. Such a point (the low end
# of a one-way link from GROUND_DROP_MIN or more above, GROUND_DROP_GAP to AUDIT_AIR_CM over the grid's floor, 40 cm
# across, no moving part's point) goes down onto that floor, unless a link out of it would then climb more than
# CLIMB_MAX_RISE. 13 points on all maps before the moving parts are left out. Match setting "nav_ground_drops"
# (default off: as before).
GROUND_DROP_MIN = 100.0
GROUND_DROP_GAP = 60.0


def ground_drop_ends(grid, name=None) -> int:
    """Put the low ends of drops recorded mid-jump onto their floor (see above). Returns how many went down."""
    _STATE["nav_ground_dropped"] = []
    if not _STATE.get("nav_ground_drops", False) or getattr(grid, "floor_below", None) is None:
        return 0
    nodes, edges = _NAV.get("nodes") or [], _NAV.get("edges") or []
    if not nodes or len(edges) != len(nodes):
        return 0
    hook = _STATE.get("nav_moving_hook")
    moving = set()
    if hook is not None:
        try:
            moving = set(hook(name, nodes) or ())
        except Exception:
            moving = set()
    lows = set()
    for u, es in enumerate(edges):
        for v in es:
            if 0 <= v < len(nodes) and u not in edges[v] and nodes[u][1] - nodes[v][1] >= GROUND_DROP_MIN:
                lows.add(v)
    done = []
    for v in sorted(lows - moving):
        x, y, z = (float(c) for c in nodes[v][:3])
        f = _audit_floor(grid, [], x, y, z)
        if f is None or not GROUND_DROP_GAP <= y - f <= AUDIT_AIR_CM:
            continue
        if any(0 <= w < len(nodes) and nodes[w][1] - f > CLIMB_MAX_RISE for w in edges[v]):
            continue                         # its ways on would turn into climbs
        nodes[v] = [x, float(f), z] + list(nodes[v][3:])
        done.append(v)
    _STATE["nav_ground_dropped"] = done
    return len(done)


def pull_edge_points(grid, name=None, grounded_at=None) -> int:
    """Move the points past a ledge's edge onto the floor, and take out the dead ends over a drop with no floor
    near at their height (see above). Returns how many points moved or went."""
    if not _STATE.get("nav_edge_pull", True) or getattr(grid, "floor_below", None) is None:
        return 0
    nodes, edges = _NAV.get("nodes") or [], _NAV.get("edges") or []
    if not nodes or len(edges) != len(nodes):
        return 0
    hook = _STATE.get("nav_moving_hook")
    moving = set()
    if hook is not None:
        try:
            moving = set(hook(name, nodes) or ())
        except Exception:                    # noqa: BLE001  (no moving parts known: none skipped)
            moving = set()
    mpts = [nodes[i] for i in moving if 0 <= i < len(nodes)]
    grounded_at = set(grounded_at or ())
    grounded = {i for i, n in enumerate(nodes) if tuple(round(float(c)) for c in n[:3]) in grounded_at}
    deg = [0] * len(nodes)
    for u, es in enumerate(edges):
        for v in es:
            if 0 <= v < len(nodes) and v != u:
                deg[u] += 1
                if u not in edges[v]:
                    deg[v] += 1
    moved, gone = {}, set()
    for i, n in enumerate(nodes):
        if i in moving or i in grounded or not deg[i]:
            continue
        x, y, z = n[0], n[1], n[2]
        f = _audit_floor(grid, [], x, y, z)
        if f is None or y - f <= AUDIT_AIR_CM:
            continue                         # on the floor, or a grid hole (no floor under it at all)
        if any(abs(p[1] - y) <= 300.0 and math.hypot(p[0] - x, p[2] - z) <= AUDIT_MOVING_CM for p in mpts):
            continue
        if any(0 <= v < len(nodes) and _audit_floor(grid, [], *nodes[v][:3]) is None for v in edges[i]):
            continue                         # at a grid hole's edge (Cruise's bar): the grid lacks what is there
        moved[i] = None                      # where it goes: below, once every candidate's links are checked
    if not moved and not gone:
        return 0
    nodes = [list(v) for v in nodes]
    edges = [list(e) for e in edges]
    was = {i: [round(c) for c in nodes[i][:3]] for i in moved}
    stuck = []
    for i in list(moved):
        old_pos = list(nodes[i][:3])
        links = {v for v in set(edges[i]) | {u for u in range(len(edges)) if i in edges[u]}
                 if 0 <= v < len(nodes) and v != i}
        best = None
        for spot in _edge_pull_spots(grid, *old_pos):
            # the moved point's links get prune_nav's wall and low-wall checks from where it would stand
            bad = {v for v in links if _nav_link_blocked(grid, spot, nodes[v])}
            if len(bad) < len(links) and (best is None or len(bad) < len(best[1])):
                best = (spot, bad)
            if not bad:
                break
        if best is None:
            del moved[i]                     # nowhere at its height with a way back to its links
            if deg[i] == 1:
                gone.add(i)                  # a dead end over the drop
            else:
                stuck.append(i)
            continue
        spot, bad = best
        nodes[i][0], nodes[i][1], nodes[i][2] = (round(c, 1) for c in spot)
        moved[i] = spot
        edges[i] = [v for v in edges[i] if v not in bad]
        for v in bad:
            if i in edges[v]:
                edges[v] = [w for w in edges[v] if w != i]
    # a point over the drop in the middle of a chain (Dam's catwalk ends, Broadcast's dip between two roofs) goes
    # too when its neighbours stay joined without it; otherwise it stays (it would cut the map in two)
    if stuck:
        und = [set() for _ in nodes]
        for u, es in enumerate(edges):
            for v in es:
                if 0 <= v < len(nodes) and u not in gone and v not in gone:
                    und[u].add(v)
                    und[v].add(u)
        again = True
        while again:                         # (one going can leave its neighbour over the drop a dead end)
            again = False
            for i in stuck:
                if i in gone:
                    continue
                nb = sorted(und[i])
                for v in nb:
                    und[v].discard(i)
                if all(_linked(und, nb[0], v) for v in nb[1:]):
                    gone.add(i)
                    und[i] = set()
                    again = True
                else:
                    for v in nb:
                        und[v].add(i)
    if not moved and not gone:
        return 0
    if gone:
        keep = [i for i in range(len(nodes)) if i not in gone]
        index = {old: new for new, old in enumerate(keep)}
        _NAV["nodes"] = [nodes[i] for i in keep]
        _extra_base_after(keep)
        _NAV["edges"] = [[index[v] for v in edges[i] if v in index] for i in keep]
    else:
        _NAV["nodes"] = nodes
        _NAV["edges"] = edges
    _STATE["nav_edge_pulled"] = {"moved": len(moved), "gone": len(gone),       # (for the tests and tools)
                                 "spots": [[was[i], [round(c) for c in nodes[i][:3]]] for i in sorted(moved)],
                                 "dropped": [[round(c) for c in nodes[i][:3]] for i in sorted(gone)]}
    return len(moved) + len(gone)


NAV_BOX_HEIGHTS = (30.0, 100.0)      # a link through a box at knee or chest height: no path


# A path point moved off a bomb-site desk into the wall behind it (Dec 22, 199 simulated matches: in Search and Destroy bots
# walked 2 m through Rust's crates at site A, 104 times in one match, and through a wall at Island's). push_out takes the
# desk's nearest side, whatever stands there: 3 of the 34 sites. Now the nearest spot around the point with a body's room
# and a clear way to one of the points it leads to; none = as before. Match setting "nav_box_side" (on).
BOX_SIDE_ROOM, BOX_SIDE_MAX = 35.0, 260.0


def _beside_box(n, box, boxes, near) -> list:
    first = box.push_out(n, 20.0)
    grid = _STATE.get("sight3d")
    if grid is None or not near or not _STATE.get("nav_box_side", True):
        return first

    def clear(a, b, heights=(70.0, 110.0, 150.0)):
        return all(grid.clear((a[0], a[1] + h, a[2]), (b[0], b[1] + h, b[2]), 0.0, 0.0) for h in heights)

    def good(p):
        r = BOX_SIDE_ROOM
        if any(b.inside((p[0], p[1] + NAV_BOX_HEIGHTS[0], p[2])) for b in boxes):
            return False
        if not (clear((p[0] - r, p[1], p[2]), (p[0] + r, p[1], p[2])) and clear((p[0], p[1], p[2] - r), (p[0], p[1], p[2] + r))):
            return False
        floor = grid.floor_below(p[0], p[1] + 40.0, p[2], 300.0)
        if floor is None or abs(p[1] - floor) > 60.0:
            return False
        return any(clear(p, q) and all(b.clear((p[0], p[1] + h, p[2]), (q[0], q[1] + h, q[2]), 0.0, 0.0)
                                       for b in boxes for h in NAV_BOX_HEIGHTS) for q in near)
    try:
        if good(first):
            return first
        for reach in range(40, int(BOX_SIDE_MAX) + 1, 20):
            for k in range(16):
                a = k * math.pi / 8
                p = [n[0] + math.sin(a) * reach, float(n[1]), n[2] + math.cos(a) * reach]
                if good(p):
                    return p
    except Exception:
        pass
    return first


def prune_nav_boxes(boxes) -> int:
    """Drop the nav links that pass through boxes standing for this match
    only (Search and Destroy's bomb-site desks; hazards.Box), keeping every
    point reachable, and move a point that stands inside one out of it.
    The next match loads the paths again. Returns the links dropped."""
    nodes, edges = _NAV.get("nodes") or [], _NAV.get("edges") or []
    if not boxes or not nodes or len(edges) != len(nodes):
        return 0
    nodes = [list(n) for n in nodes]
    for i, n in enumerate(nodes):
        for b in boxes:
            if b.inside((n[0], n[1] + NAV_BOX_HEIGHTS[0], n[2])):
                nodes[i] = [round(v) for v in _beside_box(n, b, boxes, [nodes[j] for j in edges[i] if 0 <= j < len(nodes)])]
    adj = [set(e) for e in edges]
    for u, es in enumerate(edges):
        for v in es:
            if 0 <= v < len(adj):
                adj[v].add(u)
    removed = 0
    for u in range(len(nodes)):
        a = nodes[u]
        for v in sorted(adj[u]):
            if v <= u:
                continue
            b = nodes[v]
            if not any(not box.clear((a[0], a[1] + h, a[2]), (b[0], b[1] + h, b[2]), 0.0, 0.0)
                       for box in boxes for h in NAV_BOX_HEIGHTS):
                continue
            adj[u].discard(v)
            adj[v].discard(u)
            if _linked(adj, u, v):
                removed += 1
            else:
                adj[u].add(v)
                adj[v].add(u)
    _NAV["nodes"] = nodes
    _NAV["edges"] = [sorted(x) for x in adj]
    try:
        one_way_drops()                 # the links went both ways again
    except Exception:
        pass
    return removed


def _walkable(x: float, z: float) -> bool:
    if not _GRID:
        return True
    cx = int((x - _GRID["x0"]) // _GRID["cell"])
    cz = int((z - _GRID["z0"]) // _GRID["cell"])
    if not (0 <= cx < _GRID["nx"] and 0 <= cz < _GRID["nz"]):
        return False
    i = cz * _GRID["nx"] + cx
    return bool(_GRID["data"][i >> 3] & (1 << (i & 7)))


def _movers() -> list:
    """Moving walls right now (Station's trains: login_flow sets the hook)."""
    hook = _STATE.get("movers_hook")
    if hook is None:
        return []
    try:
        return hook() or []
    except Exception:
        return []


def _behind_mover(src, dst, movers) -> bool:
    if not movers:
        return False
    from . import hazards
    skip = _sight_skip()
    return any(hazards.blocks(src, dst, m, skip) for m in movers)


# How much of a sight line next to each end the grid check leaves out (the
# spot the eyes / the body stand in). It was 30 cm: a thin wall that close to
# a bot or to the player it aimed at didn't count, and bots shot players
# hugging cover through it (Nov 3, a player / Rust's hut screenshot). At 15 cm the official players' hit
# lines stay as clear as before (Rust 90.20 -> 90.05%, Tower 93.46 ->
# 93.19%, Station, Oceanfront unchanged, Mart 90.87 -> 90.80%).
SIGHT_SKIP_CM = 15.0


def _sight_skip() -> float:
    v = _STATE.get("sight_skip_cm")
    try:
        return float(v) if v is not None else SIGHT_SKIP_CM
    except (TypeError, ValueError):
        return SIGHT_SKIP_CM


def line_of_sight(a, b, rise_a: float = EYE_HEIGHT, rise_b=SIGHT_TARGET_HEIGHTS) -> bool:
    """Can someone standing at a (feet, cm) see someone standing at b? With
    a 3D grid: from rise_a above a to any of the rise_b heights above b."""
    g = _STATE.get("sight3d")
    if g is not None:
        src = (float(a[0]), float(a[1]) + rise_a, float(a[2]))
        bx, by, bz = float(b[0]), float(b[1]), float(b[2])
        movers = _movers()
        skip = _sight_skip()
        for h in rise_b:
            dst = (bx, by + h, bz)
            if g.clear(src, dst, skip, skip) and not _behind_mover(src, dst, movers):
                return True
        return False
    if not _GRID:
        return True
    if abs(a[1] - b[1]) > LOS_MAX_HEIGHT_GAP:
        return False
    dist = math.hypot(b[0] - a[0], b[2] - a[2])
    steps = max(1, int(dist / (_GRID["cell"] / 2)))
    run = 0
    for i in range(1, steps):
        t = i / steps
        if _walkable(a[0] + (b[0] - a[0]) * t, a[2] + (b[2] - a[2]) * t):
            run = 0
        else:
            run += 1
            if run >= LOS_BLOCK_CELLS * 2:
                return False
    return True


# Difficulty (npc_modifier.xml bot_easy / bot_normal: ai_accuracy and
# gun damage modifiers), per shot.
DIFFICULTY = {
    "bot_easy": {"hit": 0.18, "damage": 10.0, "sight": 2200.0, "reaction": (0.7, 1.1)},
    "bot_normal": {"hit": 0.32, "damage": 14.0, "sight": 3000.0, "reaction": (0.4, 0.7)},
    # Default bots: a lower-level real player. Measured on 1,463 players in
    # 194 official TDM matches (Oct 22); the bottom third by K/D (K/D 0.45,
    # 1.1 kills a minute) hit 14% of their shots with full gun damage, 6% of
    # hits to the head, fire bursts of ~9 shots ~90 ms apart with ~1.6 s
    # between bursts, shoot on the move 84% of the time, fight at ~11 m and
    # answer being shot in ~0.32 s. "damage" is only the fallback for guns
    # the damage table doesn't know.
    None: {"hit": 0.15, "damage": 12.0, "sight": 2500.0, "reaction": (0.35, 0.7), "real_damage": True,
           "aim": (0.45, 0.30, 0.01)},
}
# "aim" (on target, hit chance on target, hit chance off target): players
# don't hit at random. A burst is either on target or spraying around it;
# overall ~13% of shots hit, as the low-level players did. The chance of a
# burst being on target falls with distance (range_factor). Oct 27 (the owner:
# bots "sometimes too accurate"): on-target bursts were (0.35, 0.42), so one
# burst in three landed about every other bullet and killed in one go; now
# more bursts are on target and each lands fewer (same ~14% overall).
# Nov 10, a player; the owner's pick:
# against a player who hasn't moved for STILL_SECONDS, a burst is on target
# AIM_STILL of the time instead of the aim table's 0.45 (by range as
# before); a moving player as before. Standing still costs, as against
# players. "bots_aim_still": 0 = the table's chance for everyone.
AIM_STILL = 0.65
STILL_SECONDS = 1.0
STILL_CM = 20.0             # less than this from where they stopped: still (aiming, leaning, crouching)


def standing_still(target: int, now: float | None = None) -> bool:
    """A real player who hasn't moved for STILL_SECONDS."""
    p = _PLAYERS.get(target)
    if not p or p.get("still_since") is None:
        return False
    now = time.monotonic() if now is None else now
    return now - p["still_since"] >= STILL_SECONDS


def _burst_on_target_chance(aim, kind: str, target, now: float) -> float:
    still = _STATE.get("aim_still", AIM_STILL)
    if still and kind == "player" and standing_still(target, now):
        return max(aim[0], still)
    return aim[0]


HEADSHOT_SHARE = 0.06
# where the other hits land (Attack part numbers: 1 neck, 2 chest, 3 stomach,
# 4 upper arm, 5 leg, 6 lower arm)
BODY_PARTS = ((2, 0.40), (3, 0.22), (5, 0.14), (4, 0.10), (6, 0.08), (1, 0.06))


# The Ballistic Shield against bots (Oct 26). A player's shots are
# decided by the shooter's game, which sees the shield; a bot's shots are
# decided here, and ignored it. Official, hits on players with the shield in
# hand (1,161 in the replays) against other guns: from the front (within 60
# degrees of where they faced) about two of three bullets that would have
# hit the neck, chest, stomach or arms never landed (relative to the head
# and legs, which show above and below it); from the side or back it made
# no difference.
SHIELD_GUN = 209
SHIELD_PISTOL = 210        # the shield's handgun (gun_info "Shield_Pistol", weapon slot 12)
SHIELD_PISTOL_ITEM, SHIELD_PISTOL_SLOT = 2017, 12
# The shield's handgun as a Desert Eagle (Nov 22, the owner; it was a copy of the TAC-OPS, 40 / 25
# damage within 6 / 10 m). With match_settings "shield_pistol_deagle" (default off) its bullets take the Desert
# Eagle's damage, ranges and part rates (60 / 33 within 10 / 14 m); the game's own fire rate, spread and recoil
# come with the launcher's gun_info (fov/shield_slot.py).
SHIELD_PISTOL_LIKE = 185
SHIELD_PISTOL_LIKE_FIELDS = ("damage", "damage_sub", "range_min", "range_max", "rates", "max_range")
SHIELD_ARC = 60.0                    # degrees either side of where the holder faces
SHIELD_BLOCK = 0.65
SHIELD_COVERS = (1, 2, 3, 4, 6)      # Attack parts: neck, chest, stomach, upper / lower arm


def holds_shield(entity: int) -> bool:
    hook = _STATE.get("holds_shield_hook")
    if hook is None:
        return False
    try:
        return bool(hook(entity))
    except Exception:
        return False


def shield_blocks(target: int, src, part: int, roll=None) -> bool:
    """True when a bot's bullet from src that would hit `part` of real player
    `target` hits their Ballistic Shield instead."""
    import random
    p = _PLAYERS.get(target) or {}
    if part not in SHIELD_COVERS or p.get("pos") is None or p.get("yaw") is None or src is None:
        return False
    if not holds_shield(target):
        return False
    diff = (_yaw_to(p["pos"], src) - int(p["yaw"])) & 0xFFFF
    if diff > 0x8000:
        diff = 0x10000 - diff
    if diff / 65536 * 360 > SHIELD_ARC:
        return False
    return (random.random() if roll is None else roll) < SHIELD_BLOCK


# The Ballistic Shield against blasts (Nov 1, Secure Point on
# Titan). Official recordings (1,208 with Attacks): a blast never did
# less to a holder (all 82 that landed did full damage, front or back); from
# in front it landed in full or not at all. Of the holders in a blast's reach
# with it within 60 degrees of their facing, 12 of 48 got an Attack (everyone
# else in reach: 84%, walls included): 0 of 16 within 45 degrees and 4 m, 7
# of 21 within 45 degrees further out, 5 of 11 at 45-60 degrees. Stance made
# no difference. Side and back: as without a shield (34 of 41).
SHIELD_BLAST_CLOSE = (45.0, 400.0)       # within this angle and distance (cm): always stopped
SHIELD_BLAST_STOP_NEAR_ANGLE = 0.6       # within 45 degrees, further out
SHIELD_BLAST_STOP_WIDE = 0.45            # 45-60 degrees


def shield_stops_blast(target: int, at, dist: float, roll=None) -> bool:
    """True when real player `target` holds the Ballistic Shield towards a
    blast at `at` (`dist` cm away) and it takes the whole blast."""
    import random
    p = _PLAYERS.get(target) or {}
    if p.get("pos") is None or p.get("yaw") is None or at is None:
        return False
    if not holds_shield(target):
        return False
    diff = (_yaw_to(p["pos"], at) - int(p["yaw"])) & 0xFFFF
    if diff > 0x8000:
        diff = 0x10000 - diff
    deg = diff / 65536 * 360
    if deg > SHIELD_ARC:
        return False
    if deg <= SHIELD_BLAST_CLOSE[0] and dist < SHIELD_BLAST_CLOSE[1]:
        return True
    rate = SHIELD_BLAST_STOP_NEAR_ANGLE if deg <= SHIELD_BLAST_CLOSE[0] else SHIELD_BLAST_STOP_WIDE
    return (random.random() if roll is None else roll) < rate


def _hit_line_clear(a, b, aim_h: float) -> bool:
    """Is the line from a bot's eyes at a to aim_h above b clear (the grid,
    with the usual _sight_skip at each end, and the movers)? Nov 9 (bot_kill lines): sight and exposure are looked up at most every
    SIGHT_RECHECK and at fixed heights, so 2 of 73 kills landed through a
    ledge or wall on a part that line never reached: legs below a ledge on
    Outpost, a head behind cover on Broadcast. True without a 3D grid or
    with "bot_hit_line_check" off."""
    g = _STATE.get("sight3d")
    if g is None or not _STATE.get("hit_line_check", True):
        return True
    src = (float(a[0]), float(a[1]) + EYE_HEIGHT, float(a[2]))
    dst = (float(b[0]), float(b[1]) + float(aim_h), float(b[2]))
    skip = _sight_skip()
    try:
        return bool(g.clear(src, dst, skip, skip)) and not _behind_mover(src, dst, _movers())
    except Exception:
        return True


# A custom room's "Head shot only" ("Set the game as head shot only mode", Nov 26; room_options headshot_only, match setting "room_headshot_only"): a gun's bullet does
# damage only on the head, for players and bots alike. Knives, grenades, launchers, fire and the like still hurt
# anywhere. Bots go for the head in such a room: HEADSHOT_ONLY_SHARE of their hits that land reach it (the rest
# go into the body and do nothing).
HEADSHOT_ONLY_SHARE = 0.35
HEADSHOT_ONLY_TYPES = ("bullet", "bullet_ar", "bullet_sr", "bullet_smg", "arrow", "laser")


def headshot_only_blocks(weapon: int, part: int) -> bool:
    """True when the room is Head shot only and this gun hit is not on the head (it does no damage)."""
    if not _STATE.get("headshot_only") or part == 0:
        return False
    return (GUNS.get(weapon) or {}).get("type") in HEADSHOT_ONLY_TYPES


def _bot_hit(diff: dict, dist: float, wp: dict | None = None, exposed=None):
    """(damage, part) of one bot bullet that hits (exposed: the parts the
    bot can see, see exposed_parts; None = all)."""
    import random
    wp = _profile() if wp is None else wp
    head_share = HEADSHOT_ONLY_SHARE if _STATE.get("headshot_only") else HEADSHOT_SHARE
    if exposed is not None and exposed != ALL_PARTS:
        weights = [(p, w) for p, w in ((0, head_share),) + BODY_PARTS if p in exposed]
        total = sum(w for _p, w in weights)
        r, part = random.random() * total, (weights[0][0] if weights else 2)
        for p, w in weights:
            r -= w
            if r <= 0:
                part = p
                break
    elif random.random() < head_share:
        part = 0
    else:
        r, part = random.random(), 2
        for p, w in BODY_PARTS:
            r -= w
            if r <= 0:
                part = p
                break
    if diff.get("real_damage") and not wp.get("damage_set"):
        dmg = gun_damage(wp["weapon"], part, dist)
        if dmg is not None:
            return dmg, part
    return diff["damage"], part
# What a bot notices: enemies in front of it (FOV_DEGREES wide), anyone
# very close, and whoever shot it in the last THREAT_SECONDS. It fires only
# after a reaction time from first seeing a target, and hits less often far
# away (hit chance x RANGE_FACTOR, from 1.3 up close down to 0.4).
FOV_DEGREES = 130.0
CLOSE_AWARE = 500.0
THREAT_SECONDS = 3.0
TEST_HIT_CHANCE = None    # testing override for every difficulty; None = use the table
BOT_WEAPON = 1           # gun_info.xml index (1 = AK12) shown in the kill feed / death screen

# Bot weapon per mode: the TDM variants force a weapon class on the players
# (player_role.lua: team_sniper_player, shotgun_player, pistol_player), so
# the bots fight with one of that class too. weapon = gun_info.xml index for
# the kill feed / death screen; burst/interval/pause pace the shots; hit and
# damage scale the difficulty table, sight scales its range (cap: at most).
WEAPON_PROFILES = {
    "rifle": {"weapon": BOT_WEAPON, "burst": BURST_SHOTS, "interval": SHOT_INTERVAL,
              "pause": BURST_PAUSE, "hit": 1.0, "damage": 1.0, "sight": 1.0},
    # sniper hit 2.2: a bot takes its time with each shot (it was 0.7: about
    # 1 in 10 shots landed, Oct 25 a player)
    # scope: time to scope in before the first shot at a new target, on top
    # of the reaction time (Oct 27; they fired at once on sight, "trigger bot", "triple noscope")
    "sniper": {"weapon": 124, "burst": (1, 1), "interval": 0.0, "pause": (2.2, 3.8),   # CHEYTAC
               "hit": 2.2, "damage_set": 100.0, "sight": 1.6, "scope": (0.6, 1.0)},
    "shotgun": {"weapon": 191, "burst": (1, 1), "interval": 0.0, "pause": (0.9, 1.4),  # SPAS12
                "hit": 1.3, "damage_set": 45.0, "sight": 1.0, "sight_cap": 1400.0},
    "pistol": {"weapon": 180, "burst": (2, 3), "interval": 0.3, "pause": (0.8, 1.6),   # M1911
               "hit": 1.0, "damage": 1.4, "sight": 0.8},
    # Firefly War (47, cut): fire_fly_war_player's Python (gun_info 55 a body
    # hit, six rounds, 150 a minute)
    "python": {"weapon": 184, "burst": (1, 2), "interval": 0.45, "pause": (0.9, 1.6),
               "hit": 1.0, "damage": 1.0, "sight": 0.9},
    # Crossbow Battle (65): one bolt, a kill on a body hit (gun_info damage
    # 100), reloaded between shots; Rocketman (62): the WOLVERINE_EVENT
    # launcher (damage 200), a slow shot. Guesses, as no recording has them.
    "crossbow": {"weapon": 194, "burst": (1, 1), "interval": 0.0, "pause": (1.8, 2.8),
                 "hit": 1.2, "damage_set": 100.0, "sight": 1.0, "scope": (0.3, 0.6)},
    "rocket": {"weapon": 249, "burst": (1, 1), "interval": 0.0, "pause": (2.6, 4.0),
               "hit": 1.1, "damage_set": 100.0, "sight": 1.0, "sight_cap": 3000.0},
    # Snowball (69): thrown, short range, gun_info contact damage 35
    "snowball": {"weapon": 252, "burst": (1, 1), "interval": 0.0, "pause": (0.8, 1.4),
                 "hit": 1.0, "damage_set": 35.0, "sight": 0.8, "sight_cap": 2000.0,
                 # one ball in hand: no reload to show after each throw (Nov
                 # 12), the next
                 # ball is there at once ("bot_snowball_reload": true = before)
                 "no_reload": True},
    # Melee (25, gamemode_knf.lua, knife_player: no guns): the bots go for
    # every enemy they see with their knife (_knife_swing) and never shoot
    "melee": {"weapon": MELEE_WEAPON, "burst": (1, 1), "interval": 0.0, "pause": (1.0, 1.5),
              "hit": 1.0, "damage": 1.0, "sight": 1.0, "melee": True},
}
_STATE.setdefault("weapon_profile", "rifle")


def set_weapon_profile(name: str | None) -> None:
    _STATE["weapon_profile"] = name if name in WEAPON_PROFILES else "rifle"


def _profile() -> dict:
    return WEAPON_PROFILES.get(_STATE.get("weapon_profile"), WEAPON_PROFILES["rifle"])


def bot_weapon(entity: int | None = None) -> int:
    """The gun a bot fights with (kill feed, hits): a mode's own per bot
    (GunGame: the bot's level gun, _STATE["bot_gun_hook"]), else the bot's
    class gun, else the mode's."""
    hook = _STATE.get("bot_gun_hook")
    if hook is not None and entity is not None:
        try:
            gun = hook(entity)
        except Exception:
            gun = None
        if gun:
            return int(gun)
    bot = _STATE["bots"].get(entity) if entity is not None else None
    if bot is not None and bot.get("gun"):
        return int(bot["gun"])
    return _profile()["weapon"]


# Bot classes (Oct 25, the owner; a player). Each bot
# now carries a primary official players carried (login_flow.dress_bots),
# and fights the way that gun fires: its own damage (when the difficulty
# uses real damage), its rate of fire and burst length, a bolt action like
# a sniper, one pull per shot for semi-automatics, a shotgun up close.
GUN_FIRE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "gun_fire.json")
_GUN_FIRE: dict = {}


def gun_fire(gun: int):
    """(weapontype, firemode, fire_rate ms, triggertime ms, shots) from
    gun_info.xml, or None."""
    if not _GUN_FIRE:
        try:
            with open(GUN_FIRE_PATH, encoding="utf-8") as fh:
                _GUN_FIRE.update({int(k): v for k, v in json.load(fh)["guns"].items()})
        except (OSError, ValueError, KeyError):
            _GUN_FIRE[-1] = None
    row = _GUN_FIRE.get(int(gun))
    return tuple(row) if row else None


# Custom room weapon types set Unused (Nov 26). login_flow.room_options reads the room's bits,
# _STATE["room_bans"] holds them for the match (match setting "room_weapon_bans"): bit 0 Assault Rifle, 1 SMG,
# 2 Sniper Rifle, 3 LMG, 4-7 Secondary, 8 Melee, 14 Shield. A gun's type is its gun_fire weapon type (gun_info:
# 0 assault rifle, 1 SMG, 2 sniper, 3 LMG, 4 pistol, 5 shotgun, 6 machine pistol, 8 melee, 14 shield; 9 holds both
# launchers and grenades, so it isn't banned by type).
ROOM_BAN_BITS = {0: 0x1, 1: 0x2, 2: 0x4, 3: 0x8, 4: 0xF0, 5: 0xF0, 6: 0xF0, 8: 0x100, 14: 0x4000}
ROOM_BAN_MELEE = 0x100
ROOM_BAN_LETHAL = 0x200         # bit 9 Lethal: the frag a bot throws (bot_grenades)


def room_banned(gun: int) -> bool:
    """The running custom room set this gun's type Unused."""
    bans = int(_STATE.get("room_bans") or 0)
    if not bans or not gun:
        return False
    f = gun_fire(gun)
    if f is None:
        info = GUNS.get(gun) or {}
        bit = 0x4 if info.get("type") == "bullet_sr" else 0xF0 if info.get("type") in ("launcher", "rocket") else 0
    else:
        bit = ROOM_BAN_BITS.get(int(f[0]), 0)
    return bool(bans & bit)


# (Dec 17, test server custom room) The Dec 16 room rules missed three ways round them: a bot with no class
# of its own (a room whose bans leave the class pool empty: Melee only, or Team Sniper with Sniper Rifle Unused) fights
# with the mode's gun (Team Sniper's CheyTac, bot_weapon / bot_profile), which room_melee_only never looked at, so it
# shot and killed with it; a bot kept from an earlier match kept that match's class, banned or not; and a gun handed
# to weapon_drop (a pickup's swap) or picked up from the ground skipped the ban. Now the gun a bot fights with is the
# one checked, kept bots with a banned class are dressed again, and no banned gun is dropped, laid or picked up.
# Match setting "room_ban_strict" (on by default); false = the Dec 16 rules alone.


def room_ban_strict() -> bool:
    return _STATE.get("room_ban_strict", True) is not False


def room_melee_only(bot: dict | None) -> bool:
    """A custom room set every type of this bot's gun Unused but left Melee (Dec 16, a "Melee only" room): the bot keeps the mode's gun when the room leaves it none (login_flow's class pool), so it
    fights with its knife only, as in Melee. Match setting "room_ban_knife_bots" (on): false = as before."""
    bans = int(_STATE.get("room_bans") or 0)
    if not bans or bot is None or bans & ROOM_BAN_MELEE or not _STATE.get("room_ban_knife_bots", True):
        return False
    if bot.get("npc"):
        return False
    gun = bot.get("gun")
    if not gun and room_ban_strict():
        gun = _profile().get("weapon")         # no class of its own: the mode's gun is what it would fight with
    return bool(gun) and room_banned(int(gun))


def gun_kind(gun: int) -> str:
    """rifle (automatic rifles, SMGs, LMGs), dmr (one shot per pull),
    sniper (bolt action), shotgun or pistol."""
    f = gun_fire(gun)
    if f is None:
        info = GUNS.get(gun) or {}
        return "sniper" if info.get("type") == "bullet_sr" else "rifle"
    wtype, firemode, rate = f[0], f[1], f[2]
    if wtype == 5 or (len(f) > 4 and f[4] >= 8):
        return "shotgun"
    if wtype == 4:
        return "pistol"
    if wtype == 2 and (firemode == 1 or rate >= 500):
        return "sniper"
    if firemode == 1:
        return "dmr"
    return "rifle"


# Bots with semi-automatic rifles and pistols (Dec 22). A pistol's shots were 300 ms apart, two or three and a pause; a semi-automatic rifle's 250.
# Real players, 118 official recordings, time between two shots of a volley (first quarter, median, third quarter, ms):
# M1911 171/191/204, Px4 145/156/168, M9A1 149/191/207, Python 190/228/341, Desert Eagle 369/397/478, Luger 128/163/203,
# P30 162/180/196, shield's handgun 139/161/194, HK417 162/180/239, M39 EMR 149/178/215; the guns' own limit is 90-200.
# Volleys: 3 / 4 / 6 shots (Desert Eagle 1-3), 1.0-2.7 s apart. With match setting "bot_semi_auto_pace" (off) a bot
# shoots at a player's pace: the default bots the median, bot_easy the slow quarter, bot_normal (the strong ones) the
# quick quarter; a gun nobody was seen with, its fire rate x SEMI_FACTORS (what those ten came to).
SEMI_GAPS_MS = {180: (171, 191, 204), 182: (145, 156, 168), 183: (149, 191, 207), 184: (190, 228, 341),
                185: (369, 397, 478), 186: (128, 163, 203), 187: (162, 180, 196), 210: (139, 161, 194),
                4: (162, 180, 239), 23: (149, 178, 215)}
SEMI_FACTORS = (1.35, 1.6, 1.95)
SEMI_SPREAD = 0.15                     # each gap this much shorter or longer
SEMI_BURST, SEMI_PAUSE = (3, 6), (1.0, 1.9)
SEMI_HEAVY_MS = 300                    # a median from here on (Desert Eagle): fewer shots a volley
SEMI_HEAVY_BURST, SEMI_HEAVY_PAUSE = (1, 3), (0.8, 1.4)


def semi_gap(gun: int) -> float | None:
    """Seconds between two shots of a volley with this semi-automatic rifle or pistol; None for another kind."""
    f = gun_fire(int(gun))
    if f is None or f[1] != 1 or not (f[0] == 4 or f[0] in (0, 1, 2, 3)) or f[2] >= 500:
        return None
    k = {"bot_easy": 2, "bot_normal": 0}.get(_STATE.get("modifier"), 1)
    row = SEMI_GAPS_MS.get(int(gun))
    return max(float(f[2]), row[k] if row else f[2] * SEMI_FACTORS[k]) / 1000.0


def _semi_pace(wp: dict) -> dict:
    if not _STATE.get("semi_auto_pace") or wp.get("melee") or not wp.get("weapon"):
        return wp
    gap = semi_gap(wp["weapon"])
    if gap is None:
        return wp
    heavy = (SEMI_GAPS_MS.get(int(wp["weapon"])) or (0, gap * 1000))[1] >= SEMI_HEAVY_MS
    return dict(wp, interval=gap, spread=SEMI_SPREAD, burst=SEMI_HEAVY_BURST if heavy else SEMI_BURST,
                pause=SEMI_HEAVY_PAUSE if heavy else SEMI_PAUSE)


def _shot_gap(wp: dict) -> float:
    import random
    s = wp.get("spread")
    return wp["interval"] * random.uniform(1.0 - s, 1.0 + s) if s else wp["interval"]


def bot_profile(bot: dict | None, ent: int | None = None) -> dict:
    """bot_profile_of at a player's pace for a semi-automatic gun ("bot_semi_auto_pace")."""
    return _semi_pace(bot_profile_of(bot, ent))


def bot_profile_of(bot: dict | None, ent: int | None = None) -> dict:
    """The weapon profile a bot fights with: the mode's (Team Sniper,
    Shotgun and Pistol modes force one kind) shaped by the bot's own gun.
    With `ent`, a mode's own gun for that bot comes first (Gun Game's level
    gun, bot_gun_hook), as in bot_weapon: Nov 19, a player: a report. The shots went out as the level gun (bot_weapon) at the
    bursts and rate of the bot's class gun (an automatic rifle).
    match_settings "gg_bot_profile" (default off)."""
    mode_wp = _profile()
    gun = (bot or {}).get("gun")
    if ent is not None and _STATE.get("gg_bot_profile", False):
        hook = _STATE.get("bot_gun_hook")
        if hook is not None:
            try:
                level_gun = hook(ent)
            except Exception:
                level_gun = None
            if level_gun:
                gun = int(level_gun)
    if not gun:
        return mode_wp
    kind = gun_kind(gun)
    mode_kind = _STATE.get("weapon_profile") or "rifle"
    if mode_kind != "rifle" and kind != mode_kind:
        return mode_wp
    wp = dict(WEAPON_PROFILES["sniper" if kind == "sniper" else "shotgun" if kind == "shotgun"
                              else "pistol" if kind == "pistol" else "rifle"])
    wp["weapon"] = int(gun)
    wp["kind"] = kind
    f = gun_fire(gun)
    if kind in ("rifle", "dmr") and f is not None and f[2] > 0:
        interval = max(0.05, min(0.4, f[2] / 1000.0))
        if kind == "dmr":
            wp.update(burst=(2, 4), interval=max(0.25, max(f[2], f[3]) / 1000.0), pause=(0.9, 1.8))
        elif f[0] == 1:                     # SMG: quick, a bit longer bursts
            wp.update(burst=(8, 14), interval=interval)
        elif f[0] == 3:                     # LMG: long bursts
            wp.update(burst=(10, 20), interval=interval)
        else:
            wp.update(interval=interval)
    if kind in ("sniper", "shotgun", "pistol"):
        wp.pop("damage_set", None)          # the gun's own damage (gun_damage)
    return wp


# Bots' shotguns (Dec 17). A player's shotgun fires 8 pellets (gun_damage.json "shots"); the game sends a
# hit for each pellet that lands and the server an Attack bf each, every pellet's damage by its range (gun_damage:
# the SPAS-12 24 up to 5 m, 8 from 10 m). Official recordings here, 1,526 landing shotgun shots (bf, weapon 188-192,
# same shooter, target and 40 ms): 1-8 pellets, a mean of 3.0 within 5 m, 2.5 at 5-10 m, 2.3 at 10-15 m, 2.0 beyond
#A bot's shotgun shot was one roll for one pellet; in Shotgun TDM a bot whose own gun
# wasn't a shotgun did the mode's flat 45 at any range (WEAPON_PROFILES "damage_set"); its chance to land fell off
# over the profile's 14 m sight, not the gun's range; and a miss passed 0.7-1.5 m beside the body (BOT_MISS_RING_CM),
# inside the spread the watching game draws round the shot's line, so misses looked like hits.
# match_settings "bot_shotgun_pellets": a landing shot hits with 1-8 pellets as the official
# ones did by range, each with its own part and range damage; the chance to land falls off past the gun's own
# range_max; a miss passes SHOTGUN_MISS_SPREAD x the distance further out. False = as before.
SHOTGUN_BANDS_CM = (500.0, 1000.0, 1500.0)
SHOTGUN_PELLET_HITS = (                       # P(1..8 pellets | the shot lands), by band (official)
    (0.283, 0.183, 0.162, 0.121, 0.149, 0.073, 0.021, 0.007),
    (0.367, 0.220, 0.140, 0.130, 0.076, 0.034, 0.024, 0.009),
    (0.403, 0.250, 0.188, 0.056, 0.049, 0.000, 0.049, 0.007),
    (0.462, 0.192, 0.231, 0.038, 0.077, 0.000, 0.000, 0.000),
)
SHOTGUN_MISS_SPREAD = 0.12      # (a guess: about 7 degrees; no gun_info spread field is read) extra miss offset per cm


def is_shotgun(gun) -> bool:
    try:
        return bool(gun) and gun_kind(int(gun)) == "shotgun"
    except (TypeError, ValueError):
        return False


def shotgun_pellets_on(wp: dict | None) -> bool:
    return bool(_STATE.get("bot_shotgun_pellets")) and wp is not None and is_shotgun(wp.get("weapon"))


# How often a bot's shotgun shot lands. Real players, 118 official recordings,
# shots with someone within 10 degrees of their line: this share of them hurt somebody, by the distance to that one (230,
# 333, 354, 316, 271, 129 and 112 shots). A bot's chance was 0.15 (its rifle's, x1.3) less the distance over the gun's 10
# m: 0.18 at 5 m, 0.08 at 10 m (a test server match: 108 of 902 landed). Match setting "bot_shotgun_human" (off): the players' share
# for the default bots, SHOTGUN_LANDS_BY of it for the easy and the strong ones.
SHOTGUN_LANDS = ((300.0, 0.43), (500.0, 0.51), (750.0, 0.50), (1000.0, 0.46), (1500.0, 0.41), (2000.0, 0.22), (3000.0, 0.13))
SHOTGUN_LANDS_BY = {"bot_easy": 0.6, "bot_normal": 1.2}


def shotgun_lands(dist: float) -> float:
    share = next((v for d, v in SHOTGUN_LANDS if dist < d), 0.05)
    return share * SHOTGUN_LANDS_BY.get(_STATE.get("modifier"), 1.0)


def pellet_count(dist: float, rng=None) -> int:
    """How many of a landing shot's pellets hit, drawn from the official shots at that range."""
    import random
    rng = rng or random
    band = sum(1 for b in SHOTGUN_BANDS_CM if dist > b)
    r = rng.random()
    for i, w in enumerate(SHOTGUN_PELLET_HITS[band]):
        r -= w
        if r <= 0:
            return i + 1
    return 1


def shotgun_hits(diff: dict, dist: float, wp: dict, exposed, first) -> list:
    """[(damage, part)] of a landing shotgun shot: the first pellet as rolled, the rest with their own parts, each
    with its range damage (gun_damage), never a mode's flat damage."""
    wp2 = dict(wp)
    wp2.pop("damage_set", None)
    out = [first]
    for _ in range(pellet_count(dist) - 1):
        out.append(_bot_hit(dict(diff, real_damage=True), dist, wp2, exposed))
    gun = int(wp["weapon"])
    fixed = []
    for dmg, part in out:
        real = gun_damage(gun, part, dist)
        fixed.append((real if real is not None else dmg, part))
    return fixed


def _combat_diff(wp: dict | None = None) -> dict:
    """The difficulty table entry with a weapon profile applied (the mode's
    unless given)."""
    base = DIFFICULTY.get(_STATE.get("modifier"), DIFFICULTY[None])
    wp = _profile() if wp is None else wp
    hit = TEST_HIT_CHANCE if TEST_HIT_CHANCE is not None else base["hit"]
    sight = base["sight"] * wp.get("sight", 1.0)
    if wp.get("sight_cap"):
        sight = min(sight, wp["sight_cap"])
    falloff = sight
    m = MAP_SIGHT_M.get(_STATE.get("map_name") or "") if _STATE.get("bot_map_sight") else None
    if m and not wp.get("sight_cap") and not wp.get("melee"):
        sight = max(sight, min(m * 100.0, MAP_SIGHT_CAP))
    return {"hit": min(0.9, hit * wp.get("hit", 1.0)),
            "damage": wp.get("damage_set") or base["damage"] * wp.get("damage", 1.0),
            "sight": sight, "falloff": falloff, "reaction": base.get("reaction", (0.45, 0.8)),
            "real_damage": base.get("real_damage", False), "aim": base.get("aim")}


# The bomb carrier plants first (Dec 17). The carrier's route led to its site (snd._roles, bot "focus"), but any
# enemy it saw, out to its full sight (25 m, more with "bot_map_sight"), made it stop, fight and then push towards
# them (_fight_route), as any bot; with "bots_act_break_on_enemy" (on everywhere) the same far enemy kept it from
# starting the plant and broke a plant under way. With match_settings "snd_carrier_plants_first" (snd.py sets bot
# "carrier_run" on the carrier before the plant) an enemy farther than CARRIER_NEAR_CM is fought on the move, the
# carrier keeps to its route as a flag carrier does, and only one that close stops it, keeps it from planting or
# breaks its plant.
CARRIER_NEAR_CM = 1000.0        # (a pick: "nearby"; the test server's check can move it)


def carrier_keeps_going(bot: dict, tpos) -> bool:
    """The bomb carrier, with "snd_carrier_plants_first", and this enemy not near: it keeps to its site."""
    if not _STATE.get("snd_carrier_first") or not bot.get("carrier_run") or tpos is None or bot.get("pos") is None:
        return False
    return math.hypot(tpos[0] - bot["pos"][0], tpos[2] - bot["pos"][2]) > CARRIER_NEAR_CM


def _yaw_to(src, dst) -> int:
    """The game's yaw (u16) facing from src to dst. Its forward direction is
    (-sin, cos): checked against 875 moves in official replay 00 (heading
    error 9 deg this way, 75 deg with +sin). Oct 22: bots used +sin and so
    faced a mirrored direction while running and shooting."""
    return int(math.atan2(-(dst[0] - src[0]), dst[2] - src[2]) / (2 * math.pi) * 65536) & 0xFFFF


def _in_view(bot: dict, pos, d: float, threat_ent, ent, now: float) -> bool:
    if d <= CLOSE_AWARE:
        return True
    t = bot.get("threat")
    if t is not None and t[0] == ent and now - t[1] < THREAT_SECONDS:
        return True
    diff = (_yaw_to(bot["pos"], pos) - bot.get("yaw", 0)) & 0xFFFF
    if diff > 0x8000:
        diff = 0x10000 - diff
    return diff / 65536 * 360 <= FOV_DEGREES / 2


# An NPC's own aim and gun damage (Dec 18; npc_modifier.xml, login_flow "npc_modifiers"): bot "npc_mods"
# {"min", "max", "ramp_ms", "near_cm", "near", "damage"}. Its shots land min of the time on a new target, rising to max
# over ramp_ms on the same one, and near within near_cm of it (ai_accuracy); each hit does the gun's damage x damage
# (gun_info damage: the Mission rifleman x0.05, a Takeover Sentinel x0.5). The rest (cover, range) as any bot.
# AI Team Deathmatch (Easy) by the game's own file (Dec 22). DIFFICULTY's "bot_easy" hits with 18% of its shots from the
# first one on; npc_modifier.xml says 5% on an enemy just seen, up to 20% after 1.5 s, 50% within 4 m, and 0.3 of the gun's
# damage. Match setting "easy_bots_by_file" (default off = the 18% as before).
EASY_BY_FILE = {"min": 0.05, "max": 0.2, "ramp_ms": 1500, "near_cm": 400, "near": 0.5, "damage": 0.3}


def _easy_mods() -> dict | None:
    return EASY_BY_FILE if _STATE.get("modifier") == "bot_easy" and _STATE.get("easy_bots_by_file") else None


def _npc_mod_diff(bot: dict, diff: dict, mods: dict, target, dist: float, now: float) -> dict:
    out = dict(diff)
    if "min" in mods or "max" in mods:
        if bot.get("mod_target") != target:
            bot["mod_target"], bot["mod_t0"] = target, now
        lo = float(mods.get("min", mods.get("max", 0.0)))
        hi = float(mods.get("max", lo))
        ramp = float(mods.get("ramp_ms") or 0.0) / 1000.0
        acc = hi if ramp <= 0 else lo + (hi - lo) * min(1.0, max(0.0, now - float(bot.get("mod_t0", now))) / ramp)
        if mods.get("near_cm") and mods.get("near") is not None and dist <= float(mods["near_cm"]):
            acc = float(mods["near"])
        out.update(hit=max(0.0, min(1.0, acc)), aim=None)
    if mods.get("damage") is not None:
        out.update(real_damage=True, dmg_scale=max(0.0, float(mods["damage"])))
    return out


def range_factor(d: float, sight: float) -> float:
    if d > sight > 0:
        return 0.4 * sight / d          # past the bot's own range (a map's longer sight, bot_map_sight)
    return max(0.4, min(1.3, 1.4 - d / max(sight, 1.0)))


# Sight per map (Nov 26).
# In the official TDM recordings 8-27 % of kills (by map) were made from
# more than 25 m away and 2-18 % from more than 35 m (Rust, Gas Station,
# Hide most); our bots saw 25 m (a rifle) and made 1.5 % of their kills
# past 25 m, none past 35 m (48 h, 1,110 kills). With "bot_map_sight"
# a bot sees as far as 90 % of that map's official kills were made from
# (MAP_SIGHT_M, at most MAP_SIGHT_CAP; never less than its own sight, and
# shotguns, rockets and snowballs keep their caps). Its aim still falls
# off from its own range as before, and beyond that range by the distance
# (range_factor), so a long shot stays possible but rare.
MAP_SIGHT_M = {"airport": 28.3, "broadcast": 26.7, "cruise": 24.9, "dam": 25.9, "farm": 28.6,
               "gas_station": 37.2, "haruyama": 22.8, "hide": 33.3, "ironwork": 23.6, "island": 23.9,
               "mart": 22.6, "observatory": 22.2, "oceanfront": 31.3, "outpost": 30.1, "paloo": 29.9,
               "rust": 47.3, "skypark": 24.3, "station": 27.2, "titan": 31.0, "tower": 21.8}
MAP_SIGHT_CAP = 4500.0    # cm
SEND_ATTACK_FROM_BOTS = True   # Attack bf for bot hits (death screen names the bot)
_STATE.setdefault("score", {0: 0, 1: 0})


def _bot_attack(target: int, attacker: int, src, dst, damage: float, part: int = 6,
                weapon: int | None = None, light: bool = False) -> bytes:
    """Attack bf for a bot's hit: u32 target, u8 part, f32 HP left (named
    damage here for history), u32,
    u32 attacker, u16 weapon, f32 distance, u32 flags, 3 x vec3 (muzzle,
    direction, reverse direction), u8 3, u8 the kind of hit (HIT_KIND).
    weapon: the bot's gun unless given (its knife, _knife_hit); light: the knife's light attack."""
    dx, dy, dz = dst[0] - src[0], dst[1] - src[1], dst[2] - src[2]
    # (Dec 23, a tester: in Cyborg's Highlight sparks and blood hang right in front of the camera) The game draws them at muzzle +
    # direction x distance (0x1403116c1). From the bot's eyes along feet to feet, that was 150 cm over the victim's feet for every
    # part: where their camera is. Official (43,000 hits): chest 123 cm, stomach 94, arms 127 and 121, legs 65, head 149.
    # "bot_hit_point" (off): at the part that was hit. (That it cures the Highlight is for our own test to show.)
    if _STATE.get("bot_hit_point"):
        dy += PART_AIM_HEIGHT.get(part, 120) * stance_scale(target) - EYE_HEIGHT
    dist = math.sqrt(dx * dx + dy * dy + dz * dz) or 1.0
    ux, uy, uz = dx / dist, dy / dist, dz / dist
    if weapon is None:
        weapon = bot_weapon(attacker)
    return (b"\xbf" + struct.pack("<IBfII", target, part, damage, 0, attacker)
            + struct.pack("<HfI", weapon, dist, attack_range_flag(weapon, 1e6 if light else 0.0 if (GUNS.get(weapon) or {}).get(
                "type") == "melee" else dist))
            + struct.pack("<9f", src[0], src[1] + EYE_HEIGHT, src[2], ux, uy, uz, -ux, -uy, -uz)
            + bytes([hit_material(target), hit_kind(weapon, 1)]))


# What the hit lands on, the u8 before the kind in a 66-byte Attack: 3 a
# person, 38 a robot (Nov 11).
# Official, 239k bullet, knife and melee hits in 500 recordings: every hit on
# a character of race guard or shooter (the custom robot, ACE-01, RCE-01,
# the Sentinels...) had 38, every one on race man or woman 3 (or 19); the
# victim's game draws blood for 3 and sparks for 38. Ours sent 3 for every
# hit a bot made and for thrown knives, so robots bled. Blasts (70 bytes)
# have 3 on everyone, as before. "robot_hit_material": false = 3 always.
HIT_PERSON, HIT_ROBOT = 3, 38


def hit_material(target: int) -> int:
    hook = _STATE.get("robot_hook")
    if hook is None or not _STATE.get("robot_hit_material", True):
        return HIT_PERSON
    try:
        return HIT_ROBOT if hook(target) else HIT_PERSON
    except Exception:
        return HIT_PERSON


SIGHT_RECHECK = 0.12   # s: combat_tick runs on every player packet; a bot looks again this often


# A real player's stance (Nov 1). The bots looked for a head at
# 140 cm and a chest at 90 cm whatever the stance, so a player crouched
# behind a car's body still had a head showing over it. The stance is the
# low byte of the u32 at +7 of the player's own state entry: 0x10 crouched,
# 0x20 prone (low bits: on the way between). Official, 125k WeaponFires
# against the shooter's last state in 60 recordings: the shot left 154 cm
# over the feet standing (median), 95 crouched (character_info.xml
# fireheight_crouch 95), 35 prone. Heights the bots check scale with it.
STANCE_MASK = 0x30
STANCE_SCALE = {0x00: 1.0, 0x10: 95.0 / 154.0, 0x20: 35.0 / 154.0, 0x30: 35.0 / 154.0}
# On the way between (low bits 1 = getting up, 2 = going down): the
# official medians for each whole byte (Nov 4, 830k WeaponFires in 300
# recordings). Taken as the stance they had left, a
# player getting up from prone (0x21) counted 35 cm tall instead of 118.
# The other byte of that u32 (moves, jumps, ladders) didn't change the
# height (e.g. 0x10 crouched gave 95 whatever it held).
STANCE_BETWEEN = {0x01: 114.0 / 154.0, 0x02: 93.0 / 154.0, 0x11: 133.0 / 154.0,
                  0x12: 59.0 / 154.0, 0x21: 118.0 / 154.0, 0x22: 73.0 / 154.0}


def stance_scale(ent) -> float:
    """How tall a character stands now, against standing (1.0); bots stand."""
    if not _STATE.get("stance", True):
        return 1.0
    p = _PLAYERS.get(ent)
    if not p:
        return 1.0
    st = int(p.get("stance") or 0) & 0xFF
    between = STANCE_BETWEEN.get(st & (STANCE_MASK | 0x03))
    if between is not None:
        return between
    return STANCE_SCALE.get(st & STANCE_MASK, 1.0)


# Smoke (Nov 8, Titan: a bot standing in the rocket's
# dust sniped them through it). The bots'
# eyes went through everything but walls: smoke grenades and Titan's launch
# dust too. Official smoke grenades (37 in one recording): 99 01 <smoke> 4
# out of the hand, C f5 where it bounces, 1 when it pops (0.3-1.6 s), 6,
# then 1 and 0 when it is done, 15.0 s after the pop. A smoke here is a
# column over where it last bounced before the pop, growing to full size
# in SMOKE_GROW_SECONDS; Titan's dust is the pit's (hazards.clouds, via
# "clouds_hook"). A line that crosses SMOKE_MIN_CHORD of one is blind; two
# people close together inside one still see each other.
SMOKE_GRENADE = 230
SMOKE_RADIUS = 500.0          # cm
SMOKE_BELOW, SMOKE_ABOVE = 100.0, 450.0
SMOKE_GROW_SECONDS = 1.5
SMOKE_SECONDS = 15.5
SMOKE_MIN_CHORD = 150.0       # cm of smoke a line must cross to be blind
_SMOKES: dict = _STATE.setdefault("smokes", {})   # object -> {"t", "at", "pop"}


def smoke_thrown(obj: int, now: float | None = None) -> None:
    now = time.monotonic() if now is None else now
    for k in [k for k, v in _SMOKES.items() if now - v["t"] > 40.0]:
        _SMOKES.pop(k, None)
    _SMOKES[obj] = {"t": now, "at": None, "pop": None}


def smoke_contact(obj: int, pos) -> None:
    """Where a smoke grenade bounced (its thrower's C f5): it pops where it
    last bounced."""
    sm = _SMOKES.get(obj)
    if sm is not None and sm["pop"] is None and pos is not None:
        try:
            at = tuple(float(v) for v in pos[:3])
        except (TypeError, ValueError):
            return
        if all(math.isfinite(v) and abs(v) < 1e6 for v in at):
            sm["at"] = at


def smoke_state(obj: int, state: int, now: float | None = None) -> None:
    sm = _SMOKES.get(obj)
    if sm is None:
        return
    if state == 1 and sm["pop"] is None:
        sm["pop"] = time.monotonic() if now is None else now
    elif state == 0:
        _SMOKES.pop(obj, None)


# The Health Grenade (Nov 12; the owner: everyone, the heal ours to write). In the final game
# it was only ever a map pickup, and the heal was the server's: gun_info 233
# gives it 15 s (durationtime) and a 6 m reach (damagerangemax / max_range),
# popping 1 s after the throw (triggertime), no damage and no heal amount.
# Here it runs as the smoke does (the thrower's game sends 99 01 <obj> 4,
# f5 where it bounces, 1 when it pops, 0 at its end; all passed on), and for
# 15 s from the pop everyone on the thrower's side within HEAL_RADIUS of
# where it last bounced (HEAL_BELOW / HEAL_ABOVE in height) gets
# HEAL_PER_SECOND HP each second up to full, as the Syringe's ChangeHP
# (b9 <entity> 08 <hp>). Free For All: the thrower only. Without the
# thrower's 1 it pops at our own landing point HEAL_TRIGGER_S after the
# throw.
HEALTH_GRENADE = 233
HEAL_RADIUS = 600.0
HEAL_SECONDS = 15.0
HEAL_TRIGGER_S = 1.0
HEAL_PER_SECOND = 5.0
HEAL_BELOW, HEAL_ABOVE = 150.0, 300.0
HEAL_REPORT_WAIT = 0.6        # s past the trigger time to wait for the thrower's 1
_HEALS: dict = _STATE.setdefault("heals", {})   # object -> {"t", "thrower", "at", "guess", "pop", "next"}


def heal_thrown(obj: int, thrower: int, guess=None, now: float | None = None) -> None:
    now = time.monotonic() if now is None else now
    for k in [k for k, v in _HEALS.items() if now - v["t"] > HEAL_SECONDS + 10.0]:
        _HEALS.pop(k, None)
    _HEALS[obj] = {"t": now, "thrower": thrower, "at": None, "guess": guess, "pop": None, "next": None}


def heal_contact(obj: int, pos) -> None:
    """Where a Health Grenade bounced (its thrower's C f5): it heals around
    where it last bounced before it popped."""
    h = _HEALS.get(obj)
    if h is None or h["pop"] is not None or pos is None:
        return
    try:
        at = tuple(float(v) for v in pos[:3])
    except (TypeError, ValueError):
        return
    if all(math.isfinite(v) and abs(v) < 1e6 for v in at):
        h["at"] = at


def heal_state(obj: int, state: int, now: float | None = None) -> None:
    h = _HEALS.get(obj)
    if h is not None and state == 1 and h["pop"] is None:
        h["pop"] = time.monotonic() if now is None else now


def heal_zones(now: float | None = None) -> list:
    """[(object, thrower, centre)] of every Health Grenade healing now."""
    now = time.monotonic() if now is None else now
    out = []
    for obj, h in list(_HEALS.items()):
        if h["pop"] is None and now - h["t"] >= HEAL_TRIGGER_S + HEAL_REPORT_WAIT:
            h["pop"] = h["t"] + HEAL_TRIGGER_S          # the thrower's game said nothing
        at = h["at"] or h["guess"]
        if h["pop"] is None or at is None:
            continue
        if now - h["pop"] >= HEAL_SECONDS:
            _HEALS.pop(obj, None)
            continue
        if now >= h["pop"]:
            out.append((obj, h["thrower"], at))
    return out


def heal_tick(same_side, now: float | None = None) -> list[bytes]:
    """ChangeHP for everyone a Health Grenade heals this second. same_side(a,
    b): a and b on one side (login_flow; Free For All: a == b only)."""
    now = time.monotonic() if now is None else now
    if _STATE.get("finished") or not _HEALS:
        return []
    out = []
    with _STATE["lock"]:
        zones = heal_zones(now)
        if not zones:
            return []
        chars = [(e, p, float(p.get("max_hp") or PLAYER_HP)) for e, p in list(_PLAYERS.items())
                 if not p.get("dead") and p.get("pos") is not None]
        chars += [(e, b, bot_full_hp(b)) for e, b in list(_STATE.get("bots", {}).items())
                  if b.get("hp", 0) > 0 and b.get("pos") is not None and not b.get("npc")]
        healed = set()
        for obj, thrower, at in zones:
            h = _HEALS.get(obj)
            if h is None or (h["next"] is not None and now < h["next"]):
                continue
            h["next"] = (h["next"] or h["pop"]) + 1.0
            if h["next"] <= now:
                h["next"] = now + 1.0
            who = current_entity(thrower)
            for ent, c, full in chars:
                if ent in healed:
                    continue                    # two grenades heal no faster than one
                pos = c["pos"]
                if (math.hypot(pos[0] - at[0], pos[2] - at[2]) > HEAL_RADIUS
                        or not -HEAL_BELOW <= pos[1] - at[1] <= HEAL_ABOVE):
                    continue
                if ent != who and not same_side(who, ent):
                    continue
                hp = float(c.get("hp", full))
                if hp >= full:
                    continue
                c["hp"] = min(full, hp + HEAL_PER_SECOND)
                healed.add(ent)
                out.append(b"\xb9" + struct.pack("<IBf", ent, 8, c["hp"]))
    return out


def smoke_clouds(now: float | None = None) -> list:
    """(x, z, radius, y low, y high) of every smoke up now."""
    now = time.monotonic() if now is None else now
    out = []
    for sm in list(_SMOKES.values()):
        pop, at = sm.get("pop"), sm.get("at")
        if pop is None or at is None or not 0.0 <= now - pop < SMOKE_SECONDS:
            continue
        r = SMOKE_RADIUS * min(1.0, max(0.2, (now - pop) / SMOKE_GROW_SECONDS))
        out.append((at[0], at[2], r, at[1] - SMOKE_BELOW, at[1] + SMOKE_ABOVE))
    hook = _STATE.get("clouds_hook")
    if hook is not None:
        try:
            out.extend(hook(now) or [])
        except Exception:
            pass
    return out


def _chord(a, b, cloud) -> float:
    """cm of the line a-b inside a column (x, z, radius, y low, y high)."""
    cx, cz, r, lo, hi = cloud
    ax, ay, az = a
    dx, dy, dz = b[0] - ax, b[1] - ay, b[2] - az
    length = math.sqrt(dx * dx + dy * dy + dz * dz)
    if length < 1e-6:
        return 0.0
    fx, fz = ax - cx, az - cz
    qa = dx * dx + dz * dz
    qc = fx * fx + fz * fz - r * r
    if qa < 1e-9:
        if qc > 0:
            return 0.0
        t0, t1 = 0.0, 1.0
    else:
        qb = 2.0 * (fx * dx + fz * dz)
        disc = qb * qb - 4.0 * qa * qc
        if disc < 0:
            return 0.0
        sq = math.sqrt(disc)
        t0, t1 = (-qb - sq) / (2.0 * qa), (-qb + sq) / (2.0 * qa)
    if abs(dy) < 1e-9:
        if not lo <= ay <= hi:
            return 0.0
    else:
        y0, y1 = sorted(((lo - ay) / dy, (hi - ay) / dy))
        t0, t1 = max(t0, y0), min(t1, y1)
    t0, t1 = max(t0, 0.0), min(t1, 1.0)
    return max(0.0, t1 - t0) * length


def smoke_between(a, b, now: float | None = None) -> bool:
    """Is the line from a to b (eyes, cm) blind with smoke?"""
    for c in smoke_clouds(now):
        if _chord(a, b, c) >= SMOKE_MIN_CHORD:
            return True
    return False


# A Gorgon's glare (Nov 25, Capture the Flag, clip: a sniper bot shot them standing behind their Gorgon, and
# no bot went for the Gorgon; for a player the light whites out everything behind it). With match setting
# "gorgon_glare": an enemy Gorgon's lamp in a bot's sight within GLARE_CM of its line of sight to someone (between
# them), or within GLARE_DEG of that line before or behind them, hides them from the bot; with nobody else in sight
# it shoots the Gorgon (_targets, while GLARE_SECONDS last).
GLARE_CM = 150.0
GLARE_DEG = 12.0              # the light this close to where it looks, as the bot sees it: blinded that way
GLARE_SECONDS = 2.0
GLARE_REACH = 6000.0          # cm (login_flow.GORGON_RANGE_CM)
GLARE_LAMP_CM = 120.0         # its lamp over its base (login_flow.GORGON_EYE_CM)
GLARE_FACE_DEG = 30.0         # with "gorgon_beam_turn": a bot this far off where its lamp points isn't in the light


def glare_between(bot: dict, eye, body, now: float):
    """(object, pos) of the enemy Gorgon whose light stands on the line eye -> body, or None ("gorgon_glare")"""
    if not _STATE.get("gorgon_glare"):
        return None
    for obj, owner, team, gpos, t in _STATE.get("gorgon_lights") or ():
        if now - t > 1.5:
            continue
        if _STATE.get("ffa"):
            if owner in _STATE["bots"] and _STATE["bots"][owner] is bot:
                continue
        elif team is None or team == bot.get("team"):
            continue
        yaw = (_STATE.get("gorgon_beams") or {}).get(obj)
        if yaw is not None:
            # (Nov 25: beside or behind the Gorgon a bot should see them) its lamp points one way
            # (login_flow._gorgon_beams): only a bot it points at, within GLARE_FACE_DEG, looks into the light
            off = abs((math.atan2(eye[0] - gpos[0], eye[2] - gpos[2]) - yaw + math.pi) % (2 * math.pi) - math.pi)
            if math.degrees(off) > GLARE_FACE_DEG:
                continue
        lamp = (float(gpos[0]), float(gpos[1]) + GLARE_LAMP_CM, float(gpos[2]))
        ab = [body[i] - eye[i] for i in range(3)]
        L2 = sum(v * v for v in ab)
        if L2 <= 0:
            continue
        tt = sum((lamp[i] - eye[i]) * ab[i] for i in range(3)) / L2
        if tt < 0.02:
            continue                           # behind the bot (or at its feet): not in its eyes
        off = math.sqrt(sum((lamp[i] - eye[i] - ab[i] * tt) ** 2 for i in range(3)))
        to_lamp = math.dist(eye, lamp)
        # (a player) the light near the line, or within GLARE_DEG of
        # it as the bot sees it, before or behind whoever it looks at
        if not ((tt <= 1.0 and off <= GLARE_CM) or math.degrees(math.asin(min(1.0, off / max(to_lamp, 1.0)))) <= GLARE_DEG):
            continue
        if math.dist(eye, lamp) > GLARE_REACH or not line_of_sight(bot["pos"], gpos, rise_b=(GLARE_LAMP_CM,)):
            continue
        bot["glare"] = (obj, list(gpos), now)
        return obj, gpos
    return None


def _glare_target(bot: dict, now: float):
    """("drone", object, pos) of the Gorgon that blinded this bot's view lately ("gorgon_glare"), or None"""
    g = bot.get("glare")
    if not g or not _STATE.get("gorgon_glare") or now - g[2] > GLARE_SECONDS:
        return None
    if not any(obj == g[0] for obj, *_r in (_STATE.get("gorgon_lights") or ())):
        bot.pop("glare", None)                 # gone (shot down, or its time up)
        return None
    return ("drone", g[0], list(g[1]))


def _sees(bot: dict, ent, pos, now: float) -> bool:
    memo = bot.setdefault("sight_memo", {})
    m = memo.get(ent)
    if m is not None and 0 <= now - m[0] < SIGHT_RECHECK:
        return m[1]
    s = stance_scale(ent)
    eye = (float(bot["pos"][0]), float(bot["pos"][1]) + EYE_HEIGHT, float(bot["pos"][2]))
    body = (float(pos[0]), float(pos[1]) + SIGHT_TARGET_HEIGHTS[-1] * s, float(pos[2]))
    if _STATE.get("smoke_blinds", True) and smoke_between(eye, body, now):
        r = False
    elif glare_between(bot, eye, body, now) is not None:
        r = False
    else:
        rise = SIGHT_TARGET_HEIGHTS if s == 1.0 else tuple(h * s for h in SIGHT_TARGET_HEIGHTS)
        r = line_of_sight(bot["pos"], pos, rise_b=rise)
    memo[ent] = (now, r)
    return r


# Cover (Oct 27, the owner: bots "shooting through walls", both through them and
# not caring about cover). A bot that could see a player's head over a wall
# hit them anywhere: 40% chest, 14% legs, through the wall. Its hits now
# land only on what it can see from its eyes (head and neck at 140 cm,
# body and arms at 90 cm, legs at 40 cm above the feet), and a head behind
# cover is a small target (HEAD_ONLY_HIT of the hits that would land).
ALL_PARTS = frozenset(range(7))
BODY_PART_SET = frozenset((2, 3, 4, 6))
EXPOSURE_HEIGHTS = ((140.0, (0, 1)), (90.0, (2, 3, 4, 6)), (40.0, (5,)))
HEAD_ONLY_HIT = 0.35


def exposed_parts(a, b, rise_a: float = EYE_HEIGHT, scale: float = 1.0) -> frozenset:
    """Attack part numbers of someone standing at b that someone at a can
    see (every part without a 3D sight grid); scale: their stance
    (stance_scale)."""
    g = _STATE.get("sight3d")
    if g is None:
        return ALL_PARTS
    src = (float(a[0]), float(a[1]) + rise_a, float(a[2]))
    out: set = set()
    movers = _movers()
    for h, parts in EXPOSURE_HEIGHTS:
        dst = (float(b[0]), float(b[1]) + h * scale, float(b[2]))
        if g.clear(src, dst) and not _behind_mover(src, dst, movers):
            out.update(parts)
    return frozenset(out) or ALL_PARTS      # seen by _sees all the same: no worse than before


def _exposure(bot: dict, ent, pos, now: float) -> frozenset:
    memo = bot.setdefault("expose_memo", {})
    m = memo.get(ent)
    if m is not None and 0 <= now - m[0] < SIGHT_RECHECK:
        return m[1]
    r = exposed_parts(bot["pos"], pos, scale=stance_scale(ent))
    memo[ent] = (now, r)
    return r


def _pitch_to(src, dst) -> float:
    """Degrees up (+) or down from a bot's eyes to dst's chest: the pitch of
    its long state entry. Official: that pitch is the elevation of the
    player's shots (88,052 WeaponFires in 30 recordings, correlation 0.985,
    slope 0.97). Ours was always 0, so a bot below or above its target aimed
    level while its bullets went up or down (Oct 27, the owner: bots shooting at
    the wrong spot)."""
    d = math.hypot(dst[0] - src[0], dst[2] - src[2])
    if d < 1.0:
        return 0.0
    return math.degrees(math.atan2((dst[1] + 120.0) - (src[1] + EYE_HEIGHT), d))


# Answering fire (Nov 12, a player on Broadcast, Secure Point C). The sight lines were fair: around point C, a
# player crouched or prone saw a bot that couldn't see them back in under 1%
# of 30,000 pairs. What wasn't: a bot fought only the nearest enemy it saw
# within its sight (25 m with a rifle), so a hit from further out only
# turned it round, and a hit from someone behind the bot's nearer enemy (their
# teammates on the point) went unanswered while they picked it off. Official
# Broadcast: 14% of bullet hits came from beyond 25 m, 8% beyond 30 m and 2%
# beyond 40 m (12,899 hits in 28 recordings). A bot hit in the last
# THREAT_SECONDS now fights the one who hit it, when it can see them, out to
# RETURN_FIRE_RANGE and before anyone nearer (a new target: the reaction
# time first, as before). match_settings "bot_return_fire": false = nearest
# only.
RETURN_FIRE_RANGE = 4500.0

# Threat memory (Nov 25, Dam: from a high spot
# they picked at bots for ages and was shot back once; one bot climbed up). A bot knew it was under fire only when a
# shot HIT it. With match setting "bot_threat_memory":
#  - a player's shot (WeaponFire F1: muzzle and impact) passing within NEAR_MISS_CM of a bot's body is being shot
#    at: its threat (return fire, _in_view) as a hit's;
#  - a bot under fire from someone it can't answer (not in sight, or far above it) heads where they are when it
#    next picks a route (as when it loses sight of an enemy), up the climbs if that's the way;
#  - a bot that dies remembers its killer: back in, for REVENGE_SECONDS it makes for them while they stay within
#    REVENGE_STAY of where they killed it (fighting whatever it meets on the way).
NEAR_MISS_CM = 150.0
NEAR_MISS_REACH = 6000.0       # cm: bots further from the shooter aren't looked at
REVENGE_SECONDS = 45.0
REVENGE_STAY = 1200.0          # cm


def _seg_dist(p, a, b) -> float:
    """distance (cm) from point p to the segment a-b (3D)"""
    ab = [b[i] - a[i] for i in range(3)]
    ap = [p[i] - a[i] for i in range(3)]
    L2 = sum(v * v for v in ab)
    t = 0.0 if L2 <= 0 else max(0.0, min(1.0, sum(ap[i] * ab[i] for i in range(3)) / L2))
    return math.sqrt(sum((ap[i] - ab[i] * t) ** 2 for i in range(3)))


def near_miss(shooter: int, f1: bytes, now: float | None = None) -> int:
    """A player's WeaponFire F1 (u32 shooter, 3 x i16 muzzle, 3 x i16 impact, cm): the enemy bots it passed close
    to count it as being shot at ("bot_threat_memory"). Returns how many."""
    if not _STATE.get("bot_threat_memory") or len(f1) < 17:
        return 0
    now = time.monotonic() if now is None else now
    mx, my, mz, ix, iy, iz = struct.unpack_from("<3h3h", f1, 5)
    a, b = (mx, my, mz), (ix, iy, iz)
    with _STATE["lock"]:
        me = _PLAYERS.get(shooter)
        if me is None or me.get("dead"):
            return 0
        ffa = _STATE.get("ffa"); n = 0
        for bot in _STATE["bots"].values():
            pos = bot.get("pos")
            if pos is None or bot.get("hp", 0) <= 0 or bot.get("npc"):
                continue
            if not ffa and bot.get("team") == me.get("team"):
                continue
            if abs(pos[0] - a[0]) > NEAR_MISS_REACH or abs(pos[2] - a[2]) > NEAR_MISS_REACH:
                continue
            if _seg_dist((pos[0], pos[1] + 120.0, pos[2]), a, b) > NEAR_MISS_CM:
                continue
            t = bot.get("threat")
            if t is None or t[0] == shooter or now - t[1] > 1.0:
                bot["threat"] = (shooter, now)
            _threat_seek(bot, shooter, now)
            n += 1
        return n


def _threat_seek(bot: dict, ent: int, now: float) -> None:
    """(bot_threat_memory) under fire from ent: if it can't answer them (out of sight, or 2.5 m or more above it),
    it heads where they are when it next picks a route"""
    if not _STATE.get("bot_threat_memory"):
        return
    src = _PLAYERS.get(ent) or _STATE["bots"].get(ent)
    pos = (src or {}).get("pos")
    if pos is None or bot.get("pos") is None:
        return
    try:
        seen = _sees(bot, ent, pos, now)
    except Exception:
        seen = True
    if not seen or pos[1] - bot["pos"][1] >= 250.0:
        bot["last_seen"] = (list(pos), now)


# Shots heard (Dec 23, a player).
# How loud a gun is comes from the game's own table (gun_info.xml soundlevel, 0 to 4: pistols and SMGs 2, assault rifles 3,
# sniper rifles, LMGs and shotguns 4; the two guns with a built-in silencer 0), and the attachments that set it to 0 are its
# silencers (attach_info.xml: Silencer, 45Silencer, Suppressor, Silencer 338). The reach, HEAR_CM a level, is ours. A bot
# that isn't fighting, under fire or on its way with a flag or a bomb looks towards the shot after a moment, and every
# second one goes to see (with an objective only if it is near, as after losing sight of someone). The original had no such
# bots. Match setting "bot_hears_shots" (off).
SOUND_LEVELS = {1: (67, 9113),
                2: (25, *range(60, 63), *range(64, 67), *range(68, 80), 108, 109, *range(180, 193), 195, 202, 206, 207, 209,
                    210, 213, 242, 244, 9112),
                3: (*range(1, 10), *range(11, 24), *range(26, 35), 57, 58, 59, *range(150, 158)),
                4: (*range(110, 123), 124, 125, 126, 193, 198, 200, 205, 249, 9106, 9108, 9111, 9115, 9116, 9119)}
SOUND_LEVEL = {_g: _lv for _lv, _gs in SOUND_LEVELS.items() for _g in _gs}
SILENCER_PARTS = frozenset({15, 16, 35, 67})
HEAR_CM = 1000.0               # cm a level: a rifle 30 m, a pistol 20 m
HEAR_UP_CM = 800.0             # not from more than two floors away
HEAR_AGAIN_S = 4.0             # a bot takes note of a shot this often at most
HEAR_LOOK_S = 1.5              # it looks that way this long
HEAR_GO_SHARE = 0.5
_HEARD_AT: dict = {}           # shooter -> when a shot of theirs was last passed to the bots


def hear_shot(shooter: int, gun: int, now: float | None = None) -> int:
    """A shot by a player or a bot: the enemy bots that hear it and have nothing better to do. Returns how many."""
    import random
    if not _STATE.get("bot_hears_shots"):
        return 0
    now = time.monotonic() if now is None else now
    if 0 <= now - _HEARD_AT.get(shooter, -1e9) < 1.0:
        return 0
    _HEARD_AT[shooter] = now
    if len(_HEARD_AT) > 256:
        _HEARD_AT.clear()
    reach = SOUND_LEVEL.get(int(gun), 0) * HEAR_CM
    hook = _STATE.get("silenced_hook")
    if reach <= 0 or (hook is not None and hook(shooter, int(gun))):
        return 0
    with _STATE["lock"]:
        src = _PLAYERS.get(shooter) or _STATE["bots"].get(shooter)
        at = (src or {}).get("pos")
        if at is None:
            return 0
        n = 0
        for ent, bot in _STATE["bots"].items():
            pos = bot.get("pos")
            if (ent == shooter or pos is None or bot.get("hp", 0) <= 0 or bot.get("npc") or bot.get("knocked")
                    or (not _STATE.get("ffa") and bot.get("team") == src.get("team"))):
                continue
            if abs(pos[1] - at[1]) > HEAR_UP_CM or math.hypot(pos[0] - at[0], pos[2] - at[2]) > reach:
                continue
            t, h = bot.get("threat"), bot.get("heard")
            if (bot.get("target") is not None or bot.get("held") or bot.get("climb") or bot.get("focus") is not None
                    or bot.get("flag_run") or (t is not None and now - t[1] < THREAT_SECONDS)
                    or (h is not None and now - h[1] < HEAR_AGAIN_S)):
                continue
            bot["heard"] = (list(at), now + random.uniform(0.3, 0.8))
            if random.random() < HEAR_GO_SHARE:
                bot["last_seen"] = (list(at), now)          # _advance: where an enemy was, as after losing sight
                bot["path"] = []
            n += 1
        return n


def _revenge_goal(bot: dict, now: float):
    """(bot_threat_memory) where its killer is, while they stay near where they killed it, else None"""
    r = bot.get("revenge")
    if not _STATE.get("bot_threat_memory") or r is None:
        return None
    ent, at, t = r
    if now - t > REVENGE_SECONDS:
        bot.pop("revenge", None)
        return None
    src = _PLAYERS.get(ent) or _STATE["bots"].get(ent)
    if (not src or src.get("pos") is None or src.get("dead") or (src.get("hp", 1) <= 0)
            or math.hypot(src["pos"][0] - at[0], src["pos"][2] - at[2]) > REVENGE_STAY):
        bot.pop("revenge", None)
        return None
    return src["pos"]


def _return_fire_target(bot: dict, now: float, sight: float):
    """The enemy who just hit this bot, if it can see them (as _targets)."""
    if not _STATE.get("return_fire", True):
        return None
    t = bot.get("threat")
    if t is None or not 0 <= now - t[1] < THREAT_SECONDS:
        return None
    ent = t[0]
    p = _PLAYERS.get(ent)
    if p is not None:
        if (p.get("dead") or p.get("pos") is None or _protected(p) or now - p.get("t", 0) > 3
                or (p.get("team") == bot.get("team") and not _STATE.get("ffa"))):
            return None
        kind, pos = "player", p["pos"]
    else:
        other = _STATE["bots"].get(ent)
        if (other is None or other is bot or other["hp"] <= 0 or other.get("pos") is None or _protected(other)
                or (other.get("team") == bot.get("team") and not _STATE.get("ffa"))):
            return None
        kind, pos = "bot", other["pos"]
    d = math.hypot(pos[0] - bot["pos"][0], pos[2] - bot["pos"][2])
    if d > max(sight, RETURN_FIRE_RANGE) or not _sees(bot, ent, pos, now):
        return None
    return (kind, ent, pos)


# (Dec 23, a tester) With "bots_shoot_escorts" a bot shot at one only while it saw nobody,
# or when the drone was nearer than the enemy it saw; it flies at its owner's shoulder, so that was hardly ever. Match setting
# "bots_escort_first" (off): an enemy's Escort in sight comes before any player for up to ESCORT_SHOOTERS of a team's bots (it
# has 135 or 300 HP); the others fight its owner. A knife bot leaves it alone.
ESCORT_SHOOTERS = 2


def _escort_first(bot: dict, now: float, sight: float):
    from . import drones
    if (not _STATE.get("escort_first") or bot.get("melee_only") or _melee_only() or room_melee_only(bot)
            or bot.get("npc")):
        return None
    best, found = sight, None
    try:
        up = drones.placed_targets(_enemy_side(bot), walkers=False, escorts=True)
    except Exception:
        return None
    for obj, kind, pos in up:
        if kind not in drones.ESCORT_TARGET_KINDS:
            continue
        d = math.hypot(pos[0] - bot["pos"][0], pos[2] - bot["pos"][2])
        if (d < best and _in_view(bot, pos, d, None, obj, now) and line_of_sight(bot["pos"], pos, rise_b=AIR_TARGET_HEIGHTS)
                and sum(1 for b in _STATE["bots"].values() if b is not bot and b.get("hp", 0) > 0
                        and b.get("team") == bot.get("team") and b.get("target") == obj) < ESCORT_SHOOTERS):
            best, found = d, ("drone", obj, list(pos))
    return found


def _targets(bot: dict, now: float, sight: float):
    """Nearest visible enemy: ("player", entity, pos) or ("bot", entity, pos);
    the one who just hit the bot first (_return_fire_target)."""
    drones = _STATE.get("shoot_drones", True) and _STATE.get("drone_shot_hook") is not None
    if drones:
        shooting_me = _placed_attacker(bot, now)
        if shooting_me is not None:
            return shooting_me
        escort = _escort_first(bot, now, sight)
        if escort is not None:
            return escort
    if bot.get("seek_gun") is not None:
        # on its way to a gun (Battle Royale, login_flow._brm_bots_seek):
        # only an enemy right by it is worth the knife
        sight = min(sight, SEEK_GUN_FIGHT_CM)
    hit_back = _return_fire_target(bot, now, sight)
    if hit_back is not None and not (bot.get("melee_skip") and _melee_skipped(
            bot, hit_back[1], math.hypot(hit_back[2][0] - bot["pos"][0], hit_back[2][2] - bot["pos"][2]), now)):
        return hit_back
    best, found = sight, None
    team, ffa = bot.get("team"), _STATE.get("ffa")
    bx, bz, clock = bot["pos"][0], bot["pos"][2], time.monotonic()
    for pent, p in _PLAYERS.items():
        if (p.get("team") == team and not ffa) or p.get("dead") or p.get("pos") is None or clock < p.get("protected_until", 0.0):
            continue
        if p.get("team") == SPECTATOR_TEAM:
            continue                     # a custom room's spectator (login_flow.spectators_on)
        if now - p.get("t", 0) > 3:
            continue
        d = math.hypot(p["pos"][0] - bx, p["pos"][2] - bz)
        if (d < best and not _melee_skipped(bot, pent, d, now) and _in_view(bot, p["pos"], d, None, pent, now)
                and _sees(bot, pent, p["pos"], now)):
            best, found = d, ("player", pent, p["pos"])
    for bent, other in _STATE["bots"].items():
        if (other.get("team") == team and not ffa) or other is bot or other["hp"] <= 0:
            continue
        pos = other.get("pos")
        if pos is None or clock < other.get("protected_until", 0.0):
            continue
        if other.get("drop_box"):
            continue                      # Battle Royale's Drop Bot: the players' to break (login_flow._dropbots_in)
        d = math.hypot(pos[0] - bx, pos[2] - bz)
        if (d < best and not _melee_skipped(bot, bent, d, now) and _in_view(bot, other["pos"], d, None, bent, now)
                and _sees(bot, bent, other["pos"], now)):
            best, found = d, ("bot", bent, other["pos"])
    if drones:
        if found is None:
            # (a player) nobody else in sight: the Gorgon
            # whose light blinded it lately first
            found = _glare_target(bot, now) or _drone_target(bot, now, sight)
        elif _STATE.get("drone_first", True):
            # Nov 9, a player's report
            closer = _drone_target(bot, now, best)
            if closer is not None:
                found = closer
    if (found is not None and found[0] not in ("player", "bot") and bot.get("melee_skip")
            and _melee_skipped(bot, found[1], math.hypot(found[2][0] - bot["pos"][0], found[2][2] - bot["pos"][2]), now)):
        found = None                  # a placed drone a knife-only bot has no way to (_knife_no_way)
    return found


# Placed enemy drones (Nov 8): with no enemy in sight, a bot shoots at the nearest enemy drone
# put down (drones.PLACED_KINDS) that it can see; the hit goes through
# _STATE["drone_shot_hook"] (login_flow: the same damage as a player's C 97).
# "bots_shoot_drones": false turns it off.
DRONE_TARGET_HEIGHTS = (60.0, 30.0)    # cm above the ground: a placed drone's body
DRONE_AIM_HEIGHT = 50.0
# A walker (drones.WALKER_KINDS: the Metal Reaper...) stands far taller than
# a placed drone: seen and shot at its body, not its feet.
WALKER_TARGET_HEIGHTS = (250.0, 150.0)
WALKER_AIM_HEIGHT = 200.0
# The Observer's place is the drone itself, in the air.
AIR_TARGET_HEIGHTS = (0.0,)
AIR_AIM_HEIGHT = 0.0


def _ground_targets(bot: dict):
    """The placed enemy drones and (bots_fight_walkers) enemy walkers, with
    the heights to see each by: [(object, pos, sight heights)]."""
    from . import drones
    walkers = bool(_STATE.get("fight_walkers", True))
    air = bool(_STATE.get("shoot_observers", True))

    def heights(kind):
        if kind in drones.WALKER_KINDS:
            return WALKER_TARGET_HEIGHTS
        in_air = kind in drones.AIR_TARGET_KINDS or kind in drones.ESCORT_TARGET_KINDS
        return AIR_TARGET_HEIGHTS if in_air else DRONE_TARGET_HEIGHTS
    return [(obj, pos, heights(kind))
            for obj, kind, pos in drones.placed_targets(_enemy_side(bot), walkers=walkers, air=air,
                                                        escorts=bool(_STATE.get("shoot_escorts", False)))]


def _drone_aim_height(obj) -> float:
    from . import drones
    try:
        kind = drones.drone_of(obj)
        if kind in drones.WALKER_KINDS:
            return WALKER_AIM_HEIGHT
        in_air = kind in drones.AIR_TARGET_KINDS or kind in drones.ESCORT_TARGET_KINDS
        return AIR_AIM_HEIGHT if in_air else DRONE_AIM_HEIGHT
    except Exception:
        return DRONE_AIM_HEIGHT


def _walker_kind(drone) -> bool:
    """A walker the bots fight (bots_fight_walkers) rather than hide from."""
    from . import drones
    return bool(_STATE.get("fight_walkers", True)) and int(drone or 0) in drones.WALKER_KINDS
# Seen without facing it (Nov 10): a placed drone counted only inside a bot's view cone,
# and a bot walks facing its way, so it passed them by. Within DRONE_AWARE
# one in the line of sight is noticed whichever way the bot faces (a LaWS or
# a Hydra is loud), and a bot with nobody to hunt heads for them
# (_enemy_position). "hunt_drones": false goes back.
DRONE_AWARE = 3000.0


def _enemy_side(bot: dict):
    team, ffa = bot.get("team"), bool(_STATE.get("ffa"))

    def enemy(side):
        if side in _STATE["bots"]:
            other = _STATE["bots"][side]
            return other is not bot and (ffa or other.get("team") != team)
        p = _PLAYERS.get(side)
        return p is not None and (ffa or p.get("team") != team)
    return enemy


def _drone_target(bot: dict, now: float, sight: float):
    """The nearest placed enemy drone (or walker) in view: ("drone", object,
    pos), or None."""
    try:
        cands = _ground_targets(bot)
    except Exception:
        return None
    best, found = sight, None
    for obj, pos, heights in cands:
        d = math.hypot(pos[0] - bot["pos"][0], pos[2] - bot["pos"][2])
        aware = _STATE.get("hunt_drones", True) and d <= DRONE_AWARE
        if (d < best and (aware or _in_view(bot, pos, d, None, obj, now))
                and line_of_sight(bot["pos"], pos, rise_b=heights)):
            best, found = d, ("drone", obj, list(pos))
    return found


# Shot by a placed drone (Nov 10, Rust).
# The Hydra, LaWS and the other drones put down stand still and keep firing
# at whoever they see; a bot hit by one ran to cover (the hit sends it there
# whatever the range: _drone_threat), came out a few seconds later, was hit
# again and hid again, and never fired back (no shooting while in cover, and
# a placed drone counted as a target only with no enemy in sight). Now a bot
# that one has hit in the last DRONE_FIGHT_SECONDS and that can see it fights
# it: it is the bot's target before any player, and the bot doesn't hide
# from it while it has DRONE_FIGHT_HP or more. Out of sight, or hurt, it
# still takes cover. "bots_fight_placed_drones": false goes back.
DRONE_FIGHT_SECONDS = 4.0
DRONE_FIGHT_HP = 40.0


def _placed_attacker(bot: dict, now: float):
    """The placed enemy drone that shot this bot lately and that it can see:
    ("drone", object, pos), or None."""
    if not (_STATE.get("fight_placed_drones", True) and _STATE.get("shoot_drones", True)
            and _STATE.get("drone_shot_hook") is not None):
        return None
    hit = bot.get("drone_hit")
    if hit is None or now - hit[1] > DRONE_FIGHT_SECONDS or bot.get("hp", 0) < DRONE_FIGHT_HP:
        return None
    try:
        cands = _ground_targets(bot)
    except Exception:
        return None
    for obj, pos, heights in cands:
        if obj != hit[0]:
            continue
        d = math.hypot(pos[0] - bot["pos"][0], pos[2] - bot["pos"][2])
        if d <= DRONE_AWARE and line_of_sight(bot["pos"], pos, rise_b=heights):
            return ("drone", obj, list(pos))
    return None


SPAWN_SAFE_DISTANCE = 1500.0   # cm: no respawn this close to a living enemy when avoidable
# A spawn point handed out is "taken" for a while: a player who has just
# joined or respawned has no position of their own yet (it comes with their
# first movement update), and two players picked in that gap got the same
# point (Oct 25: Free For All started with everyone on one spot).
RESERVE_SECONDS = 15.0
_RESERVED = _STATE.setdefault("reserved_spawns", {})   # entity -> (pos, team, monotonic time)


def reserve_spawn(entity, pos, team: int, now: float | None = None) -> None:
    if entity is None or pos is None:
        return
    _RESERVED[entity] = (list(pos), team, time.monotonic() if now is None else now)


def reserved_spawn(entity, now: float | None = None):
    """The point handed to this entity in the last RESERVE_SECONDS, or None."""
    hit = _RESERVED.get(entity)
    now = time.monotonic() if now is None else now
    if hit is None or now - hit[2] > RESERVE_SECONDS:
        return None
    return list(hit[0])


def _spawn_enemies(team: int, me=None, now: float | None = None) -> list:
    """Where the enemies of a player or bot on this team are (in FFA
    everyone else is an enemy), including points just handed to players
    who haven't moved yet."""
    now = time.monotonic() if now is None else now
    ffa = _STATE.get("ffa")
    out = []
    for ent, p in list(_PLAYERS.items()):
        if (ent != me and not p.get("dead") and p.get("pos") is not None and (ffa or p.get("team", 1) != team)
                and p.get("team") != SPECTATOR_TEAM):
            out.append(p["pos"])
    for ent, b in list(_STATE.get("bots", {}).items()):
        if ent != me and b.get("hp", 0) > 0 and b.get("pos") is not None and (ffa or b.get("team", 0) != team):
            out.append(b["pos"])
    for ent, (pos, t, at) in list(_RESERVED.items()):
        if now - at > RESERVE_SECONDS:
            _RESERVED.pop(ent, None)
            continue
        if ent == me or not (ffa or t != team):
            continue
        p = _PLAYERS.get(ent)
        if p is not None:
            if p.get("dead") and p.get("spawned_at", 0.0) >= at:
                continue    # spawned there and died since
            if not p.get("dead") and p.get("pos") is not None and p.get("t", 0.0) >= at:
                continue    # moving: their own position counts
        if ent in _STATE.get("bots", {}):
            continue        # a bot's position is in its state
        out.append(pos)
    # and the enemies' drones up (Nov 11): a Reaper's
    # pilot stands where they called it, so only the drone is at the spawn.
    # "spawn_avoid_drones": false = characters only.
    if _STATE.get("spawn_avoid_drones", True):
        try:
            from . import drones as _drones
            for _obj, side, _d, dpos in _drones.blast_candidates():
                if side is None or side == me:
                    continue
                st = (_PLAYERS.get(side) or {}).get("team")
                if st is None:
                    st = (_STATE.get("bots", {}).get(side) or {}).get("team")
                if ffa or (st is not None and st != team):
                    out.append(list(dpos))
        except Exception:
            pass
    return out


SPAWN_SIGHT_CANDIDATES = 8     # the furthest points checked for an enemy's line of sight
SPAWN_SIGHT_RANGE = 5000.0     # cm: enemies further than this don't count as watching


def _spawn_seen(p, enemies) -> bool:
    """Does a living enemy within SPAWN_SIGHT_RANGE have a line of sight
    to point p?"""
    for e in enemies:
        if math.hypot(p[0] - e[0], p[2] - e[2]) <= SPAWN_SIGHT_RANGE:
            try:
                if line_of_sight(e, p):
                    return True
            except Exception:
                return False
    return False


def _clearance(p, enemies) -> float:
    return min(math.hypot(p[0] - e[0], p[2] - e[2]) + 2 * abs(p[1] - e[1]) for e in enemies)


# Next to an enemy half a floor up (Dec 22; a player on Mart, Dec 16). _clearance counts
# height twice, so an enemy 9.5 m away and 2.8 m higher counted as 15 m and the point as safe: Europe's log of Dec 21 has
# players put down 8.5, 9.5 and 14 m from the nearest enemy (3 of 42). A safe point is now also SPAWN_SAFE_DISTANCE away
# as you see it on the map, unless that leaves none. Match setting "spawn_flat_distance" (on): false = as before.
DUEL_MAPS = ("duel", "airport_duel")


def _best_when_close() -> bool:
    """Match setting "spawn_best_when_close" (on), but not on the two Duel maps (Dec 22): they share 6 and 4 points, so
    with a full match there "the furthest one" was nearly always the same: simulated on Airport Duel, six a side, 80
    respawns of 100 at one spot (55 without the rule), and the best place to wait saw every one (82 of 100)."""
    return bool(_STATE.get("spawn_best_when_close", True)) and _STATE.get("map_name") not in DUEL_MAPS


def _flat_safe(pts: list, enemies) -> list:
    if not _STATE.get("spawn_flat_distance", True):
        return pts
    far = [p for p in pts if all(math.hypot(p[0] - e[0], p[2] - e[2]) >= SPAWN_SAFE_DISTANCE for e in enemies)]
    return far or pts


# No one spawns on top of someone else (Nov 15): a point within
# SPAWN_OCCUPIED_CM of anyone alive (teammates too: the enemies were already
# avoided) or of a point just handed to someone who hasn't moved yet is left
# out, unless that leaves none. _STATE "spawn_not_on_others" (on).
SPAWN_OCCUPIED_CM = 200.0


def _occupied_spots(me=None, now: float | None = None) -> list:
    now = time.monotonic() if now is None else now
    out = []
    for ent, p in list(_PLAYERS.items()):
        if ent != me and not p.get("dead") and p.get("pos") is not None and p.get("team") != SPECTATOR_TEAM:
            out.append(p["pos"])
    for ent, b in list(_STATE.get("bots", {}).items()):
        if ent != me and b.get("hp", 0) > 0 and b.get("pos") is not None:
            out.append(b["pos"])
    for ent, (pos, _t, at) in list(_RESERVED.items()):
        if ent != me and now - at <= RESERVE_SECONDS:
            p = _PLAYERS.get(ent)
            if p is not None and (p.get("dead") and p.get("spawned_at", 0.0) >= at
                                  or not p.get("dead") and p.get("pos") is not None and p.get("t", 0.0) >= at):
                continue    # died since, or moving: their own position counts
            out.append(pos)
    return out


def _free_spots(pts, me=None):
    if not _STATE.get("spawn_not_on_others", True):
        return pts
    taken = _occupied_spots(me)
    free = [p for p in pts if all(math.hypot(p[0] - o[0], p[2] - o[2]) >= SPAWN_OCCUPIED_CM
                                  or abs(p[1] - o[1]) >= 150.0 for o in taken)]
    return free or pts


START_APART_CM = 120.0        # (starts_apart) nobody starts closer to somebody else than this
START_SAME_CM = 60.0          # closer than this is on the same spot (a side's start points can be a metre apart)
START_BESIDE_CM = 900.0       # ... and one without a start point of their own at most this far from it


def beside_point(point, taken):
    """The path node nearest to `point`, at its height, that is clear of every spot in `taken`; None: there is none."""
    best = None
    for n in _NAV.get("nodes") or []:
        d = math.hypot(n[0] - point[0], n[2] - point[2])
        if (d <= START_BESIDE_CM and abs(n[1] - point[1]) <= 60.0 and (best is None or d < best[0])
                and all(math.hypot(n[0] - t[0], n[2] - t[2]) >= START_APART_CM or abs(n[1] - t[1]) >= 150.0 for t in taken)):
            best = (d, [float(v) for v in n[:3]])
    return best and best[1]


def _on_spot(point, taken) -> bool:
    return any(math.hypot(point[0] - o[0], point[2] - o[2]) < START_SAME_CM and abs(point[1] - o[1]) < 150.0 for o in taken)


def start_apart(point, side, me=None, more=()):
    """(starts_apart) Where a player of a team starts whose own start point is `point`: that point; when a bot or another
    player stands on it, the team's first free one; when all are taken, right beside it."""
    if not _STATE.get("starts_apart"):
        return point
    taken = _occupied_spots(me) + list(more)        # more: the start points of players still loading

    if not _on_spot(point, taken):
        return point
    return next((p for p in side if not _on_spot(p, taken)), None) or beside_point(point, list(side) + list(taken)) or point


def pick_spawn(team: int, points, me=None):
    """A respawn point away from the enemy, the way the official TDM server
    chose them: the points furthest from the nearest living enemy, one of the
    best three at random (in FFA everyone else is an enemy). The point is
    reserved for me (see RESERVE_SECONDS). Never one someone stands on
    (_free_spots)."""
    import random
    pts = [list(p) for p in points or []]
    if not pts:
        return None
    pts = _free_spots(pts, me)
    enemies = _spawn_enemies(team, me)
    if not enemies:
        pos = random.choice(pts)
    else:
        ranked = sorted(pts, key=lambda p: _clearance(p, enemies), reverse=True)
        safe = _flat_safe([p for p in ranked if _clearance(p, enemies) >= SPAWN_SAFE_DISTANCE], enemies)
        # and out of an enemy's sight where the map allows (Oct 28)
        if not safe and _best_when_close():
            # (Dec 22) no point is far enough: the furthest of them, not one of the best three at random. The third best
            # could be anywhere: a respawn 3.4 m from an enemy with the best one left at 14 m
            ranked = [p for p in ranked if _clearance(p, enemies) >= 0.8 * _clearance(ranked[0], enemies)]
        cands = (safe or ranked)[:SPAWN_SIGHT_CANDIDATES]
        unseen = [p for p in cands if not _spawn_seen(p, enemies)]
        pos = random.choice((unseen or cands)[:3])
    reserve_spawn(me, pos, team)
    return pos


def respawn_points(pool, team: int):
    """Where a team respawns: everyone's shared points ("all"), else the
    team's own respawn points where they differ from its start points
    ("re_a" / "re_b": Capture the Flag on Gas Station, see ctf.team_respawns),
    else its start points."""
    pool = pool or {}
    if pool.get("all") and not _STATE.get("fixed_respawn"):
        return pool["all"]
    # a custom room's "!respawn fixed" (Nov 13: the Options' Fixed
    # Respawn): each side back at its own base
    own = pool.get("re_a") if team == 1 else pool.get("re_b")
    return own or (pool.get("team_a") if team == 1 else pool.get("team_b"))


SPAWN_CAMP_DISTANCE = 3000.0   # cm: an enemy this close to every point of a team's set is camping it


def _camped(team: int, pts, me=None) -> bool:
    """A living enemy within SPAWN_CAMP_DISTANCE of every one of these points."""
    enemies = _spawn_enemies(team, me)
    if not enemies or not pts:
        return False
    return max(_clearance(p, enemies) for p in pts) < SPAWN_CAMP_DISTANCE


# Team Deathmatch's spawns flip (Nov 20). With each team on its own
# half (tdm_side_respawns: re_a / re_b), a team with two thirds of its living enemies on its half (at least
# SPAWN_FLIP_MIN of them) respawns on the enemies' half instead, the one they pushed out of. login_flow sets
# _STATE["spawn_flip"] for the side modes (match_settings "tdm_spawn_flip").
SPAWN_FLIP_MIN = 2
# (a player, on the first rule, every enemy on this half: with bots on
# the pushing side, some of them always wander at home -> two thirds of the living enemies, at least 2. On Tower: a report. Now a team's spawns flip once
# half of its living enemies stand on its half (SPAWN_FLIP_ENTER, at least SPAWN_FLIP_MIN) and flip back only when
# fewer than a third do (SPAWN_FLIP_LEAVE): a couple of them coming home doesn't flip it straight back.
# match_settings "tdm_spawn_flip_enter" / "tdm_spawn_flip_leave" (login_flow).)
SPAWN_FLIP_ENTER = 0.5
SPAWN_FLIP_LEAVE = 1.0 / 3.0
SPAWN_FLIP_CHECKS_LOGGED = 30


def _flipped(team: int, pool, pts, me=None):
    """The other half's respawn points when the spawns flip for this team, else None."""
    if not _STATE.get("spawn_flip") or _STATE.get("fixed_respawn"):
        return None
    own = pool.get("re_a") if team == 1 else pool.get("re_b")
    other = pool.get("re_b") if team == 1 else pool.get("re_a")
    if not own or not other or pts is not own:
        return None
    if _STATE.get("spawn_swap"):
        return _swapped(team, own, other, me)

    def centre(ps):
        return (sum(p[0] for p in ps) / len(ps), sum(p[2] for p in ps) / len(ps))
    co, cx = centre(own), centre(other)
    enemies = _spawn_enemies(team, me)
    here = sum(1 for e in enemies if math.hypot(e[0] - co[0], e[2] - co[1]) < math.hypot(e[0] - cx[0], e[2] - cx[1]))
    state = _STATE.setdefault("flip_on", {})
    was = bool(state.get(team))
    share = here / len(enemies) if enemies else 0.0
    if was:
        on = here >= SPAWN_FLIP_MIN and share >= float(_STATE.get("flip_leave", SPAWN_FLIP_LEAVE))
    else:
        on = here >= SPAWN_FLIP_MIN and share >= float(_STATE.get("flip_enter", SPAWN_FLIP_ENTER))
    state[team] = on
    if here >= SPAWN_FLIP_MIN and _STATE.get("flip_checks", 0) < SPAWN_FLIP_CHECKS_LOGGED:
        # (a player, Discovery): each respawn with enemies on this half, its numbers and the answer
        _STATE["flip_checks"] = _STATE.get("flip_checks", 0) + 1
        hook = _STATE.get("flip_log_hook")
        if hook is not None:
            try:
                hook(team=team, here=here, enemies=len(enemies), was=was, flipped=on)
            except Exception:
                pass
    if not on:
        return None
    _STATE["spawn_flips"] = _STATE.get("spawn_flips", 0) + 1
    return other


# (Nov 25) With "spawn_swap" (match_settings
# tdm_spawn_swap) the two halves swap for both teams at once, one state for the match: a team's current half is taken
# when at least SPAWN_FLIP_MIN enemies stand on it and either half of the living enemies do (flip_enter) or none of
# the team's own living players does (cleared). Then both teams respawn on the other half; it swaps back the same way.
# A swap holds at least SPAWN_SWAP_HOLD_S. The two teams' flips (each on its own) could leave both on one half.
SPAWN_SWAP_HOLD_S = 15.0
SPAWN_SWAP_CLAIM_S = 3.0       # one enemy alone on a cleared half this long takes it (a player)


def _members(team: int, me=None) -> list:
    """Where this team's own living players and bots are."""
    out = []
    for ent, p in list(_PLAYERS.items()):
        if ent != me and not p.get("dead") and p.get("pos") is not None and p.get("team", 1) == team:
            out.append(p["pos"])
    for ent, b in list(_STATE.get("bots", {}).items()):
        if ent != me and b.get("hp", 0) > 0 and b.get("pos") is not None and b.get("team", 0) == team:
            out.append(b["pos"])
    return out


def _swapped(team: int, own, other, me=None, now: float | None = None):
    """The other half's points while the halves are swapped for the match (spawn_swap), else None."""
    now = time.monotonic() if now is None else now

    def centre(ps):
        return (sum(p[0] for p in ps) / len(ps), sum(p[2] for p in ps) / len(ps))
    ca, cb = centre(own), centre(other)          # this team's starting half, the other team's

    def on(pos, c, d):
        return math.hypot(pos[0] - c[0], pos[2] - c[1]) < math.hypot(pos[0] - d[0], pos[2] - d[1])
    swapped = bool(_STATE.get("swap_on"))
    mine, theirs = _members(team, me), _spawn_enemies(team, me)
    # each team's current half: (its centre, the other centre, its enemies, its own)
    halves = ((team, (cb, ca) if swapped else (ca, cb), theirs, mine),
              (-1, (ca, cb) if swapped else (cb, ca), mine, theirs))
    enter = float(_STATE.get("flip_enter", SPAWN_FLIP_ENTER))
    claims = _STATE.setdefault("swap_claim", {})
    for who, (c, d), attackers, defenders in halves:
        here = sum(1 for e in attackers if on(e, c, d))
        home = sum(1 for e in defenders if on(e, c, d)) if here else 0
        key = (who == team, swapped)
        # (Nov 25) one enemy alone on a half with none of its own team there,
        # for SPAWN_SWAP_CLAIM_S, takes it too
        if here >= 1 and home == 0:
            first = claims.setdefault(key, now)
        else:
            claims.pop(key, None)
            first = None
        if here < SPAWN_FLIP_MIN and not (first is not None and now - first >= SPAWN_SWAP_CLAIM_S):
            continue
        if here >= SPAWN_FLIP_MIN and here / len(attackers) < enter and home > 0:
            continue
        if now - float(_STATE.get("swap_at", -1e9)) < SPAWN_SWAP_HOLD_S:
            break
        swapped = not swapped
        _STATE["swap_on"], _STATE["swap_at"] = swapped, now
        claims.clear()
        _STATE["spawn_flips"] = _STATE.get("spawn_flips", 0) + 1
        hook = _STATE.get("flip_log_hook")
        if hook is not None:
            try:
                hook(team=team, here=here, enemies=len(attackers), was=not swapped, flipped=swapped, swap=True,
                     half="own" if who == team else "theirs", home=home)
            except Exception:
                pass
        break
    return other if swapped else None


def pick_respawn(team: int, pool, me=None):
    """A respawn point for a team (pick_spawn over respawn_points). A mode
    whose spawns are one fixed set (Front Line: 16 points 10 m across) has
    its team's other points on its own side as a fallback ("fb_a" / "fb_b"),
    used only while an enemy is camping the whole set (Nov 7)."""
    pool = pool or {}
    pts = respawn_points(pool, team)
    pts = _flipped(team, pool, pts, me) or pts
    fb = pool.get("fb_a") if team == 1 else pool.get("fb_b")
    # (Dec 22) a far point someone else stands on is no way out (_free_spots leaves it out below)
    if pts and _camped(team, _free_spots([list(p) for p in pts], me) if _best_when_close()
                       else pts, me):
        if fb:
            pts = fb
        elif _STATE.get("spawn_camp_fallback", True):
            # a team set with an enemy (or an enemy's Metal Reaper / Hydra)
            # on every point: every point the map has for the mode, the
            # safest of them (Nov 11). "spawn_camp_fallback": false = stay in the set.
            # Never the other side's own base, though (Nov 13, Mart
            # CTF: four respawns next to the enemy's flag, on the
            # INDRIA building's upper floor and behind their van, while their
            # own base was under attack: the safest point of all was the
            # base the enemy had left)
            theirs = ("team_b", "re_b", "fb_b") if team == 1 else ("team_a", "re_a", "fb_a")
            if _STATE.get("spawn_swap") and _STATE.get("swap_on"):
                # (Nov 25) halves swapped for the match: the other side's base is now the one we started on
                theirs = ("team_a", "re_a", "fb_a") if team == 1 else ("team_b", "re_b", "fb_b")
            every, seen = [], set()
            for key, val in pool.items():
                if not isinstance(val, (list, tuple)) or key in theirs:
                    continue
                for p in val:
                    if isinstance(p, (list, tuple)) and len(p) >= 3 and tuple(p[:3]) not in seen:
                        seen.add(tuple(p[:3]))
                        every.append(list(p))
            if len(every) > len(pts):
                pts = every
            if _STATE.get("spawn_flip") and _best_when_close():
                # each team on its own half (Team Deathmatch, Secure Point) and still nothing 15 m clear: the other
                # half's shared points as well, as the official servers used them all along; never the enemy's base
                foes = _spawn_enemies(team, me)
                if foes and max(_clearance(p, foes) for p in _free_spots([list(p) for p in pts], me)) < SPAWN_SAFE_DISTANCE:
                    pts = list(pts) + [list(p) for p in pool.get(theirs[1]) or []]
    return pick_spawn(team, pts, me) if pts else None


def spread_spawns(points, n: int, avoid=(), rng=None) -> list:
    """n start points as far apart as the map allows (Free For All: every
    bot on its own spot, away from the others and from avoid): each next
    point is one of the three furthest from those already picked."""
    import random
    rng = rng or random
    pts = [list(p) for p in points or []]
    if not pts or n <= 0:
        return []
    picked, taken = [], [list(a) for a in avoid]
    for _ in range(n):
        free = [p for p in pts if p not in picked] or pts
        if not taken:
            choice = rng.choice(free)
        else:
            ranked = sorted(free, key=lambda p: _clearance(p, taken), reverse=True)
            choice = rng.choice(ranked[:3])
        picked.append(choice)
        taken.append(choice)
    return picked


def set_spawn(entity: int, pos) -> None:
    """Move a bot's spawn: its state position and the position in the
    character block that ResurrectionOtherCharacter sends (tail: f32 hp,
    f32, vec3 position, ...)."""
    with _STATE["lock"]:
        b = _STATE["bots"].get(entity)
        if b is None or pos is None:
            return
        b["spawn"] = [int(v) for v in pos]
        face = spawn_facing(pos)
        b["spawn_yaw"] = _face_u16(face) if face is not None else None
        if b.get("block"):
            blk = bytearray(b["block"])
            struct.pack_into("<3f", blk, len(blk) - tail_len(blk, len(blk)) + 8, *(float(v) for v in pos))
            if face is not None:
                struct.pack_into("<3f", blk, len(blk) - tail_len(blk, len(blk)) + 20, 0.0, face, 0.0)
            b["block"] = bytes(blk)


def revive_bot(victim: int, broadcast, later=None) -> None:
    """Bring a bot back at its spawn (after BOT_RESPAWN_SECONDS, or at the
    start of a Search and Destroy round for every bot). later(msgs) sends the
    follow-up a second later (defaults to broadcast)."""
    later = broadcast if later is None else later
    with _STATE["lock"]:
        b = _STATE["bots"].get(victim)
        if b is None:
            return
        b["hp"] = bot_full_hp(b)
        b["knocked"] = None                 # (a new round brings a knocked bot back too)
        b.pop("cover_until", None)          # a fresh life starts out of cover
        for key in ("climb", "climb_to", "climb_col"):
            b.pop(key, None)                # and off any ladder it died on (ladder_finish)
        b.pop("evading", None)
        b.pop("grenades_thrown", None)      # a new life has its frags again (bot_grenades)
        if b.get("spawn") is not None:
            b["pos"] = list(b["spawn"])
            b["path"] = []
            b["revived"] = (time.monotonic(), list(b["spawn"]))     # _jump_check: its first state
            if _STATE.get("revive_fresh_leg", True):
                # (Nov 28, bot check: 352 respawn jumps in 2 days, two servers) the new life kept the last
                # one's leg height (seg_y) and ride: on Skypark, Island, Dam and Broadcast a bot that
                # died up high came back at a spawn under a roof, and its first step's _grounded looked
                # for the floor from that old height down and found the roof (Skypark 12 -> 350 cm,
                # Island 162 -> 487, Dam 112 -> 600) within 0.03 s; it often died up there and the loop
                # went on. A new life starts its leg at its spawn, on no ride, not falling
                b["seg_y"] = float(b["spawn"][1])
                for key in ("elev", "fall_t", "falling", "step_t", "step_up", "held_at"):
                    b.pop(key, None)
            if b.get("spawn_yaw") is not None:
                b["yaw"] = b["spawn_yaw"]          # its first states face where it spawned
        msgs = resurrect(victim)
    broadcast(msgs)
    if msgs:
        new = struct.unpack_from("<I", msgs[0], 6)[0]
        # 14.rep: about a second after the draw (f3 .. 14 00) the body is
        # set back to idle (f3 .. 48 00); without it the draw animation
        # never ends.
        _STATE["timers"].append((time.monotonic() + 1.0,
                                 lambda new=new: later([b"\xf3" + struct.pack("<IBB", new, 0x48, 0)])))


def _kill_bot(victim: int, killer: int, weapon: int, now: float, tcp: list, broadcast,
              via: int | None = None, obj: int = 0, quiet: bool = False) -> None:
    bot = _STATE["bots"][victim]
    if not bot.get("knocked"):
        knocked = knock_bot(victim, killer, weapon)    # a blast, a knife...: knocked down instead
        if knocked is not None:
            tcp.extend(knocked)
            return
    bot["knocked"] = None
    bot["dead_since"] = time.monotonic()
    bot["moving"] = False
    if _STATE.get("bot_threat_memory") and killer != victim:
        _src = _PLAYERS.get(killer) or _STATE["bots"].get(killer)
        if _src and _src.get("pos") is not None:
            bot["revenge"] = (killer, list(_src["pos"]), now)
    msgs = kill_msgs(victim, killer, weapon, via, obj)
    if quiet:
        # no KillPlayer (no kill feed line, Nov 21, a player):
        # the NPC leaves the match at once instead (RemovePlayer), its death hooks' messages kept
        msgs = [m for m in msgs if m[:1] != KILL_OP] + npc_gone(victim)
    tcp.extend(msgs)
    drop_knives_on(victim, broadcast, now)
    if killer != victim:        # a map hazard (Titan's pit) scores for nobody
        killer_team = (_PLAYERS[killer].get("team", 1) if killer in _PLAYERS
                       else _STATE["bots"].get(killer, {}).get("team", 0))
        _add_team_point(killer_team, killer)
    if bot.get("npc"):
        # a mode's NPC doesn't come back: its body goes a few seconds later
        def gone(victim=victim):
            broadcast(npc_gone(victim))
        body = _STATE.get("npc_body_seconds")
        _STATE["timers"].append((now + (float(body) if body else NPC_BODY_SECONDS), gone))
    elif RESPAWN:
        # a custom room's Respawn limit and Respawn delay penalty hold for bots too (Nov 26, login_flow._room_life):
        # out of respawns, it stays down until the next round brings everyone back
        life_hook = _STATE.get("room_life_hook")
        try:
            life = life_hook(victim) if life_hook is not None else None
        except Exception:
            life = None
        if life is not None and not life[0]:
            return
        extra = float(life[1]) if life is not None else 0.0

        def back(victim=victim):
            if _no_respawn_now():
                return           # (Dec 11) the match is decided: nobody comes back
            pool = _STATE.get("spawn_pool") or {}
            team = _STATE["bots"].get(victim, {}).get("team", 0)
            pos = pick_respawn(team, pool, victim)
            if pos is not None:
                set_spawn(victim, pos)
            revive_bot(victim, broadcast)
        _STATE["timers"].append((now + BOT_RESPAWN_SECONDS + extra, back))


# Nov 10, a player: a knife or tomahawk that hit the bot falls off
# it too when the thrower's EntityAttach fa hadn't come (yet): the hit itself
# names the bot (login_flow: "hit_target"), and a knife that killed it is
# dropped as the death is handled, before any attach.
KNIFE_HIT_DROP_SECONDS = 1.0


def knife_trace(step: str, obj: int, **fields) -> None:
    """login_flow._knife_trace once login_flow is loaded ("knife_trace")."""


def drop_knives_on(victim: int, broadcast, now: float | None = None) -> int:
    """Knives stuck in a bot that has just died fall off it (EntityDetach fb)
    a moment later, as the body goes down (login_flow._knife_off_dead_bot
    notes them; or the hit named it). Returns how many."""
    now = time.monotonic() if now is None else now
    n = 0
    for obj, g in list(_THROWN.items()):
        # (one lying on the ground or gone stays where it is: a knife in the
        # bot's body is "landed" too, by its 99 state 1 or 3)
        if g.get("dropped") or g.get("ground"):
            continue
        if g.get("on_bot") != victim and g.get("hit_target") != victim:
            continue
        if g.get("on_bot") != victim:
            g.setdefault("drop_after", KNIFE_HIT_DROP_SECONDS)
        g["dropped"] = True
        n += 1

        def drop(obj=obj, g=g):
            if _THROWN.get(obj) is g and not g.get("detached"):
                g["detached"] = True
                broadcast([b"\xfb" + struct.pack("<I", obj)])
                knife_trace("fb", obj, why="death", victim=victim)
        _STATE["timers"].append((now + float(g.get("drop_after") or 0.8), drop))
        knife_trace("death", obj, victim=victim, after=float(g.get("drop_after") or 0.8))
    return n


def _player_back(target: int, tcp_out, respawn):
    """The respawn of a real player killed by a bot (run by arm_respawn)."""
    def back(target=target):
        if _STATE.get("finished"):
            return     # brought back at the match end already
        target = current_entity(target)     # changed class while dead
        reset_player(target)
        msgs = respawn(target)
        target = current_entity(target)     # a new id after the respawn
        tcp_out(msgs + [no_damage(target)])
        _PLAYERS.setdefault(target, {})["protected_until"] = time.monotonic() + SPAWN_PROTECT_SECONDS

        # The respawned character's scoreboard row starts empty and only
        # exists once the client has built it, so re-send the score a
        # little later.
        def rescore(target=target):
            tcp_out(contribution(target))
        t = time.monotonic()
        _STATE["timers"].append((t + 1.5, rescore))
        _STATE["timers"].append((t + 4.0, rescore))
    return back


def debug_kill_player(entity: int, tcp_out, respawn) -> bool:
    """Test command (/die in chat): the player is killed by the nearest enemy
    bot (or by nobody) and respawns like after any death."""
    p = _PLAYERS.get(entity)
    if p is None or p.get("dead") or _STATE.get("finished"):
        return False
    team = p.get("team", 1)
    with _STATE["lock"]:
        live = [(e, b) for e, b in _STATE["bots"].items()
                if b["hp"] > 0 and (b.get("team") != team or _STATE.get("ffa"))]
        if live and p.get("pos") is not None:
            live.sort(key=lambda eb: math.hypot(eb[1]["pos"][0] - p["pos"][0], eb[1]["pos"][2] - p["pos"][2])
                      if eb[1].get("pos") is not None else 1e9)
        killer = live[0][0] if live else entity
        p["hp"] = 0
        p["dead"] = True
        out = []
        if killer != entity and SEND_ATTACK_FROM_BOTS and p.get("pos") is not None:
            # the death screen's "Killed by" comes from the last Attack bf;
            # without one it named the player itself (Oct 21)
            kpos = _STATE["bots"][killer].get("pos") or p["pos"]
            out.append(_bot_attack(entity, killer, kpos, p["pos"], 100.0))
        out += [change_hp(entity, 0)] + kill_msgs(entity, killer, bot_weapon(killer))
        if RESPAWN:
            _STATE["timers"].append((time.monotonic() + PLAYER_RESPAWN_SECONDS,
                                     arm_respawn(entity, _player_back(entity, tcp_out, respawn))))
    tcp_out(out)
    return True


# A remote player's burst as the official server relayed it (replay 00):
# ChangeSubAction f3 <entity> 03 00, WeaponTrigger f0 <entity> 01 + 4 x 00,
# the WeaponFire F1 shots, ~50 ms after the last one f0 <entity> 00, and
# ~0.4-1.8 s later f3 <entity> 48 00 (back to idle). Ours sent only the F1s.
TRIGGER_RELEASE_AFTER = 0.06
# A shooter's sound that never ends (Dec 23, a player's clip, Dam: a teammate's AUG heard firing for 25 s after a
# 0.3 s burst). The game doesn't end a fire at the stop (WeaponTrigger f0 0): the gun finishes its shot (up to ~0.11 s)
# and the shot's sound is faded out a frame or two later, but only while the gun is in the hands (client
# 0x14022f030 returns at once without it). A stop sent as the bot was already on a ladder, its gun put away, was
# lost that way, and the sound ran on until the bot's next burst. Official: 187 of 195 climbs began with no fire in
# the 0.15 s before. So a bot lets go of the trigger at the foot and climbs LADDER_LET_GO later; one that dies firing
# is stopped too (official: a stop after 3,804 of 3,830 such deaths, a median 89 ms later; ours sent none); and one
# that turns to another enemy in mid-burst stops first. Match setting "bot_trigger_stops": false = as before.
LADDER_LET_GO = 0.25
RELOAD_SECONDS = (2.4, 3.0)       # an AK-12 reload, plus the player noticing
IDLE_AFTER = 0.5

# A reload as the official server showed it to the others (78 matches,
# 11,600 reloads): ChangeSubAction f3 <entity> 00 <anim> with rounds still in
# the magazine (median 14 fired), 01 <anim> once it ran dry (30 of 30), and
# f3 48 (idle) about 1.8 s later; anim 0 is the plain reload, 10 and 11 a
# rare skin's. The server's own SyncBulletCount 9c of other characters went
# to everyone too (66,568 of them), which is what a spectator's ammo counter
# shows. Ours had bots stop for their reload with no animation and no 9c, so
# watching one after death its ammo never went down or came back (Nov 5).
SUB_RELOAD_DRY = 0x01
SUB_IDLE = 0x48
RELOAD_ANIM_SECONDS = 1.8

# The bomb in hand (official S&D, 332 plants and 83 defuses in 80 matches):
# the planter's or defuser's character switches to slot 6 (9c <entity>, uid
# 0, gun 248, 0/1 for a plant and 1/0 for a defuse; ChangeWeapon 85 <entity>
# 06; f3 12, 13, 14) and plays f3 46 (plant) or 47 (defuse); done or
# cancelled, it goes back to its gun (9c, 85 <slot>, f3 12, 13, 14) and f3 48.
# Our bots planted and defused standing still with the gun out (Nov 5).
BOMB_HAND_GUN = 248
BOMB_HAND_SLOT = 6
SUB_SWITCH = (0x12, 0x13, 0x14)
SUB_PLANT, SUB_DEFUSE = 0x46, 0x47


def _sub(ent: int, code: int, b: int = 0) -> bytes:
    return b"\xf3" + struct.pack("<IBB", ent, code, b)


# A bot's weapon switch, timed as a player's (Dec 17). Official, other players' switches in the recordings
# 6,558 to the primary, 3,157 to the sidearm with the whole sequence: ChangeWeapon 85
# and ChangeSubAction f3 12 at once, f3 13 a median 174 ms later, f3 14 197 ms, and the idle f3 48 at 586-642 ms;
# a player's first shot came 442 ms (p10) after a switch to the sidearm, 518 ms after one to the primary. Ours sent
# 85, 12, 13, 14 and 48 in one go: the idle at once ended the draw before it played. Match setting "bot_switch_draw"
# default on; false = as before: 85 and 12 now, 13 / 14 / 48 later (combat_tick's _switch_tick), and no shot from
# the new gun for SWITCH_DRAW_SECONDS.
SWITCH_SUB_TIMES = ((0x13, 0.174), (0x14, 0.197), (SUB_IDLE, 0.62))
SWITCH_DRAW_SECONDS = 0.45
# A gun changed with the trigger still held (Dec 23): a bot whose magazine ran dry drew its sidearm in the same instant as
# its last shot, and its stop followed a moment later, for the new gun. Official (70 recordings): 742 of 768 draws of the
# sidearm within 2 s of a shot came after the stop, half of them 0.54 s or more after. Now the stop first and the draw
# SWITCH_AFTER_STOP later (LADDER_LET_GO's note: the gun finishes its shot). With "bot_trigger_stops".
SWITCH_AFTER_STOP = 0.15


def _draw(ent: int, bot: dict | None, slot: int, now: float | None, lead: list) -> list[bytes]:
    """The switch's messages: lead (its ammo), 85 and the sub actions, timed when "bot_switch_draw" is on and the
    bot and time are known; else all at once, as before."""
    weapon = [b"\x85" + struct.pack("<IBIB", ent, slot, 0x414, 0)]
    if bot is None or now is None or not _STATE.get("bot_switch_draw", True):
        return lead + weapon + [_sub(ent, s) for s in SUB_SWITCH] + [_sub(ent, SUB_IDLE)]
    stop: list = []
    if bot.get("trigger") and _STATE.get("bot_trigger_stops", True):
        _trigger(ent, bot, False, now, stop)
        bot.pop("idle_at", None)                      # the switch ends in the idle stance itself
        now += SWITCH_AFTER_STOP
    bot["switch_subs"] = [(now + dt, code) for code, dt in SWITCH_SUB_TIMES]
    bot["next_shot"] = max(bot.get("next_shot", 0.0), now + SWITCH_DRAW_SECONDS)
    first = lead + weapon + [_sub(ent, SUB_SWITCH[0])]
    if stop:
        bot["switch_subs"][:0] = [(now, m) for m in first]
        return stop
    return first


def _switch_tick(ent: int, bot: dict, now: float, out: list) -> None:
    """The rest of a timed switch (_draw), each sub action when it's due."""
    subs = bot.get("switch_subs")
    if not subs:
        return
    while subs and now >= subs[0][0]:
        got = subs.pop(0)[1]
        out.append(got if isinstance(got, bytes) else _sub(ent, got))
    if not subs:
        bot.pop("switch_subs", None)


def _gun_in_hand(ent: int, bot: dict, now: float | None = None) -> list[bytes]:
    """A bot's gun drawn again (its ammo, ChangeWeapon to the slot it holds,
    the switch's sub actions and the idle stance), as after a plant."""
    slot = int(bot.get("hold_slot", 0))
    msg = _bot_ammo_msg(ent, bot) if extra("ammo") else None
    return _draw(ent, bot, slot, now, [msg] if msg else [])


def _bot_ammo_msg(ent: int, bot: dict):
    """SyncBulletCount 9c of the gun a bot holds, with its magazine and
    reserve as they are now (None if the gun isn't the one it fires)."""
    msgs = ammo_sync(ent, int(bot.get("hold_slot", 0)))
    if not msgs or len(msgs[0]) < 19:
        return None
    m = bytearray(msgs[0])
    gun = struct.unpack_from("<H", m, 13)[0]
    if gun != int(bot_profile(bot, ent).get("weapon", gun)):
        return None
    if bot.get("mag") is not None:
        struct.pack_into("<H", m, 15, max(0, int(bot["mag"])))
    if bot.get("reserve") is not None:
        struct.pack_into("<H", m, 17, max(0, int(bot["reserve"])))
    return bytes(m)


def _bot_kill_bolts(killer: int) -> None:
    """Limited bolts: a bot's kill is worth what the magazine it leaves is worth to a player (bots pick none up)."""
    rules, bot = _STATE.get("bolt_rules"), _STATE["bots"].get(killer)
    if not rules or bot is None or bot_weapon(killer) not in CROSSBOW_GUNS or bot.get("reserve") is None:
        return
    bot["reserve"] = min(max(0, rules["life"] - 1), bot["reserve"] + rules["kill"])
    if bot.pop("dry_until", None) is not None:
        now = time.monotonic()
        bot["reload_done"] = now + RELOAD_ANIM_SECONDS
        bot["next_shot"] = min(bot.get("next_shot", now), now + RELOAD_SECONDS[1])


def _bot_reload(ent: int, bot: dict, cap: int, now: float, out: list) -> int:
    """A bot's magazine ran dry: the rounds it reloads (from its reserve; a
    bot that has fired everything it carries still gets a magazine, as it
    can't pick up ammo yet), and the reload's animation for everyone."""
    res = bot.get("reserve")
    rules = _STATE.get("bolt_rules") if bot_weapon(ent) in CROSSBOW_GUNS else None
    if res is None:
        msg = _bot_ammo_msg(ent, bot)
        res = struct.unpack_from("<H", msg, 17)[0] if msg else cap * 3
        if rules:
            res = max(0, rules["life"] - cap)
    take = min(cap, res) if res > 0 else cap
    bot.pop("dry_until", None)
    if rules and res <= 0:
        # limited bolts (login_flow._bolt_rules): none left, so its next one comes when a player's would
        bot["dry_until"] = now + (rules["dry"] or DROP_SECONDS)
    if _STATE.get("bot_unlimited_ammo"):
        take = cap                      # a role mode's bots never run low (login_flow._role_bots)
    else:
        bot["reserve"] = max(0, res - take)
    if extra("trigger"):
        out.append(_sub(ent, SUB_RELOAD_DRY))
        bot.pop("idle_at", None)
    bot["reload_done"] = bot.get("dry_until", now) + RELOAD_ANIM_SECONDS
    return take


# A bot's sidearm when its magazine runs dry in a fight (Nov 21). A
# player draws the sidearm (ChangeWeapon 85 to slot 1 and the switch's sub
# actions) faster than they reload. The bot then fights with its loadout's
# pistol (bot["gun"], so bot_profile and bot_weapon follow) until no enemy has
# been in sight for SECONDARY_BACK_SECONDS, then draws its primary again and
# reloads it. Not in the role and one-gun modes (weapon_profile other than
# rifle), Gun Game (its level gun) or for Takeover's NPCs.
# "bots_secondary_on_empty" (match setting, a trial; off = the reload as before).
SECONDARY_SWITCH_SECONDS = (0.35, 0.6)
SECONDARY_BACK_SECONDS = 3.0


def _switch_msgs(ent: int, slot: int, bot: dict | None = None, now: float | None = None) -> list[bytes]:
    return _draw(ent, bot, slot, now, [])


def _secondary_note(ent: int, bot: dict, why: str, gun2: int = 0) -> None:
    """The "bot_secondary" event (Nov 22): why a
    bot with an empty magazine did or didn't draw its sidearm, once per life
    (and every switch), through "secondary_log_hook"."""
    life = bot.get("dead_until", 0.0)
    if why != "switched" and bot.get("secondary_noted") == life:
        return
    bot["secondary_noted"] = life
    hook = _STATE.get("secondary_log_hook")
    if hook is None:
        return
    try:
        hook(entity=int(ent), why=why, gun=int(bot.get("gun") or 0), gun2=int(gun2 or 0),
             profile=str(_STATE.get("weapon_profile")), kind=gun_kind(int(gun2)) if gun2 else "")
    except Exception:
        pass


# (Dec 16) Only a
# "pistol" was drawn, so a bot whose sidearm was a shotgun (M1014, Jackhammer, SPAS-12, M1887) or a machine pistol
# (KARD, Glock 18C, M93R) reloaded instead (bot_secondary "not_a_pistol"). Every sidearm-slot gun is
# drawn now except the launchers, the crossbow, the Wolverine and the taser, which are no answer to an enemy in reach.
BOT_DRAWS = frozenset(SIDEARM_GUNS - {193, 194, 198, 205, 206})


def _to_secondary(ent: int, bot: dict, now: float, out: list):
    """Draw the sidearm instead of reloading: its magazine, or None."""
    import random
    if not _STATE.get("secondary_on_empty") or bot.get("on_secondary") is not None:
        return None
    if bot.get("target") is None or bot.get("npc") or _STATE.get("weapon_profile") not in (None, "rifle"):
        _secondary_note(ent, bot, "no_target" if bot.get("target") is None else
                        "npc" if bot.get("npc") else "profile")
        return None
    if _gun_game_bot(ent):
        # Gun Game: the level gun only. (Nov 28, a player's report: this checked that bot_gun_hook was set, and login_flow always sets it, so no bot in
        # any mode ever drew its sidearm; the knife had the same mistake on Nov 10, _gun_game_bot)
        _secondary_note(ent, bot, "gun_game")
        return None
    hook = _STATE.get("secondary_hook")
    try:
        gun2 = int(hook(ent) or 0) if hook is not None else 0
    except Exception:
        gun2 = 0
    if gun2 and room_banned(gun2):
        _secondary_note(ent, bot, "room_banned", gun2)
        return None
    if not gun2 or gun2 == bot.get("gun") or gun2 not in BOT_DRAWS:
        _secondary_note(ent, bot, "no_sidearm" if not gun2 else "same_gun" if gun2 == bot.get("gun")
                        else "not_a_pistol", gun2)
        return None
    _secondary_note(ent, bot, "switched", gun2)
    bot["on_secondary"] = now
    bot["primary_gun"] = bot.get("gun")
    bot["primary_reserve"] = bot.get("reserve")
    bot["gun"] = gun2
    bot["hold_slot"] = 1
    cap, total = bot_capacity(ent, gun2)
    cap = cap or 12
    bot["reserve"] = max(0, (total or cap * 4) - cap)
    bot.pop("reload_done", None)
    out.extend(_switch_msgs(ent, 1, bot, now))
    bot["next_shot"] = max(bot.get("next_shot", 0.0), now + random.uniform(*SECONDARY_SWITCH_SECONDS))
    return cap


def _secondary_back(ent: int, bot: dict, now: float, out: list) -> None:
    """Back to the primary once no enemy has been in sight for a while (or
    the setting went off): drawn, then reloaded (it was empty)."""
    since = bot.get("on_secondary")
    if since is None:
        return
    if bot.get("target") is not None:
        bot["secondary_seen"] = now
        return
    if _STATE.get("secondary_on_empty") and now - bot.get("secondary_seen", since) < SECONDARY_BACK_SECONDS:
        return
    for k in ("on_secondary", "secondary_seen"):
        bot.pop(k, None)
    if bot.get("primary_gun"):
        bot["gun"] = bot.pop("primary_gun")
    bot["reserve"] = bot.pop("primary_reserve", None)
    bot["hold_slot"] = 0
    out.extend(_switch_msgs(ent, 0, bot, now))
    cap = bot_capacity(ent, int(bot.get("gun") or _profile()["weapon"]))[0] or 30
    bot["mag"] = _bot_reload(ent, bot, cap, now, out)


def _empty_mag(ent: int, bot: dict, wp: dict, now: float, out: list) -> tuple:
    """(rounds left in the burst, the new magazine) once a bot has fired its
    last round: a reload like a player's (Oct 22: bots never reloaded and
    could fire forever), shown (Nov 5); a snowball (profile no_reload) is
    simply the next one in hand, no reload shown (Nov 12)."""
    import random
    if wp.get("no_reload") and not _STATE.get("bot_snowball_reload"):
        bot["next_shot"] = now + random.uniform(*wp["pause"])
        return 0, int((GUNS.get(wp["weapon"]) or {}).get("mag") or 1)
    side = _to_secondary(ent, bot, now, out)
    if side is not None:
        return 0, side
    cap = bot_capacity(ent, int(wp["weapon"]))[0] or 30
    mag = _bot_reload(ent, bot, cap, now, out)
    bot["next_shot"] = bot.get("dry_until", now) + random.uniform(*RELOAD_SECONDS)
    return 0, mag


def _reload_tick(ent: int, bot: dict, now: float, out: list) -> None:
    """The end of a bot's reload: its new ammo and the idle stance."""
    if now < bot.get("reload_done", float("inf")):
        return
    bot.pop("reload_done", None)
    if extra("ammo"):
        msg = _bot_ammo_msg(ent, bot)
        if msg:
            out.append(msg)
    if extra("trigger") and not bot.get("trigger"):
        out.append(_sub(ent, SUB_IDLE))


# The knife when the magazine is dry (Nov 10). A
# bot reloading with its enemy within KNIFE_REACH swings its knife, as an
# official player's quick melee showed to everyone else: ChangeSubAction
# f3 <entity> 15 03 for a heavy attack, 15 02 for a light one, and nothing
# more until the hit's Attack (official, 80 recordings: 118 heavy attacks
# hit 305-409 ms after their 15 03, median 319 ms; light ones 141-341 ms).
# Heavy does the knife's gun_info "damage" (100, a kill to the body), light
# its "damage_sub" (50-70); official heavy swings hit 118 times in 138. The
# swing cuts the reload short, as a player's does, so it starts again after.
# "bots_knife" (match setting, off unless set) turns it on; never in a mode
# whose role carries no knife (pistol, shotgun, crossbow, snowball,
# Rocketman: login_flow sets "no_knife_mode"); in Gun Game only with
# "knife_gun_game" (login_flow, match_settings bots_knife_gun_game, on).
KNIFE_REACH = 180.0                    # cm across (Combat Knife range_min 190)
KNIFE_LUNGE = 1.3                      # the hit still lands this much further out
KNIFE_RISE = 90.0                      # cm up or down
KNIFE_REACT = (0.15, 0.35)             # s: seeing the enemy in reach to the first swing
KNIFE_HEAVY_CHANCE = 0.6
KNIFE_HIT_AFTER = {3: 0.32, 2: 0.30}   # s from the swing to its hit
KNIFE_HIT_CHANCE = {3: 0.85, 2: 0.75}
KNIFE_AGAIN = {3: 1.25, 2: 0.6}        # s from one swing to the next
KNIFE_RECOVER = 0.35                   # s after the hit before the reload starts again
# The gun comes back after the swing (Nov 10). Official, 347 quick melees by other players in 60 TDM
# recordings: the swinger's game sent ChangeWeapon 85 <slot> with the switch's
# f3 13 / 14 and then the idle f3 48 a light swing's median 409 ms after its
# 15 02 (p10-p90 403-474) and a heavy one's 1,117 ms after its 15 03
# (1,083-1,321). Ours never sent it, so every other game kept the knife in
# the bot's hands for the rest of its life.
KNIFE_GUN_BACK = {3: 1.12, 2: 0.41}    # s from the swing to its gun drawn again
KNIFE_DRAW_SECONDS = 0.7               # the gun coming up after that: no aiming or shots yet
KNIFE_PART = 2                         # the body
# A swing with the melee weapon already in hand (Dec 23, a tester, Melee: bots switch from their knife to their knife).
# f3 15 02 / 15 03 above is the quick melee of somebody holding a gun: the game puts the gun away, takes the knife out,
# and the 85 after it brings the gun back. Official, other players with slot 4 in hand (8 swings in the test set's
# recordings, tdm_01 and snd_05): 15 00 for a light swing and 15 01 for a heavy one, then only the idle 48, 564-607 ms
# and 1,379-1,396 ms after it; no 85 and no 13 / 14. Match setting "bot_melee_in_hand" (off unless set).
KNIFE_IDLE_HELD = {3: 1.385, 2: 0.575}
MELEE_SLOT = 4
SUB_MELEE = 0x15


def _melee_held(bot: dict) -> bool:
    """The bot has its melee weapon in hand anyway (Melee, Boxing, a cyborg), with "bot_melee_in_hand"."""
    return bool(_STATE.get("melee_in_hand")) and int(bot.get("hold_slot", 0) or 0) == MELEE_SLOT


def _knife_weapon(ent: int) -> int:
    """The bot's melee weapon (the kill feed's): its role's, else its
    loadout's (login_flow's melee_hook), else the Combat Knife."""
    role = _STATE.get("role_knife")
    if role is not None:
        return int(role)                # a mode's own (Boxing's FIST is gun 0)
    hook = _STATE.get("melee_hook")
    if hook is not None:
        try:
            gun = hook(ent)
            if gun:
                return int(gun)
        except Exception:
            pass
    return MELEE_WEAPON


# Close in, it's the knife (Nov 10): an enemy within KNIFE_CLOSE
# puts the bot on its knife for that enemy (bot["melee_on"]) until it is
# further than KNIFE_LEAVE or dead; out of reach meanwhile, the bot closes in
# instead of shooting. A reloading bot still knifes anyone in reach.
# match_settings "bots_knife_close": false = reloading bots only, as before.
KNIFE_CLOSE = 200.0
SEEK_GUN_FIGHT_CM = 600.0               # a bot going for a gun takes on an enemy this close (_targets)
KNIFE_LEAVE = 500.0
# (Nov 24, Tower TDM: a report. Their 67.rep: the bot came
# within 2 m, then stood 2.3-2.5 m from them for 9 s without a shot: on its knife for them (KNIFE_CLOSE) but out of reach
# (KNIFE_REACH 1.8 m), and its route in ended on the nav node nearest them, 2.3 m off, so it never got there and never
# fired.) Closing in for longer than KNIFE_CHASE_S without a swing puts the gun back up, and the knife waits
# KNIFE_CHASE_COOLDOWN before it can be drawn for a close enemy again (a reloading bot still knifes anyone in reach;
# Melee and cyborgs keep closing in: a knife is all they have).
KNIFE_CHASE_S = 1.2
KNIFE_CHASE_COOLDOWN = 3.0


def _gun_game_bot(ent: int) -> bool:
    """Is this bot on a Gun Game level gun (bot_gun_hook gives one)? The
    hook is always set (login_flow); it answers only in Gun Game. Checking
    that it was set (Nov 10) kept every bot from knifing in every mode."""
    hook = _STATE.get("bot_gun_hook")
    if hook is None:
        return False
    try:
        return bool(hook(ent))
    except Exception:
        return False


def _melee_only() -> bool:
    """Melee (25): knives only, for the bots too (WEAPON_PROFILES "melee")."""
    return bool(_profile().get("melee"))


# (Dec 16) With no path to the node nearest its target (_route empty: a mode NPC's routes leave out the
# elevators, _npc_off_elevators, and a Metal Reaper's the climbs), a chase route was that node alone, so the bot walked
# a straight line to it across the map, through walls and over the edge. Now that is only for a node within
# MELEE_BEELINE_CM; farther, no route (the bomber goes off where it can reach, _bomber_at_end, or waits for a path).
# _STATE "melee_beeline_far" (match setting "bot_melee_beeline_far", default false) = as before.
MELEE_BEELINE_CM = 400.0


# With only its fists or a knife a bot ran on along a fight route between two blows (what keeps a shooting bot from
# standing in one spot), so it circled whoever it fought: a player saw nobody and was hit from the side every 1-3 s (Dec
# 22, Boxing on the test server: 31 blows from two bots, each from another side). With "bot_melee_hold" it stays before its
# enemy while they are in reach. The FIST also reaches only as far as gun_info has it (max_range 150), not a knife's 180.
FIST_WEAPON = 0


def _melee_stands(ent: int, bot: dict, kind: str, tpos) -> bool:
    if not _STATE.get("melee_hold") or bot.get("flag_run") or kind not in ("player", "bot"):
        return False
    if not (_melee_only() or bot.get("melee_only") or room_melee_only(bot)):
        return False
    pos = bot["pos"]
    return _melee_reaches(ent, math.hypot(tpos[0] - pos[0], tpos[2] - pos[2]), abs(tpos[1] - pos[1]))


def _melee_reaches(ent: int, across: float, rise: float, lunge: float = 1.0) -> bool:
    """In reach of a blow. On stairs two bots a step too far apart in height (99 cm, KNIFE_RISE 90) and 92 cm across ran
    round each other for minutes (Dam, Melee): with "bot_melee_hold" what counts there is how far apart they are."""
    reach = _melee_reach(ent)
    return across <= reach * lunge and (rise <= KNIFE_RISE or bool(_STATE.get("melee_hold")) and math.hypot(across, rise) <= reach)


def _melee_reach(ent: int) -> float:
    if not _STATE.get("melee_hold"):
        return KNIFE_REACH
    weapon = _knife_weapon(ent)
    return float((GUNS.get(weapon) or {}).get("max_range") or KNIFE_REACH) if weapon == FIST_WEAPON else KNIFE_REACH


# (Dec 23, Cyborg and Melee on Cloud 9: knife bots turned to and fro at (-343, 406, -4543) for minutes.) A knife bot's
# route was worked out again every tick from the point nearest it; half way along a leg that is another point, whose
# route starts back the way it came. With "bot_melee_keep_route" (match setting, default off) a bot keeps the route it
# is on while it leads to the point nearest its enemy and it gets nearer the route's next point.
KEEP_ROUTE_STEP_CM = 20.0        # this much nearer counts
KEEP_ROUTE_S = 1.0               # no nearer for this long: worked out again


def _kept_melee_route(bot: dict, goal: int) -> list[int]:
    path, pos, nodes = bot.get("path"), bot.get("pos"), _NAV.get("nodes") or []
    if (not _STATE.get("melee_keep_route") or not path or path[-1] != goal or pos is None
            or not all(0 <= i < len(nodes) for i in path)):
        bot.pop("melee_leg", None)
        return []
    now, d = time.monotonic(), math.dist(pos, nodes[path[0]])
    leg = bot.get("melee_leg")
    if leg is None or leg[0] != path[0] or d < leg[1] - KEEP_ROUTE_STEP_CM:
        bot["melee_leg"] = (path[0], d, now)
        return list(path)
    if now - leg[2] < KEEP_ROUTE_S:
        return list(path)
    bot.pop("melee_leg", None)
    return []


def _melee_route(bot: dict, tpos) -> list[int]:
    here, goal = _start_node(bot.get("pos")), _nearest(tpos)
    if here is None or goal is None:
        return []
    kept = _kept_melee_route(bot, goal)
    if kept:
        return kept
    route = _route(here, goal, bot)
    if len(route) > 1:
        return _from_here(bot["pos"], route)
    if here != goal and not _STATE.get("melee_beeline_far", False):
        nodes = _NAV.get("nodes") or []
        try:
            n, pos = nodes[goal], bot["pos"]
            if math.hypot(n[0] - pos[0], n[2] - pos[2]) > MELEE_BEELINE_CM or abs(n[1] - pos[1]) > KNIFE_RISE * 2:
                return []
        except (IndexError, TypeError):
            return []
    return [goal]


# A knife-only bot with no way to its enemy gives up on it (Dec 17, a tester). Without the
# straight walk (melee_beeline_far off), a Melee, Cyborg or melee-only-room bot whose enemy stood more than
# MELEE_BEELINE_CM away on a spot its paths don't reach (a nav island, across a lowered Dam lift or a whole window)
# got no route, and as a knife is all it has, it never gave up (gun bots go back to the gun after KNIFE_CHASE_S): it
# stood there, every tick, until the enemy moved, left its sight or died. Now, after KNIFE_NO_WAY_S with no route to
# that enemy, it leaves them alone for KNIFE_SKIP_S unless they come within MELEE_BEELINE_CM (_melee_skipped, in
# _targets), and takes another enemy or goes on its way. Only with melee_beeline_far off; _STATE "knife_give_up"
# (match setting "bot_knife_give_up", default true) false = as before.
KNIFE_NO_WAY_S = 1.2
KNIFE_SKIP_S = 8.0


# (Dec 18: Island Melee, bots stood a minute at (780, 527, -5035), 2.9 m from the player
# they chased at team 1's spawn (534, 538, -5190).) A knife chase routes to the path point nearest the enemy; an enemy
# standing off the paths near that point was never reached: at the route's end the bot stood on
# that point, out of KNIFE_REACH, and with the enemy that close it never gave up either (_melee_skipped). Players
# stand off the paths often (1 in 8 of a player's recorded spots more than 2 m from a path point: _bomber_at_end).
# "bot_knife_last_leg" (default off): at the route's end the bot walks straight at the enemy (_knife_leg_step) when
# the sight grid shows that line clear at the knees and at the chest and a floor all along it within KNIFE_RISE
# (_knife_leg_ok); otherwise as before.
KNIFE_LEG_ARRIVED_CM = 60.0      # a route whose one point is this close: the bot is at the route's end
KNIFE_LEG_SAMPLE_CM = 25.0       # the floor is looked for this often along the line
KNIFE_LEG_FRESH_S = 0.5          # _advance walks a leg set this recently (by _knife_swing, every tick it closes in)
KNIFE_LEG_MAX_CM = 600.0         # the longest straight walk (Gas Station Boxing: 4.0 m from the nearest path point,
                                 # a gap in the paths over open floor; past MELEE_BEELINE_CM the chase had no route)


def _at_route_end(bot: dict, path) -> bool:
    if not path:
        return True
    if len(path) > 1:
        return False
    nodes = _NAV.get("nodes") or []
    try:
        n, pos = nodes[path[0]], bot["pos"]
    except (IndexError, TypeError, KeyError):
        return False
    return math.hypot(n[0] - pos[0], n[2] - pos[2]) <= KNIFE_LEG_ARRIVED_CM and abs(n[1] - pos[1]) <= KNIFE_RISE


def _on_knife_leg(bot: dict, path, now: float) -> bool:
    """Is it on that last walk already? (Dec 23, Cyborg on Station: 60 cm along it the bot was no longer at its route's
    end and went back to the path point, to and fro for minutes, 3 m from the last human: a player who stood off the
    paths was safe from every knife.)"""
    leg = bot.get("knife_leg")
    return leg is not None and now - leg[1] < KNIFE_LEG_FRESH_S and len(path or ()) <= 1


def _knife_leg_ok(pos, tpos) -> bool:
    """The straight walk from pos to tpos is clear and has a floor (see above)."""
    g = _STATE.get("sight3d")
    if g is None or pos is None or tpos is None:
        return False
    d = math.hypot(tpos[0] - pos[0], tpos[2] - pos[2])
    if d > KNIFE_LEG_MAX_CM or abs(tpos[1] - pos[1]) > KNIFE_RISE:
        return False
    try:
        # heights over the floor at each end (a reported position can sit a little into or over its floor)
        fa = g.floor_below(pos[0], pos[1] + KNIFE_RISE, pos[2], 2 * KNIFE_RISE)
        fb = g.floor_below(tpos[0], tpos[1] + KNIFE_RISE, tpos[2], 2 * KNIFE_RISE)
        ya = pos[1] if fa is None else fa
        yb = tpos[1] if fb is None else fb
        for h in (60.0, 120.0):
            if not g.clear((pos[0], ya + h, pos[2]), (tpos[0], yb + h, tpos[2])):
                return False
        n = max(1, int(d // KNIFE_LEG_SAMPLE_CM))
        for k in range(1, n + 1):
            t = k / n
            x, y, z = (pos[i] + (tpos[i] - pos[i]) * t for i in range(3))
            if g.floor_below(x, y + KNIFE_RISE, z, 2 * KNIFE_RISE) is None:
                return False
    except Exception:                        # noqa: BLE001  (no answer from the grid: no walk)
        return False
    return True


# The bomb on the ground off the bots' paths (Dec 21: every Oceanfront Search and Destroy round with a player
# attacking, a bot stood at (507, 485, 3700) to the round's end). The bot sent for it (snd._fetcher: "focus" the bomb,
# "focus_radius") stops at the path point nearest it and takes it from there within snd.FETCH_END_RADIUS, 2.5 m. On
# three maps the bomb's own spot is further from every path point: Oceanfront 2.52 m, Broadcast 3.1 m, Station 5.0 m,
# so no bot ever took it there. Match setting "snd_fetch_last_leg" (default off): with its route over it walks the
# rest straight when the way is clear (_knife_leg_ok, up to 6 m); snd._bot_plant takes it from there otherwise.
BOMB_LEG_STOP_CM = 60.0


def bomb_leg_ok(bot: dict) -> bool:
    """The bot sent for the bomb, its route over: can it walk the rest straight?"""
    if bot.get("focus_radius") is None or bot.get("focus") is None or bot.get("pos") is None:
        return False
    return _knife_leg_ok(bot["pos"], bot["focus"])


def _knife_leg_step(bot: dict, tpos, dt: float, stop: float | None = None, speed: float | None = None) -> None:
    """One tick of the straight walk at the enemy, on the floor, stopping inside KNIFE_REACH (stop: that close; speed:
    its move code and speed are set already, _fight_gait)."""
    x, y, z = bot["pos"]
    dx, dz = tpos[0] - x, tpos[2] - z
    d = math.hypot(dx, dz)
    room = d - (KNIFE_REACH * 0.6 if stop is None else stop)
    bot["gait"] = "run"
    if speed is None:
        speed = (_knife_pace(bot) or (BOT_RUN_SPEED,))[0]
        bot["move_code"], bot["move_speed"] = RUN_FLAGS >> 8, speed
    if room <= 0 or d <= 0:
        bot["moving"] = False
        return
    step = min(room, speed * max(0.0, dt))
    nx, nz = x + dx / d * step, z + dz / d * step
    ny = y + (tpos[1] - y) * (step / d)
    g = _STATE.get("sight3d")
    try:
        f = g.floor_below(nx, ny + KNIFE_RISE, nz, 2 * KNIFE_RISE) if g is not None else None
    except Exception:                        # noqa: BLE001
        f = None
    if f is not None:
        ny = f
    bot["pos"] = [nx, ny, nz]
    bot["seg_y"] = ny
    bot["yaw"] = int(math.atan2(-dx, dz) / (2 * math.pi) * 65536) & 0xFFFF
    bot["moving"] = True


def _knife_no_way(ent: int, bot: dict, target: int, route: list, now: float) -> bool:
    """A knife-only bot closing in: True when it gives up on this enemy (no route for KNIFE_NO_WAY_S)."""
    if route or _STATE.get("melee_beeline_far", False) or not _STATE.get("knife_give_up", True):
        bot.pop("melee_no_way", None)
        return False
    since = bot.get("melee_no_way")
    if since is None or since[0] != target:
        bot["melee_no_way"] = (target, now)
        return False
    if now - since[1] < KNIFE_NO_WAY_S:
        return False
    bot.pop("melee_no_way", None)
    skip = bot.setdefault("melee_skip", {})
    for k in [k for k, until in skip.items() if until <= now]:
        del skip[k]
    skip[target] = now + KNIFE_SKIP_S
    bot.pop("melee_on", None)
    bot.pop("knife_ready", None)
    for k in ("last_seen", "held"):           # no chase to where it was (_advance) and no watching for it
        bot.pop(k, None)
    bot["target"] = None
    bot["push"] = False
    bot["path"] = []
    hook = _STATE.get("knife_give_up_hook")
    if hook is not None:
        try:
            hook(entity=int(ent), target=int(target))
        except Exception:
            pass
    return True


def _melee_skipped(bot: dict, ent, d: float, now: float) -> bool:
    """An enemy this bot gave up on (_knife_no_way), still out of MELEE_BEELINE_CM."""
    until = (bot.get("melee_skip") or {}).get(ent)
    return until is not None and now < until and d > MELEE_BEELINE_CM


def _knife_swing(ent: int, bot: dict, kind: str, target: int, tpos, now: float, out: list) -> bool:
    """A bot with its enemy in reach swings its knife: while reloading, or
    once the enemy came close (KNIFE_CLOSE). True while it knifes or closes
    in (no shooting then)."""
    if bot.get("knife"):
        return True
    only = _melee_only() or bool(bot.get("melee_only")) or room_melee_only(bot)     # Melee; a Cyborg mode cyborg
    if bot.get("npc") and not only and (not _STATE.get("npc_knife", False) or bot.get("no_knife")):
        # a mode's NPC fights with its own gun (Nov 12), unless its mode gives it a knife (Takeover's sentinels
        # and heavies since Nov 14: npc_knife; never the Metal Reaper)
        bot.pop("melee_on", None)
        return False
    npc_melee = bool(bot.get("npc") and _STATE.get("npc_knife", False))     # Takeover's sentinels
    if ((not _STATE.get("knife") and not only and not npc_melee) or _STATE.get("no_knife_mode")
            or (int(_STATE.get("room_bans") or 0) & ROOM_BAN_MELEE and not only)
            or (_gun_game_bot(ent) and not _STATE.get("knife_gun_game"))
            or (kind not in ("player", "bot") and not (kind == "drone" and only and _STATE.get("knife_drones", True)))):
        bot.pop("melee_on", None)
        return False
    pos = bot["pos"]
    dist = math.hypot(tpos[0] - pos[0], tpos[2] - pos[2])
    rise = abs(tpos[1] - pos[1])
    if kind == "drone" and rise > KNIFE_RISE:
        # Nov 28, a player's report: a knife-only bot now
        # walks up to a placed enemy drone and stabs it ("bots_knife_drones": false, the old way); one out
        # of reach above (an Observer in the air) it leaves alone
        bot.pop("melee_on", None)
        return False
    close_on = _STATE.get("knife_close", True) or only
    if bot.get("on_point") and not only and _point_box(tpos) is None:
        close_on = False                  # it holds the point: no closing in on somebody outside it (_point_hold)
    if bot.get("melee_on") is not None and (bot["melee_on"] != target or (dist > KNIFE_LEAVE and not only)
                                           or not close_on):
        bot.pop("melee_on", None)
    if close_on and ((dist <= KNIFE_CLOSE and rise <= KNIFE_RISE) or only) and (only or now >= bot.get("melee_block", 0.0)):
        if bot.get("melee_on") != target:
            bot["melee_since"] = now
        bot["melee_on"] = target
    melee = bot.get("melee_on") == target
    if not melee and not now < bot.get("reload_done", 0.0):
        return False
    if not _melee_reaches(ent, dist, rise):
        bot.pop("knife_ready", None)
        if not melee:
            return False
        if not only and now - float(bot.setdefault("melee_since", now)) > KNIFE_CHASE_S:
            # closing in got it nowhere: the gun again (KNIFE_CHASE_S)
            bot.pop("melee_on", None)
            bot["melee_block"] = now + KNIFE_CHASE_COOLDOWN
            return False
        # on its knife for this enemy: closes in, no shooting
        _trigger(ent, bot, False, now, out)
        route = _melee_route(bot, tpos)
        path = _leash(bot, route)
        leg = (bool(_STATE.get("knife_last_leg")) and (_at_route_end(bot, path) or _on_knife_leg(bot, path, now))
               and _knife_leg_ok(pos, tpos))
        if leg:
            bot.pop("melee_no_way", None)          # a straight walk there is a way (_knife_no_way)
        elif only and _knife_no_way(ent, bot, target, route, now):
            return True                   # no way there: left alone a while, another enemy or on its way next tick
        bot["push"] = True
        if leg:
            bot["path"] = []
            bot["knife_leg"] = (list(tpos), now)      # the last bit off the paths: _advance walks it
        else:
            bot["path"] = path
            bot.pop("knife_leg", None)
        return True
    import random
    ready = bot.get("knife_ready")
    if ready is None:
        bot["knife_ready"] = now + random.uniform(*KNIFE_REACT)
        return melee                      # on its knife: no shot meanwhile
    if now < ready:
        return melee
    swing = 3 if random.random() < KNIFE_HEAVY_CHANCE else 2
    bot["knife"] = {"hit_at": now + KNIFE_HIT_AFTER[swing], "back_at": None, "target": target,
                    "kind": kind, "heavy": swing == 3, "weapon": _knife_weapon(ent),
                    "gun_at": now + KNIFE_GUN_BACK[swing], "tpos": list(tpos)}
    bot["knife_ready"] = now + KNIFE_AGAIN[swing]
    held = _melee_held(bot)
    if held:
        bot["knife"].update(held=True, gun_at=now + KNIFE_IDLE_HELD[swing])
        bot["knife_ready"] = now + max(KNIFE_AGAIN[swing], KNIFE_IDLE_HELD[swing])
    bot["melee_since"] = now                  # a swing: still in the fight, the chase clock starts again
    _trigger(ent, bot, False, now, out)
    out.extend(end_protection(ent))
    out.append(_sub(ent, SUB_MELEE, swing - 2 if held else swing))
    return True


# Resource Takeover's suicide bombers (npc_takeover_bomber, AI_suv_bomber,
# about one a group: takeover.spawns with "takeover_bombers"): one that sees
# an enemy runs at them and never shoots; once within BOMBER_BLAST_AT it
# sets off its own gun, gun_info 203 "bomber" (explosive, 100 damage, 50 at
# the edge, full to 2.5 m, down to 5 m: blast_hit), as a grenade of its own
# would go off where it stands, and dies by it. The players' games see its
# charge thrown and going off (_bomber_visual); no recording of the mode
# shows one, so how it looks is the trial's open part.
BOMBER_GUN = 203
BOMBER_BLAST_AT = 200.0       # cm away (flat) from the one it runs at
BOMBER_RISE = 200.0           # and at most this far above or below
BOMBER_DRONE_RISE = 400.0     # a drone it runs at: at most this far above (the blast: full to 2.5 m, down to 5 m)


def _bomber_go(ent: int, bot: dict, kind: str, target: int, tpos, now: float, tcp: list, shots: list,
               broadcast) -> None:
    if kind not in ("player", "bot"):
        # a drone: no business of a bomber's, unless "bomber_drones" (match_settings "takeover_bombers_hit_drones"; Nov 21, a player): it runs under the drone
        # and goes off within BOMBER_BLAST_AT flat and BOMBER_DRONE_RISE below it (the blast reaches drones round
        # it through _hurt_around's drone hook)
        if kind != "drone" or not _STATE.get("bomber_drones", False):
            return
    pos = bot["pos"]
    rise = BOMBER_DRONE_RISE if kind == "drone" else BOMBER_RISE
    if (math.hypot(tpos[0] - pos[0], tpos[2] - pos[2]) <= BOMBER_BLAST_AT
            and abs(tpos[1] - pos[1]) <= rise):
        if time.monotonic() < bot.get("armed_at", 0.0):
            return                        # just came in: not yet (npc_announced)
        _bomber_blast(ent, bot, now, tcp, shots, broadcast)
        return
    if kind == "player" and bot.get("bomber_target") != target:
        bot["bomber_target"] = target
        warns = _STATE.setdefault("bomber_warns", [])
        if len(warns) < 64:
            warns.append((target, ent))            # login_flow warns that player (takeover_bomber_warning)
    _trigger(ent, bot, False, now, tcp)
    bot["push"] = True
    route = _melee_route(bot, tpos)
    if _bomber_at_end(bot, route, tpos, rise) and time.monotonic() >= bot.get("armed_at", 0.0):
        _bomber_blast(ent, bot, now, tcp, shots, broadcast)      # as close as its paths get: it goes off here
        return
    bot["path"] = route


# (Dec 13, Resource Takeover) a bomber runs its paths to the
# path point nearest the one it runs at and went off only within BOMBER_BLAST_AT (2 m) of them. Players often stand
# farther than that from every path point (a player's 4,500 recorded route spots on Titan, Observatory, Skypark and
# Mart: 1 in 8 more than 2 m from the nearest), so the bomber got there and stood beside them doing nothing. Now
# at the end of its route (no point left but the one it stands on) it goes off within BOMBER_END_REACH (the blast:
# full damage to 2.5 m, less out to 5 m). _STATE "bomber_end_reach" (match_settings "takeover_bomber_end_reach",
# cm): 0 = as before.
BOMBER_END_REACH = 350.0
BOMBER_END_AT = 100.0          # cm from its last path point: it has arrived


def _bomber_at_end(bot: dict, route, tpos, rise: float) -> bool:
    reach = float(_STATE.get("bomber_end_reach", BOMBER_END_REACH) or 0.0)
    pos = bot["pos"]
    if reach <= 0.0 or abs(tpos[1] - pos[1]) > rise or math.hypot(tpos[0] - pos[0], tpos[2] - pos[2]) > reach:
        return False
    if not route:
        return True
    if len(route) > 1:
        return False
    nodes = _NAV.get("nodes") or []
    if not 0 <= route[0] < len(nodes):
        return True
    n = nodes[route[0]]
    return math.hypot(n[0] - pos[0], n[2] - pos[2]) <= BOMBER_END_AT


# Gun 203 is a thrown weapon (gun_info shoot_type 2, as the frag, Semtex and
# tear gas; triggertime 1 ms): the bomber "throws" its charge at its own feet
# and it goes off at once. So the players' games see it as any grenade:
# UseThrowWeapon 9b announcing it (on_throw's layout: the spot, no speed, a
# 1 ms fuse, the bomber as thrower), then its 99 01 and 8f where it is
# (_chain_go's setting-off). match_settings "bomber_throw": false = only a
# WeaponFire F1 at its feet.
# (the same report: "without explosion") gun 203's charge is the trial's open part (no recording shows a
# bomber); match setting "takeover_bomber_visual_gun" (e.g. 220, the frag: an explosion every game draws) shows the
# throw and its going off as that gun. The damage stays gun 203's. Unset = 203, as before.
def _bomber_visual(ent: int, at, obj: int) -> list[bytes]:
    body = struct.pack("<3f3f3f", *at, 0.0, 0.0, 0.0, 0.0, -1.0, 0.0) + bytes(16)
    gun = int(_STATE.get("bomber_visual_gun") or BOMBER_GUN)
    return [b"\x9b" + struct.pack("<HI", gun, obj) + body + b"\x01" + struct.pack("<II", 1, ent) + b"\x00\x01",
            b"\x99\x01" + struct.pack("<IIII", obj, 1, 0, _now_ms()),
            b"\x8f" + struct.pack("<I3f3ffB", obj, *at, 0.0, 0.0, 0.0, GRENADE_ACTIVATE_F, 0)]


def _bomber_blast(ent: int, bot: dict, now: float, tcp: list, shots: list, broadcast) -> int:
    """The bomber goes off where it stands (call with the lock held).
    Returns how many it hurt."""
    pos = [float(v) for v in bot["pos"]]
    at = (pos[0], pos[1] + 50.0, pos[2])
    obj = next_id()
    if _STATE.get("bomber_throw", True):
        tcp.extend(_bomber_visual(ent, at, obj))
    else:
        shots.append(_fire(ent, pos, pos, 0))
    g = {"thrower": ent, "weapon": BOMBER_GUN, "t": now}
    fire = _STATE.get("bomber_fire_icon", False)
    if fire:
        g["kill_weapon"] = BOMBER_KILL_ICON
    hurt = _hurt_around(obj, at, g, tcp, broadcast)
    if bot["hp"] > 0:
        bot["hp"] = 0
        tcp.append(change_hp(ent, 0))
        _kill_bot(ent, ent, BOMBER_KILL_ICON if fire else BOMBER_GUN, now, tcp, broadcast,
                  quiet=bool(_STATE.get("bomber_quiet")) and bool(bot.get("npc")))
    return hurt


# Nov 20, a player's report:
# gun 203's kill feed icon is a tablet. With _STATE "bomber_fire_icon" (match_settings "takeover_bomber_fire_icon") the kills of its blast, its own death included, name 0xFFFF as a barrel's do (login_flow
# BARREL_WEAPON: the fire icon); the blast's damage stays gun 203's.
BOMBER_KILL_ICON = 0xFFFF


def _knife_hit(ent: int, bot: dict, k: dict, now: float, tcp: list, tcp_out, respawn) -> None:
    """The swing lands (or misses, or its target stepped out of reach)."""
    import random
    target, kind, weapon = k["target"], k["kind"], int(k["weapon"])
    if bot["hp"] <= 0 or bot.get("pos") is None:
        return
    if kind == "drone":
        # a placed drone stands still: the stab lands when it is still in reach of where it was; the damage
        # (a flat knife hit, as a player's) and the drone's end go through drone_shot_hook, outside the lock
        tpos = k.get("tpos")
        pos = bot["pos"]
        if (tpos is None or math.hypot(tpos[0] - pos[0], tpos[2] - pos[2]) > KNIFE_REACH * KNIFE_LUNGE
                or abs(tpos[1] - pos[1]) > KNIFE_RISE):
            return
        _STATE.setdefault("knife_drone_hits", []).append((ent, target, weapon, list(pos)))
        return
    victim = _PLAYERS.get(target) if kind == "player" else _STATE["bots"].get(target)
    if not victim or victim.get("pos") is None or victim.get("dead") or victim.get("hp", PLAYER_HP) <= 0:
        return
    pos, tpos = bot["pos"], victim["pos"]
    if not _melee_reaches(ent, math.hypot(tpos[0] - pos[0], tpos[2] - pos[2]), abs(tpos[1] - pos[1]), KNIFE_LUNGE):
        return
    if random.random() >= KNIFE_HIT_CHANCE[3 if k["heavy"] else 2]:
        return
    g = GUNS.get(weapon) or {}
    dmg = gun_damage(weapon, KNIFE_PART, 0.0 if k["heavy"] else float(g.get("range_max") or 0.0) + 1.0)
    if dmg is None:
        dmg = 100.0 if k["heavy"] else 60.0
    if kind == "player":
        if shield_blocks(target, pos, KNIFE_PART):
            return
        victim["hp"] = victim.get("hp", PLAYER_HP) - dmg
        note_damage(target, ent)
        knocked = knock_player(target, ent, weapon) if victim["hp"] <= 0 else None
        if SEND_ATTACK_FROM_BOTS:
            tcp.append(_bot_attack(target, ent, pos, tpos, victim["hp"] if victim["hp"] > 0 else dmg,
                                   KNIFE_PART, weapon, light=not k["heavy"]))
        if knocked is not None:
            tcp.extend(knocked)                   # knocked down, not dead
            return
        tcp.append(change_hp(target, victim["hp"]))
        if victim["hp"] <= 0:
            victim["dead"] = True
            tcp.extend(kill_msgs(target, ent, weapon))
            _add_team_point(bot.get("team", 0), ent)
            if RESPAWN:
                _STATE["timers"].append((now + PLAYER_RESPAWN_SECONDS,
                                         arm_respawn(target, _player_back(target, tcp_out, respawn))))
    else:
        victim["hp"] -= dmg
        victim["threat"] = (ent, now)
        note_damage(target, ent)
        tcp.append(change_hp(target, victim["hp"]))
        if victim["hp"] <= 0:
            _kill_bot(target, ent, weapon, now, tcp, tcp_out)


def _knife_tick(ent: int, bot: dict, now: float, tcp: list, tcp_out, respawn) -> None:
    k = bot.get("knife")
    if not k:
        return
    if k.get("hit_at") is not None and now >= k["hit_at"]:
        k["hit_at"] = None
        k["back_at"] = k.get("gun_at") or now + KNIFE_RECOVER
        _knife_hit(ent, bot, k, now, tcp, tcp_out, respawn)
    if k.get("back_at") is not None and now >= k["back_at"]:
        bot.pop("knife", None)
        if k.get("held"):
            if bot.get("hp", 0) > 0 and bot.get("pos") is not None:
                tcp.append(_sub(ent, SUB_IDLE))          # it stays in its hand (KNIFE_IDLE_HELD)
        elif bot.get("hp", 0) > 0 and bot.get("pos") is not None:
            tcp.extend(_gun_in_hand(ent, bot, now))      # its gun back in its hands (KNIFE_GUN_BACK)
            # and up before it aims or fires (Nov 11)
            bot["draw_until"] = now + KNIFE_DRAW_SECONDS
            bot["next_shot"] = max(bot.get("next_shot", 0.0), now + KNIFE_DRAW_SECONDS + AIM_LEAD)
        if now < bot.get("reload_done", 0.0) and bot.get("hp", 0) > 0:
            # the swing cut the reload short: it starts again
            if extra("trigger"):
                tcp.append(_sub(ent, SUB_RELOAD_DRY))
                bot.pop("idle_at", None)
            bot["reload_done"] = now + RELOAD_ANIM_SECONDS
            bot["next_shot"] = max(bot.get("next_shot", 0.0), now + RELOAD_ANIM_SECONDS + 0.3)


ACTING_HOLD = 0.6     # s: a plant or defuse not kept up (keep_acting) for this long is over


def keep_acting(ent: int, now: float) -> None:
    bot = _STATE["bots"].get(ent)
    if bot is not None and bot.get("acting"):
        bot["acting_until"] = now + ACTING_HOLD


def bomb_in_hand(ent: int, defuse: bool = False) -> list[bytes]:
    """A bot starts a plant (or a defuse): the bomb in its hands, and the
    animation, as a player's game shows it. It holds its fire until done;
    if nothing keeps it up (keep_acting: the round ended, a player took the
    defuse over, ...) combat_tick gives it its gun back."""
    bot = _STATE["bots"].get(ent)
    if bot is None:
        return []
    bot["acting"] = True
    bot["acting_until"] = time.monotonic() + ACTING_HOLD
    bot.pop("reload_done", None)
    mag, res = (1, 0) if defuse else (0, 1)
    return ([b"\x9c" + struct.pack("<IQHHH", ent, 0, BOMB_HAND_GUN, mag, res),
             b"\x85" + struct.pack("<IBIB", ent, BOMB_HAND_SLOT, 0x414, 0)]
            + [_sub(ent, s) for s in SUB_SWITCH] + [_sub(ent, SUB_DEFUSE if defuse else SUB_PLANT)])


def bomb_out_of_hand(ent: int) -> list[bytes]:
    """The plant or defuse is done or given up: the bot's gun back."""
    bot = _STATE["bots"].get(ent)
    if bot is None or not bot.pop("acting", None):
        return []
    bot.pop("acting_until", None)
    if bot.get("hp", 0) <= 0:
        return []
    slot = int(bot.get("hold_slot", 0))
    msg = _bot_ammo_msg(ent, bot)
    return _draw(ent, bot, slot, time.monotonic(), [msg] if msg else [])


FIGHT_STAND_SECONDS = (0.3, 1.0)   # stand and shoot this long, then keep moving
# (official players fire 84% of their shots on the move)
FIGHT_MOVE_RADIUS = 1200.0         # cm: where a fighting bot moves to
# A fighting bot moves on its own floor, and never by a ladder (Nov 9,
# clip): the moves were any node
# within FIGHT_MOVE_RADIUS across, at any height, so a bot fighting by a
# ladder went up it, saw its enemy below, went down (dropping off the top),
# and up again, and couldn't shoot on the ladder the whole time. Now a fight
# move's node is within FIGHT_MOVE_RISE of the bot's height and its route has
# no ladder leg ("fight_same_floor": false, the old way).
FIGHT_MOVE_RISE = 150.0
FIGHT_ROUTE_TRIES = 6
# Fighting near the point (Nov 5). A bot in a fight moved to
# a spot near itself wherever it was, so a fight next to the zone never
# reached it and nobody stopped a capture. Within OBJECTIVE_FIGHT_REACH of
# the active point (Secure Point, Front Line) most of its fight moves now go
# onto the point; Front Line's defenders past the one inside keep to their
# ring. "objective_fights": false goes back.
OBJECTIVE_FIGHT_REACH = 2500.0
OBJECTIVE_FIGHT_BIAS = 0.7


# Cover (Oct 27, the owner: bots "not taking cover"). A bot that is hit while
# hurt (below COVER_HP) runs, more often than not, to the nearest point its
# attacker can't see from where they stand (the same sight lines bots use,
# within COVER_RADIUS), stays there a few seconds without shooting, and
# comes out to fight again (its HP comes back after REGEN_DELAY).
# Nov 12, a player's report. So a hurt bot keeps fighting:
# match_settings "bot_hurt_cover" (default off) brings the retreat back. Bots
# still get out of an enemy attack drone's way (_evade_drone).
COVER_HP = 60.0
COVER_RADIUS = 1200.0          # cm
COVER_CANDIDATES = 14          # nearest nav points tried
COVER_MAX_HOPS = 8
COVER_CHANCE = 0.7
COVER_HOLD = (2.0, 4.0)        # s in cover
COVER_COOLDOWN = 6.0           # s before it decides again


def _cover_route(bot: dict, threat_pos, radius: float = COVER_RADIUS, hops: int = COVER_MAX_HOPS,
                 candidates: int = COVER_CANDIDATES, safe=None, safe_tries: int = 0) -> list[int]:
    """A route to the nearest nav point the threat can't see. safe(node):
    a stricter test for the first safe_tries such points (a drone's splash,
    _splash_safe); the nearest point that passes it wins, else the nearest
    hidden one as before."""
    nodes = _NAV.get("nodes") or []
    here = _start_node(bot.get("pos"))
    if here is None or threat_pos is None:
        return []
    x, y, z = bot["pos"]
    near = sorted((math.hypot(n[0] - x, n[2] - z), i) for i, n in enumerate(nodes)
                  if i != here and math.hypot(n[0] - x, n[2] - z) <= radius and abs(n[1] - y) <= 300)
    fallback = None
    for _d, i in near[:candidates]:
        if line_of_sight(threat_pos, nodes[i]):
            continue                   # they would see it there
        route = _route(here, i, bot)
        if not route or len(route) - 1 > hops:
            continue
        if safe is None:
            return _from_here(bot["pos"], route)
        if fallback is None:
            fallback = _from_here(bot["pos"], route)
        if safe_tries <= 0:
            break
        safe_tries -= 1
        try:
            if safe(nodes[i]):
                return _from_here(bot["pos"], route)
        except Exception:
            break
    return fallback or []


# Enemy drones (Nov 7). Bots knew nothing of
# drones: a drone's hit sent them to cover from its owner, wherever they
# stood, and only when hurt. Now a bot that can see an enemy attack drone
# close by, or was just hit by one, runs to the nearest point the drone
# can't see (under a roof, behind a wall), holds there a few seconds and
# looks again: the objective waits until the drone is gone or down.
# "bots_evade_drones": false turns it off.
DRONE_EVADE_RANGE = 3500.0          # cm: an enemy attack drone this close and in sight
DRONE_EVADE_HIT_SECONDS = 1.0       # hit by a drone this recently: hide from it whatever the range
DRONE_EVADE_RADIUS = 2000.0         # cm: cover from a drone may be further away
DRONE_EVADE_HOPS = 12
DRONE_EVADE_CANDIDATES = 24
DRONE_EVADE_HOLD = (2.5, 4.5)       # s in cover before looking again
DRONE_EVADE_LOOK = 0.5              # s between looks for drones
DRONE_EVADE_COOLDOWN = 1.0          # s after a hide before the next decision
# The Zeus flies high above what it shoots at (announced ~105 m up): for it
# the range is measured along the ground, up to this far above the bot.
DRONE_HIGH_FLYERS = frozenset({12})
DRONE_EVADE_HIGH = 15000.0          # cm
# The announced killers (Nov 9): a bot
# hid only from a drone it could see within 35 m, so one fighting a player
# never noticed a Hellbird coming. These three warn everyone (the game
# announces them): every enemy bot within this range of one, seen or not,
# drops what it's doing and gets under cover from it (the Zeus: from above),
# and stays there while it's up in range. "drone_alert": false goes back.
DRONE_ALERT = {8: 6000.0, 11: 8000.0, 100: 8000.0, 12: 9000.0}    # blade, hellbird (and its test copy), zeus
DRONE_ABOVE = 3000.0                # cm: the Zeus's threat point, straight above the bot
# The Zeus only once it attacks (Nov 15): from its call
# the bots in range of it hid, while its owner was still taking it into
# position, and the match stopped around it. Now the bots carry on until it
# has fired its first shell (C 96); hit by it, they hide at once as before.
# "zeus_waits_for_fire": false = from the call, as before.
ZEUS_WAITS_FOR_FIRE = frozenset({12})
# Splash (Nov 10): a spot the drone couldn't see still got the bot killed by
# a shell landing beside it. Cover from a drone is now first looked for where
# no shell could hurt: every point within the drone's blast radius of the
# spot (two rings) that the drone could see from where it is, or from right
# above the spot at its height, has a wall or floor between it and the bot
# (the server's own blast test, blast_hit). The nearest such spot of the
# first DRONE_SPLASH_TRIES hidden ones wins; none: the nearest hidden one, as
# before. Radii: the shells' and the Blade's own blast (explosive_damage
# reaches 0 there). "drone_splash_cover": false goes back.
DRONE_SPLASH = {8: 800.0, 11: 250.0, 100: 250.0, 12: 900.0}
DRONE_SPLASH_DEFAULT = 300.0
DRONE_SPLASH_RINGS = (0.45, 0.9)    # of the radius
DRONE_SPLASH_DIRS = 8
DRONE_SPLASH_TRIES = 8
DRONE_SPLASH_BUDGET = 1500          # sight lines per DRONE_SPLASH_WINDOW, all bots together
DRONE_SPLASH_WINDOW = 0.25          # s
_SPLASH_USE = _STATE.setdefault("splash_use", {"t": 0.0, "n": 0})


def _splash_budget(now: float, n: int) -> bool:
    """Take n sight lines from the shared budget (several bots deciding in
    the same tick when a drone is announced); False when it's spent."""
    if now - _SPLASH_USE["t"] > DRONE_SPLASH_WINDOW:
        _SPLASH_USE["t"], _SPLASH_USE["n"] = now, 0
    if _SPLASH_USE["n"] + n > DRONE_SPLASH_BUDGET:
        return False
    _SPLASH_USE["n"] += n
    return True


def _splash_safe(node, views, radius: float, now: float | None = None) -> bool:
    """No shell landing where a view (the drone's place) sees, within radius
    of node, reaches someone standing at node."""
    if now is None:
        now = time.monotonic()
    spots = []
    for f in DRONE_SPLASH_RINGS:
        r = radius * f
        for k in range(DRONE_SPLASH_DIRS):
            a = 2 * math.pi * (k + 0.5 * (f != DRONE_SPLASH_RINGS[0])) / DRONE_SPLASH_DIRS
            spots.append((node[0] + r * math.cos(a), node[1], node[2] + r * math.sin(a)))
    if not _splash_budget(now, len(spots) * (1 + len(views))):
        raise RuntimeError("splash budget spent")       # _cover_route: the plain test
    for spot in spots:
        if not any(line_of_sight(v, spot, 0.0, (BLAST_RISE,)) for v in views):
            continue                   # the drone can't put a shell there
        if line_of_sight(spot, node, BLAST_RISE, BLAST_BODY_HEIGHTS):
            return False               # and its blast would reach the bot
    return True


# The Escort flies at its owner's shoulder (Dec 23, a player on Cruise). It is an attack drone in drone_info, so every bot that saw its owner within DRONE_EVADE_RANGE ran
# off and stood behind a wall for the drone's 30 s. "bots_fight_escorts" (match setting, default off = as before): no
# hiding from it; they fight its owner, and the drone itself as "bots_shoot_escorts" says.
def _escort_fought(drone) -> bool:
    from . import drones
    return bool(_STATE.get("fight_escorts")) and int(drone or 0) in drones.ESCORT_TARGET_KINDS


def _alert_range(drone: int):
    if not _STATE.get("drone_alert", True):
        return None
    return DRONE_ALERT.get(int(drone))


def _drone_dist(bot_pos, drone: int, pos) -> float:
    """How far a drone is from a bot for hiding: straight-line, or along
    the ground for the high flyers (the Zeus)."""
    if int(drone) in DRONE_HIGH_FLYERS:
        if abs(pos[1] - bot_pos[1]) > DRONE_EVADE_HIGH:
            return math.inf
        return math.hypot(pos[0] - bot_pos[0], pos[2] - bot_pos[2])
    return math.dist(bot_pos, pos)


def _drone_threat(bot: dict, now: float):
    """Where the enemy attack drone a bot should hide from is, or None."""
    from . import drones
    team, ffa = bot.get("team"), bool(_STATE.get("ffa"))

    def enemy(side):
        if side in _STATE["bots"]:
            other = _STATE["bots"][side]
            return other is not bot and (ffa or other.get("team") != team)
        p = _PLAYERS.get(side)
        return p is not None and (ffa or p.get("team") != team)
    hit = bot.get("drone_hit")
    if hit is not None and now - hit[1] <= DRONE_EVADE_HIT_SECONDS:
        if _placed_attacker(bot, now) is not None:
            return None              # it fights that one instead (_targets)
        pos = drones.position_of(hit[0]) if not _escort_fought(drones.drone_of(hit[0])) else None
        if pos is not None:
            bot["threat_drone"] = (drones.drone_of(hit[0]), tuple(pos))
            return pos
    x, y, z = bot["pos"]
    for _obj, _drone, pos in drones.attack_drones(enemy):
        if _walker_kind(_drone) or _escort_fought(_drone):
            continue                 # fought, not hidden from (_drone_target), unless it hits hard
        if (int(_drone) in ZEUS_WAITS_FOR_FIRE and _STATE.get("zeus_waits_for_fire", True)
                and not drones.has_fired(_obj)):
            continue                 # called, not attacking yet: the bots carry on (ZEUS_WAITS_FOR_FIRE)
        dist = _drone_dist((x, y, z), _drone, pos)
        alert = _alert_range(_drone)
        if alert is not None and dist <= alert:
            # announced: no need to see it (the Zeus bombs from above: a roof)
            bot["threat_drone"] = (_drone, tuple(pos))
            return [x, y + DRONE_ABOVE, z] if int(_drone) in DRONE_HIGH_FLYERS else pos
        if dist > DRONE_EVADE_RANGE:
            continue
        if line_of_sight(pos, bot["pos"], rise_a=0.0):
            bot["threat_drone"] = (_drone, tuple(pos))
            return pos
    return None


def _splash_test(bot: dict, threat_pos, now: float):
    """safe(node) for _cover_route from the drone the bot hides from, or None."""
    if not _STATE.get("drone_splash_cover", True):
        return None
    drone, at = bot.get("threat_drone") or (None, None)
    radius = DRONE_SPLASH.get(int(drone or 0), DRONE_SPLASH_DEFAULT)
    high = int(drone or 0) in DRONE_HIGH_FLYERS
    tp = (float(threat_pos[0]), float(threat_pos[1]), float(threat_pos[2]))
    alt = tp[1] if not high else None

    def safe(node):
        # where it is, and right above the spot at its height (the Zeus: high above it)
        over = (float(node[0]), (alt if alt is not None else float(node[1]) + DRONE_ABOVE), float(node[2]))
        return _splash_safe(node, (tp, over), radius, now)
    return safe


def _drone_still_near(bot: dict) -> bool:
    """An enemy attack drone is still up within reach of a hiding bot, seen
    or not (a bot behind a wall can't see it, but it hasn't gone)."""
    from . import drones
    team, ffa = bot.get("team"), bool(_STATE.get("ffa"))

    def enemy(side):
        other = _STATE["bots"].get(side) or _PLAYERS.get(side)
        return other is not None and other is not bot and (ffa or other.get("team") != team)
    x, y, z = bot["pos"]
    return any(_drone_dist((x, y, z), _d, pos) <= max(DRONE_EVADE_RANGE * 1.2, _alert_range(_d) or 0.0)
               for _o, _d, pos in drones.attack_drones(enemy) if not (_walker_kind(_d) or _escort_fought(_d)))


def _drone_cover_over(bot: dict, now: float) -> None:
    """Nov 7, a player's report.
    A bot hiding from a drone looks every DRONE_EVADE_LOOK; once no enemy
    attack drone is near (shot down, its time up, flown off) it comes out at
    once, back to the point or the fight."""
    if not bot.get("evading") or bot.get("cover_until", 0.0) <= now or now < bot.get("evade_look", 0.0):
        return
    bot["evade_look"] = now + DRONE_EVADE_LOOK
    try:
        near = _drone_still_near(bot)
    except Exception:
        near = True
    if not near:
        bot["cover_until"] = now
        bot["path"] = []
        bot.pop("evading", None)
        bot["evade_ready"] = now


def _evade_drone(bot: dict, now: float) -> bool:
    """An enemy attack drone in sight (or one that just hit it): off to cover
    from it (sets the route and how long it stays)."""
    if not _STATE.get("evade_drones", True) or bot.get("hp", 0) <= 0:
        return False
    hit = bot.get("drone_hit")
    fresh_hit = hit is not None and now - hit[1] <= DRONE_EVADE_HIT_SECONDS
    if now < bot.get("evade_ready", 0.0) or (now < bot.get("evade_look", 0.0) and not fresh_hit):
        return False
    bot["evade_look"] = now + DRONE_EVADE_LOOK
    try:
        pos = _drone_threat(bot, now)
    except Exception:
        return False
    if pos is None:
        return False
    bot["evade_ready"] = now + DRONE_EVADE_COOLDOWN
    bot.pop("drone_hit", None)
    route = _leash(bot, _cover_route(bot, pos, DRONE_EVADE_RADIUS, DRONE_EVADE_HOPS, DRONE_EVADE_CANDIDATES,
                                     safe=_splash_test(bot, pos, now), safe_tries=DRONE_SPLASH_TRIES))
    if not route:
        return False
    import random
    nodes = _NAV.get("nodes") or []
    pts = [bot["pos"]] + [nodes[i] for i in route]
    run = sum(math.hypot(b[0] - a[0], b[2] - a[2]) for a, b in zip(pts, pts[1:]))
    bot["path"] = route
    bot["cover_until"] = now + run / BOT_SPRINT_SPEED + random.uniform(*DRONE_EVADE_HOLD)
    bot["evade_ready"] = bot["cover_until"]
    bot["evading"] = True
    return True


def _take_cover(bot: dict, now: float) -> bool:
    """Hurt and just hit: off to cover (sets its route and how long it
    stays). Decided at most once every COVER_COOLDOWN."""
    import random
    if not _STATE.get("bot_hurt_cover", False):
        return False                   # hurt bots fight on (a player, Nov 12)
    t = bot.get("threat")
    if (t is None or now - t[1] > 0.8 or bot.get("hp", 0) >= COVER_HP or bot.get("hp", 0) <= 0
            or now < bot.get("cover_ready", 0.0)):
        return False
    bot["cover_ready"] = now + COVER_COOLDOWN
    if random.random() >= COVER_CHANCE:
        return False
    src = _PLAYERS.get(t[0]) or _STATE["bots"].get(t[0])
    if not src or src.get("pos") is None:
        return False
    route = _leash(bot, _cover_route(bot, src["pos"]))
    if not route:
        return False
    nodes = _NAV.get("nodes") or []
    pts = [bot["pos"]] + [nodes[i] for i in route]
    run = sum(math.hypot(b[0] - a[0], b[2] - a[2]) for a, b in zip(pts, pts[1:]))
    bot["path"] = route
    bot["cover_until"] = now + run / BOT_SPRINT_SPEED + random.uniform(*COVER_HOLD)
    bot["yaw"] = _yaw_to(bot["pos"], src["pos"])
    return True


# Bots spread out and flank (Nov 26, Mart TDM).
# - A bot seeing an enemy FLANK_AFTER teammates are already fighting doesn't stop beside them: it keeps moving
#   to a flank spot (_flank_goal) while it fights.
# - A bot heading for an enemy (hunting) whose teammates already head for the same spot goes to a flank spot of it
#   instead, so a team spreads over different routes.
# "bot_flanking": false = as before.
FLANK_AFTER = 2                 # teammates already on that enemy
FLANK_RANGE = (700.0, 2000.0)   # cm from the enemy
FLANK_ANGLE = 55.0              # degrees off the way the teammates come from, at least
FLANK_APART = 500.0             # cm from teammates' spots and route ends
FLANK_SAME_GOAL = 800.0         # cm: route ends this close count as "the same spot"


def _flank_on() -> bool:
    return bool(_STATE.get("bot_flanking", True))


def _mates(bot: dict) -> list:
    return [b for b in _STATE.get("bots", {}).values()
            if b is not bot and b.get("team") == bot.get("team") and b.get("hp", 0) > 0 and b.get("pos") is not None
            and not _STATE.get("ffa")]


def _route_end(b: dict):
    nodes = _NAV.get("nodes") or []
    path = b.get("path") or []
    if path and 0 <= path[-1] < len(nodes):
        return nodes[path[-1]]
    return None


def _flank_goal(bot: dict, tpos, mates=None, random=None) -> int | None:
    """A nav node FLANK_RANGE from tpos, at least FLANK_ANGLE off the side the teammates come at it from, and
    FLANK_APART from where they are or are going; the nearest such to the bot, or None."""
    if random is None:
        import random
    nodes = _NAV.get("nodes") or []
    if not nodes or tpos is None:
        return None
    mates = _mates(bot) if mates is None else mates
    spots = [m["pos"] for m in mates] + [e for e in (_route_end(m) for m in mates) if e is not None]
    if spots:
        ax = sum(p[0] for p in spots) / len(spots) - tpos[0]
        az = sum(p[2] for p in spots) / len(spots) - tpos[2]
    else:
        ax, az = bot["pos"][0] - tpos[0], bot["pos"][2] - tpos[2]
    base = math.atan2(az, ax)
    best = []
    for i, n in enumerate(nodes):
        d = math.hypot(n[0] - tpos[0], n[2] - tpos[2])
        if not FLANK_RANGE[0] <= d <= FLANK_RANGE[1] or abs(n[1] - tpos[1]) > 400:
            continue
        diff = abs((math.atan2(n[2] - tpos[2], n[0] - tpos[0]) - base + math.pi) % (2 * math.pi) - math.pi)
        if math.degrees(diff) < FLANK_ANGLE:
            continue
        if any(math.hypot(n[0] - p[0], n[2] - p[2]) < FLANK_APART for p in spots):
            continue
        best.append((math.hypot(n[0] - bot["pos"][0], n[2] - bot["pos"][2]), i))
    if not best:
        return None
    best.sort()
    return random.choice(best[:3])[1]


def _flank_route(bot: dict, tpos) -> list[int]:
    here = _start_node(bot.get("pos"))
    goal = _flank_goal(bot, tpos)
    if here is None or goal is None:
        return []
    return _from_here(bot["pos"], _route(here, goal, bot))


def _fight_route(bot: dict, tpos) -> list[int]:
    """A short route for a bot that keeps fighting: to a node near itself,
    preferring ones that don't take it further from the enemy."""
    import random
    nodes = _NAV.get("nodes") or []
    here = _start_node(bot.get("pos"))
    if here is None:
        return []
    x, _y, z = bot["pos"]
    d0 = math.hypot(tpos[0] - x, tpos[2] - z)
    obj = _objective_for(bot)[0]
    if (obj is not None and _STATE.get("objective_fights", True)
            and math.hypot(obj[0] - x, obj[2] - z) <= OBJECTIVE_FIGHT_REACH
            and random.random() < OBJECTIVE_FIGHT_BIAS):
        # near the point, it fights for the point: onto it (or, a Front
        # Line defender past the one that stands on it, into its ring)
        ring = _guard_ring(bot, obj, nodes)
        if ring:
            spots = [i for i in ring if math.hypot(nodes[i][0] - x, nodes[i][2] - z) <= FIGHT_MOVE_RADIUS]
        else:
            spots = _zone_nodes(obj, nodes, OBJECTIVE_RADIUS)
        spots = [i for i in spots if i != here]
        if spots:
            route = _from_here(bot["pos"], _route(here, random.choice(spots), bot))
            if route:
                return route
    same_floor = _STATE.get("fight_same_floor", True)
    near = [i for i, n in enumerate(nodes) if i != here
            and math.hypot(n[0] - x, n[2] - z) <= FIGHT_MOVE_RADIUS
            and math.hypot(tpos[0] - n[0], tpos[2] - n[2]) <= d0 + 200
            and (not same_floor or abs(n[1] - _y) <= FIGHT_MOVE_RISE)]
    if not near:
        return []
    if not same_floor:
        return _from_here(bot["pos"], _route(here, random.choice(near), bot))
    # none that goes by a ladder (see FIGHT_MOVE_RISE)
    random.shuffle(near)
    for i in near[:FIGHT_ROUTE_TRIES]:
        route = _from_here(bot["pos"], _route(here, i, bot))
        if route and not _route_climbs(bot["pos"], route, nodes):
            return route
    return []


def _route_climbs(pos, route, nodes) -> bool:
    """A route with a ladder leg in it (up or down: _ladder_col)."""
    x, y, z = pos
    for i in route:
        tx, ty, tz = nodes[i]
        if abs(ty - y) > LADDER_RISE and math.hypot(tx - x, tz - z) <= LADDER_XZ \
                and _ladder_col(x, z, tx, tz, min(y, ty), max(y, ty)) is not None:
            return True
        x, y, z = tx, ty, tz
    return False


def _trigger(ent: int, bot: dict, on: bool, now: float, out: list) -> None:
    if not extra("trigger") or bool(bot.get("trigger")) == on:
        return
    bot["trigger"] = on
    if on:
        bot.pop("idle_at", None)
        bot.pop("release_at", None)
        out.append(b"\xf3" + struct.pack("<IBB", ent, 0x03, 0))
        out.append(b"\xf0" + struct.pack("<IBI", ent, 1, 0))
    else:
        bot.pop("release_at", None)
        bot["idle_at"] = now + IDLE_AFTER
        bot["let_go_at"] = now
        out.append(b"\xf0" + struct.pack("<IBI", ent, 0, 0))


def stand_down() -> list[bytes]:
    """The match (or a Search and Destroy round) is over: every bot lets go
    of its trigger and drops its target. combat_tick stops at the end of a
    match, so a bot firing at that moment kept its trigger held, and every
    game showed it shooting (and running on its last state) through the end
    screen (Oct 27, the owner). Returns the messages for everyone (empty once all are idle)."""
    now = time.monotonic()
    out: list = []
    with _STATE["lock"]:
        for ent, bot in _STATE["bots"].items():
            if bot.get("trigger"):
                _trigger(ent, bot, False, now, out)
            elif bot.get("hp", 0) > 0:
                _trigger_tick(ent, bot, now, out)     # the idle stance a moment later
            bot["target"] = None
            bot["push"] = False
            bot["aim_yaw"] = None
            bot["pitch_deg"] = 0.0
            bot["moving"] = False
            bot.pop("cover_until", None)
            bot.pop("knife", None)          # a swing under way lands on nobody
            if bot.get("throwing"):
                _throw_stop(ent, bot, now, out)      # and a grenade in its hand stays there
            _snow_stop(ent, bot, now, out)
    return out


def _trigger_tick(ent: int, bot: dict, now: float, out: list) -> None:
    """Release the trigger after a burst, and go idle a little later."""
    if bot.get("trigger") and now >= bot.get("release_at", float("inf")):
        _trigger(ent, bot, False, now, out)
        if bot.get("reload_done") is not None:
            bot.pop("idle_at", None)          # idle comes when the reload is done
    elif not bot.get("trigger") and now >= bot.get("idle_at", float("inf")):
        bot.pop("idle_at", None)
        if bot.get("reload_done") is None and not bot.get("acting"):
            out.append(b"\xf3" + struct.pack("<IBB", ent, 0x48, 0))


# Every BOT_SAMPLE_SECONDS during a match, one line per match with every
# bot's state goes to bot_samples.log (Oct 23; nothing in the logs said what they were doing).
BOT_SAMPLE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bot_samples.log")
BOT_SAMPLE_SECONDS = 10.0
BOT_SAMPLE_MAX_BYTES = 20_000_000


# The bot check (Nov 26, the owner, a player: a bot shooting from the open air on
# Rust). Every bot sample, each living bot is checked against the map's 3D sight grid and its last
# minute: one "bot_air" line (login_flow, "log_bot_audit") the first time in a match a bot stands more
# than AUDIT_AIR_CM over the grid's floor in a 2 m cell (not on a ladder), one "bot_stuck" line when a
# bot has been within AUDIT_STUCK_CM of one spot for AUDIT_STUCK_S without a target in sight at the end.
# At most AUDIT_LOGGED of each a match. Read across servers with botaudit (air / stuck / jumps).
AUDIT_AIR_CM = 200.0
# Nov 29 (the first 30 h of it on one server: 34 bot_air lines, all but a few not in the air at all): the floor is
# looked for from AUDIT_FEET_CM over the bot's feet (on Dam and Cruise bots stand 15-20 cm into the grid's
# top voxels, 12.5 cm each, and the look down started under the floor they were on); the moving parts'
# floors count (hazards.blockers through movers_hook: Oceanfront's ship, Tower's centre, Ironwork's
# press, Cruise's bar, a box's top); a bot riding a lift ("elev"), falling ("fall_t", on its way down) or within AUDIT_MOVING_CM of a path
# point whose height follows a moving part (nav_heights_hook: the press bed, Dam's lifts) isn't checked.
AUDIT_FEET_CM = 50.0
AUDIT_MOVING_CM = 150.0
AUDIT_STUCK_CM = 100.0
AUDIT_STUCK_S = 60.0
AUDIT_LOGGED = 20


def _audit_floor(grid, movers, x: float, y: float, z: float):
    """The highest floor under a bot at (x, y, z) (feet), from the map's grid (within 40 cm across) and the
    moving parts now; None if there is none."""
    top = y + AUDIT_FEET_CM
    fs = [grid.floor_below(x + dx, top, z + dz, 3000.0)
          for dx in (-40.0, 0.0, 40.0) for dz in (-40.0, 0.0, 40.0)]
    for m in movers:
        f = None
        try:
            if hasattr(m, "floor_below"):
                f = m.floor_below(x, top, z, 3000.0)
            elif isinstance(m, (tuple, list)) and len(m) == 6:
                x0, x1, _y0, y1, z0, z1 = (float(v) for v in m)
                if x0 - 40.0 <= x <= x1 + 40.0 and z0 - 40.0 <= z <= z1 + 40.0 and y1 <= top:
                    f = y1
        except Exception:                    # noqa: BLE001  (a mover that can't say: leave it out)
            f = None
        fs.append(f)
    fs = [f for f in fs if f is not None]
    return max(fs) if fs else None


def _audit_moving_points() -> list:
    """Path points whose height follows a moving part now (nav_heights_hook), as [x, y, z]."""
    hook = _STATE.get("nav_heights_hook")
    nodes = _NAV.get("nodes")
    if hook is None or not nodes:
        return []
    try:
        want = hook() or {}
    except Exception:                        # noqa: BLE001
        return []
    return [[nodes[i][0], float(y), nodes[i][2]] for i, y in want.items() if 0 <= i < len(nodes)]


# (Dec 18: Island, 7 of 7 bot_air reports in 56 bots-only runs were bots in or stepping
# into the lift's car standing at its top stop, (1158-1270, 1000, -515), 686 cm "up": the car is no floor the audit
# knew of, neither a moving part's box nor a path point following one.) "bot_audit_lift_cars" (default off): each
# elevator's car counts as a moving point at both stops, at the car's height now (still: its stop's; riding: the ride's).
def _audit_lift_points(now: float) -> list:
    hook = _STATE.get("elevator_state_hook")
    nodes = _NAV.get("nodes")
    if hook is None or not nodes:
        return []
    out = []
    for cfg in _STATE.get("elevators") or ():
        if cfg.get("car") or max(cfg["b"], cfg["t"]) >= len(nodes):
            continue                         # a cable car or gondola: _ride_car, not a shaft
        try:
            st = hook(cfg)
        except Exception:                    # noqa: BLE001
            st = None
        if st is None:
            continue
        if st.get("moving") and st.get("dir") in ("up", "down") and st.get("t0") is not None:
            try:
                y = _ride_y(cfg, st["dir"], st["t0"], now, nodes)
            except Exception:                # noqa: BLE001  (no ride times: where it is going)
                y = nodes[cfg["t"] if st["dir"] == "up" else cfg["b"]][1]
        else:
            y = nodes[cfg["t"] if st.get("level") == "top" else cfg["b"]][1]
        for stop in (cfg["b"], cfg["t"]):
            out.append([nodes[stop][0], float(y), nodes[stop][2]])
    return out


def _audit_bots(now: float) -> None:
    """Call with _STATE["lock"] held (from _sample_bots)."""
    hook = _STATE.get("audit_log_hook")
    a = _STATE.get("audit")
    if hook is None or a is None:
        return
    if _STATE.get("paused") or _STATE.get("finished"):
        a["stuck"].clear()                 # (nobody moves then)
        return
    grid = _STATE.get("sight3d")
    alive = set()
    movers = moving = None
    for ent, b in _STATE["bots"].items():
        pos = b.get("pos")
        if pos is None or b.get("hp", 0) <= 0 or b.get("statue") or b.get("knocked"):
            a["stuck"].pop(ent, None)
            continue
        alive.add(ent)
        x, y, z = pos
        if (grid is not None and a["air_n"] < AUDIT_LOGGED and not b.get("climb") and not b.get("elev")
                and b.get("fall_t") is None and b.get("falling") is None):
            cell = (int(x // 200), int(y // 200), int(z // 200))
            if cell not in a["air"]:
                if movers is None:
                    movers, moving = _movers(), _audit_moving_points()
                    if _STATE.get("audit_lift_cars") and _STATE.get("elevators"):
                        moving = moving + _audit_lift_points(now)
                # (the nearest floor within 40 cm across: a bot at a walkway's edge is on it)
                f = _audit_floor(grid, movers, x, y, z)
                gap = None if f is None else y - f
                if gap is not None and gap > AUDIT_AIR_CM and any(
                        abs(p[1] - y) <= 60.0 and math.hypot(p[0] - x, p[2] - z) <= AUDIT_MOVING_CM
                        for p in moving):
                    gap = None
                if gap is not None and gap > AUDIT_AIR_CM:
                    a["air"].add(cell)
                    a["air_n"] += 1
                    hook(what="air", bot=int(ent), pos=[round(v) for v in pos], gap=round(gap),
                         moving=bool(b.get("moving")), path=len(b.get("path") or ()),
                         flags=[k for k in JUMP_FLAG_KEYS if k != "dead_since" and b.get(k) is not None and b.get(k) is not False])
        r = a["stuck"].get(ent)
        if r is None or max(abs(p - q) for p, q in zip(r["pos"], pos)) > AUDIT_STUCK_CM:
            a["stuck"][ent] = {"pos": list(pos), "t": now, "logged": False}
            continue
        if (not r["logged"] and now - r["t"] >= AUDIT_STUCK_S and b.get("target") is None
                and a["stuck_n"] < AUDIT_LOGGED):
            r["logged"] = True
            a["stuck_n"] += 1
            hook(what="stuck", bot=int(ent), pos=[round(v) for v in pos], secs=round(now - r["t"]),
                 moving=bool(b.get("moving")), path=len(b.get("path") or ()),
                 walk=_walkable(x, z),
                 flags=[k for k in JUMP_FLAG_KEYS if k != "dead_since" and b.get(k) is not None and b.get(k) is not False])
    for ent in [e for e in a["stuck"] if e not in alive]:
        a["stuck"].pop(ent, None)


def _sample_bots(now: float) -> None:
    if now - _STATE.get("sample_t", 0.0) < BOT_SAMPLE_SECONDS:
        return
    _STATE["sample_t"] = now
    rows = []
    with _STATE["lock"]:
        live_at = _STATE.get("live_at")
        for ent, b in _STATE["bots"].items():
            pos = b.get("pos")
            rows.append({
                "e": ent, "hp": round(b.get("hp", 0)), "team": b.get("team"),
                "pos": [int(v) for v in pos] if pos is not None else None,
                "walk": _walkable(pos[0], pos[2]) if pos is not None else None,
                "tgt": b.get("target"), "path": len(b.get("path") or []),
                "mv": bool(b.get("moving")), "push": bool(b.get("push")),
                "shot": round(now - b["shot_t"], 1) if b.get("shot_t") else None,
                "seen": round(now - b["seen_t"], 1) if b.get("seen_t") else None,
                "trig": bool(b.get("trigger")), "prot": bool(_protected(b)),
                "dead": round(now - b["dead_since"], 1) if b.get("hp", 0) <= 0 and b.get("dead_since") else None,
            })
        players = [{"e": e, "hp": p.get("hp"), "dead": bool(p.get("dead")), "team": p.get("team"),
                    "pos": [int(v) for v in p["pos"]] if p.get("pos") is not None else None}
                   for e, p in _PLAYERS.items()]
        try:
            _audit_bots(now)
        except Exception:
            pass
        line = {"t": round(time.time(), 1), "since_live": round(now - live_at, 1) if live_at else None,
                "paused": bool(_STATE.get("paused")), "finished": bool(_STATE.get("finished")),
                "map": _STATE.get("map_name"), "bots": rows, "players": players}
    try:
        if os.path.exists(BOT_SAMPLE_PATH) and os.path.getsize(BOT_SAMPLE_PATH) > BOT_SAMPLE_MAX_BYTES:
            os.replace(BOT_SAMPLE_PATH, BOT_SAMPLE_PATH[:-4] + ".old.log")   # *.log survive deploys
        with open(BOT_SAMPLE_PATH, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(line, separators=(",", ":")) + "\n")
    except OSError:
        pass


# The bots' fire tally (Dec 18, a tester's PC test: Rocketman on Mart and Snowball on Dam stayed 0-0 for 1.5-2 minutes;
# the match logs have no line for a bot's shot, so whether the bots could score with those weapons couldn't be read
# from them). Per weapon since the match began: shots, hits (rolled on the target), blast_hurt (a bot's launcher round
# hurting anyone), kills by bots, and cm (the summed shot distances, for the mean). Every FIRE_STATS_EVERY seconds of a
# match with shots, _STATE["fire_stats_hook"] gets a copy (login_flow: the "bot_fire_stats" line, match setting
# "log_bot_fire_stats", on).
FIRE_STATS_EVERY = 60.0
_FIRE: dict = _STATE.setdefault("fire_stats", {})


def fire_note(weapon, key: str, n: int = 1) -> None:
    try:
        w = _FIRE.setdefault(int(weapon), {})
        w[key] = w.get(key, 0) + int(n)
    except (TypeError, ValueError):
        pass


def _fire_stats_due(now: float) -> None:
    hook = _STATE.get("fire_stats_hook")
    if hook is None or not _FIRE:
        return
    last = _STATE.get("fire_stats_at")
    if last is None:
        _STATE["fire_stats_at"] = now
        return
    if now - last < FIRE_STATS_EVERY:
        return
    _STATE["fire_stats_at"] = now
    try:
        hook({w: dict(v) for w, v in _FIRE.items()})
    except Exception:
        pass


def combat_tick(udp_out, tcp_out, respawn) -> None:
    """Run the bots' shooting. udp_out(list of inner messages) sends to the
    players over UDP, tcp_out(list) over TCP, respawn(entity) brings a dead
    player back."""
    try:
        _fire_stats_due(time.monotonic())
    except Exception:
        pass
    try:
        if _STATE.get("bots") and _STATE.get("live_at") is not None:
            _sample_bots(time.monotonic())
    except Exception:
        pass
    if _STATE.get("finished") or _STATE.get("paused"):
        try:
            tcp_out(stand_down())
        except Exception:
            pass
        return
    if not BOTS_SHOOT or not is_live():
        return
    import random
    now = time.monotonic()
    shots, tcp = [], []
    drone_hits: list = []      # (bot, drone object, gun, from): hits on placed drones
    lines: list = []           # (bot, eyes, where the bullet goes, gun) for the windows
    kill_lines: list = []      # bot, player, eyes, aim spot, part, gun: "kill_hook" (Nov 9)
    mode_diff = _combat_diff()
    lock = _STATE["lock"]
    _snow_land(now, tcp, tcp_out, respawn)
    with lock:
        bots_now = list(_STATE["bots"].items())
    whole = not _STATE.get("lock_per_bot", True)    # (_lock_one_bot_at_a_time below)
    if whole:
        lock.acquire()
    try:
        for i_bot, (ent, bot) in enumerate(bots_now):
            if i_bot and not whole and HIT_WAITERS:
                _let_hits_in()
            with lock, _turn("fight", bot):
                if _STATE["bots"].get(ent) is not bot:
                    continue
                if bot.get("knocked") and bot["hp"] > 0:
                    _trigger(ent, bot, False, now, tcp)       # knocked down (knock_bot): no shooting
                    bot["target"] = None
                    bot["push"] = False
                    bot["aim_yaw"] = None
                    bot.pop("knife", None)
                    _throw_stop(ent, bot, now, tcp)
                    _snow_stop(ent, bot, now, tcp)
                    continue
                if bot["hp"] <= 0 or bot.get("pos") is None:
                    if bot.get("trigger") and _STATE.get("bot_trigger_stops", True):
                        _trigger(ent, bot, False, now, tcp)       # died firing (LADDER_LET_GO's note)
                    bot["trigger"] = False
                    bot.pop("idle_at", None)
                    bot.pop("reload_done", None)
                    bot.pop("knife", None)
                    bot.pop("throwing", None)                 # dead with it in its hand: not thrown
                    bot.pop("switch_subs", None)              # nor a gun drawn in its next life
                    bot.pop("snow", None)
                    continue
                if bot.get("unannounced") is not None:
                    if now - bot["unannounced"] < NPC_HOLD_CAP_S:
                        bot["target"] = None          # not in the players' games yet: no fight
                        continue
                    bot.pop("unannounced", None)
                if bot.get("statue") or bot.get("pacifist"):
                    # a robot brought by !robots to be looked at (Nov 21);
                    # a pacifist (Takeover's Drop Bot) walks about and never fights
                    if bot.get("trigger"):
                        _trigger(ent, bot, False, now, tcp)
                    bot["target"] = None
                    bot["push"] = False
                    bot["aim_yaw"] = None
                    continue
                # each bot fights with its own class's gun (bot_profile)
                wp = bot_profile(bot, ent)
                bot["scoped_gun"] = bool(wp.get("scope"))
                snow = _STATE.get("bot_snowball_throw") is True and int(wp["weapon"]) == SNOWBALL_GUN
                if snow or bot.get("snowballer"):
                    bot["snowballer"] = snow                # (aim_state: nobody aims a snowball)
                diff = mode_diff if wp is _profile() else _combat_diff(wp)
                _trigger_tick(ent, bot, now, tcp)
                _switch_tick(ent, bot, now, tcp)          # a switch's draw, timed (bot_switch_draw)
                _reload_tick(ent, bot, now, tcp)
                _knife_tick(ent, bot, now, tcp, tcp_out, respawn)
                if _throw_tick(ent, bot, now, tcp):
                    continue                              # a grenade in its hands (bot_throw_hands)
                _snow_tick(ent, bot, now, tcp, tcp_out)
                if bot.pop("ladder_off", False) and _STATE.get("ladder_gun_back", True):
                    # off the ladder: its gun back in its hands. The game puts a
                    # climber's gun away, and a player's own game draws it again
                    # as they step off (official, Dam: ChangeWeapon 85 <slot> and
                    # ChangeSubAction f3 13 / 14 / 48 within 1.5 s of the last
                    # climbing state). Bots sent nothing, so the gun stayed gone
                    # (Nov 5)
                    tcp.extend(_gun_in_hand(ent, bot, now))
                if bot.get("acting"):
                    # (Nov 21, a player's report: an enemy in its view, or
                    # one shooting at it, ends the plant or defuse and it fights;
                    # snd.py sees the bomb out of its hands and cancels the
                    # plant / defuse. "bots_act_break_on_enemy", a trial.)
                    seen = (_targets(bot, now, diff["sight"])
                            if _STATE.get("act_break_on_enemy") and now < bot.get("acting_until", 0.0) else None)
                    if seen and carrier_keeps_going(bot, seen[2]):
                        seen = None              # a far enemy doesn't stop the carrier's plant
                    if now < bot.get("acting_until", 0.0) and not (seen and seen[0] in ("player", "bot")):
                        # planting or defusing the bomb: the bomb in its hands,
                        # no shooting until it's done (a player can't either)
                        _trigger(ent, bot, False, now, tcp)
                        bot["target"] = None
                        bot["push"] = False
                        bot["aim_yaw"] = None
                        continue
                    if seen:
                        bot["act_broken_at"] = now
                    tcp.extend(bomb_out_of_hand(ent))     # given up, the round ended, or an enemy in front
                if bot.get("stunned_until", 0.0) > now:
                    # shocked by a taser: no shooting until it wears off
                    _trigger(ent, bot, False, now, tcp)
                    bot["target"] = None
                    bot["push"] = False
                    continue
                _drone_cover_over(bot, now)
                if bot.get("flag_run"):
                    bot["cover_until"] = 0.0          # a flag carrier runs home (ctf._carrier_focus)
                elif bot.get("cover_until", 0.0) > now or _evade_drone(bot, now) or _take_cover(bot, now):
                    # running to cover or in it: no shooting until it comes out
                    _trigger(ent, bot, False, now, tcp)
                    bot["target"] = None
                    bot["push"] = False
                    bot["aim_yaw"] = None
                    bot["pitch_deg"] = 0.0
                    continue
                if bot.get("climb") or now - bot.get("ladder_hold", -1e9) < LADDER_LET_GO:
                    if not bot.get("climb"):
                        bot["target"] = None              # at the foot, about to climb: no new fight
                    # on a ladder: hands on the rungs (official: 20 shots on a
                    # ladder in 473k), so no shooting and no fight until it's off
                    _trigger(ent, bot, False, now, tcp)
                    bot["push"] = False
                    bot["aim_yaw"] = None
                    continue
                found = _targets(bot, now, diff["sight"])
                prev_target = bot.get("target")
                bot["target"] = found[1] if found else None
                _secondary_back(ent, bot, now, tcp)          # the primary again once it's quiet
                if found is None:
                    _trigger(ent, bot, False, now, tcp)
                    bot["push"] = False
                    bot["aim_yaw"] = None
                    t = bot.get("threat")
                    bot["pitch_deg"] = 0.0
                    held = bot.get("held")
                    if (_STATE.get("bot_target_hold") and prev_target is not None and bot.get("last_seen") is not None
                            and now - bot.get("seen_t", 0.0) < TARGET_HOLD_SECONDS
                            and not (bot.get("melee_skip") and _melee_skipped(bot, prev_target, float("inf"), now))):
                        held = bot["held"] = (prev_target, bot.get("seen_t", now), list(bot["last_seen"][0]))
                    if _STATE.get("bot_target_hold") and held is not None and now - held[1] < TARGET_HOLD_SECONDS:
                        # just lost sight of the one it was fighting (ducked behind a box, a peek): it keeps
                        # watching where they were, and takes them on again at once when they show (bot_target_hold)
                        bot["yaw"] = _yaw_to(bot["pos"], held[2])
                        continue
                    bot.pop("held", None)
                    if t is not None and now - t[1] < THREAT_SECONDS:
                        # shot by someone it can't see: turn towards them
                        src = _PLAYERS.get(t[0]) or _STATE["bots"].get(t[0])
                        if src and src.get("pos") is not None:
                            bot["yaw"] = _yaw_to(bot["pos"], src["pos"])
                    elif bot.get("heard") is not None and 0 <= now - bot["heard"][1] < HEAR_LOOK_S:
                        bot["yaw"] = _yaw_to(bot["pos"], bot["heard"][0])      # a shot nearby (bot_hears_shots)
                    continue
                kind, target, tpos = found
                run = bool(bot.get("flag_run")) or carrier_keeps_going(bot, tpos)   # on along its route, firing
                # Aiming at someone ends a bot's spawn protection (ours: a
                # player's ended officially when they fired, pressed the trigger
                # or threw, ChangeSubAction 0x17, not on aiming alone; see
                # login_flow PROTECTION_ENDING_SUBACTIONS). A bot's ended only when
                # it fired, so one running at you just after its respawn took
                # every hit for nothing for up to 3 s and then died late (Oct 28).
                tcp.extend(end_protection(ent))
                bot["seen_t"] = now
                bot["last_seen"] = (list(tpos), now)
                held = bot.pop("held", None)
                if (target != prev_target and _STATE.get("bot_target_hold") and held is not None and held[0] == target
                        and now - held[1] < TARGET_HOLD_SECONDS):
                    prev_target = target              # the one it was watching for: no new reaction time
                    if wp.get("scope") and _STATE.get("sniper_rescope"):
                        # (Dec 8)
                        # a scoped gun still needs its sights back on someone who stepped out and back in: the
                        # held target skipped the whole reaction, so a peek was shot at once
                        lo, hi = _STATE["sniper_rescope"]
                        bot["next_shot"] = max(bot.get("next_shot", 0), now + random.uniform(lo, hi))
                if target != prev_target:
                    # first sight of this enemy: react before shooting
                    scope = random.uniform(*wp["scope"]) if wp.get("scope") else 0.0
                    bot["next_shot"] = max(bot.get("next_shot", 0), now + random.uniform(*diff["reaction"]) + scope)
                    bot["burst_left"] = 0
                    if bot.get("trigger") and _STATE.get("bot_trigger_stops", True):
                        _trigger(ent, bot, False, now, tcp)       # in mid-burst: no fire while it reacts
                    bot["engaged"] = now + random.uniform(*FIGHT_STAND_SECONDS)
                    bot["push"] = run                 # a flag carrier (or the bomb carrier, far enemy) doesn't stop
                    bot.pop("flanking", None)
                    if (_flank_on() and not bot.get("flag_run") and not bot.get("focus") and not bot.get("on_point")
                            and sum(1 for m in _mates(bot) if m.get("target") == target) >= FLANK_AFTER):
                        # teammates already on it: on to its side while fighting, not beside them
                        route = _leash(bot, _flank_route(bot, tpos))
                        if route:
                            bot["path"] = route
                            bot["push"] = True
                            bot["flanking"] = True
                if run:
                    bot["push"] = True        # on along its route home (an empty one: _advance finds it)
                elif not bot.get("push"):
                    bot["path"] = []      # stop and fight; a new route after the fight
                    if now >= bot.get("engaged", now):
                        # Oct 22: bots stood shooting in one spot for 10-20 s
                        # ("stuck"); after a few seconds they move on while firing
                        bot["push"] = True
                if _melee_stands(ent, bot, kind, tpos):
                    bot["push"], bot["path"] = False, []
                elif bot.get("push") and not bot["path"] and not run and not bot.get("on_point"):
                    bot["path"] = _leash(bot, _fight_route(bot, tpos))
                bot["yaw"] = bot["aim_yaw"] = _yaw_to(bot["pos"], tpos)
                bot["pitch_deg"] = _pitch_to(bot["pos"], tpos)
                if bot.get("bomber"):
                    _bomber_go(ent, bot, kind, target, tpos, now, tcp, shots, tcp_out)
                    continue                  # Takeover's suicide bomber: runs in, never shoots
                if _knife_swing(ent, bot, kind, target, tpos, now, tcp):
                    continue                  # the magazine is dry and the enemy is in reach
                if wp.get("melee") or bot.get("melee_only") or room_melee_only(bot):
                    continue                  # Melee, a cyborg: a knife or nothing (a drone: no shot)
                if snow:
                    if _snow_wind(ent, bot, tpos, now, tcp):
                        continue
                elif now < bot.get("next_shot", 0):
                    continue
                left = bot.get("burst_left", 0)
                dist = math.hypot(tpos[0] - bot["pos"][0], tpos[2] - bot["pos"][2])
                if left <= 0 and kind in ("player", "bot") and _bot_grenade(ent, bot, target, tpos, dist, now, tcp_out):
                    continue                  # a frag this time (bot_grenades)
                mods = bot.get("npc_mods") or _easy_mods()
                if mods:
                    diff = _npc_mod_diff(bot, diff, mods, target, dist, now)   # (login_flow npc_modifiers)
                aim = diff.get("aim")
                if left <= 0:
                    bot["rocket_burst"] = bool(bot.get("reaper_rockets") and kind in ("player", "bot")
                                               and random.random() < REAPER_ROCKET_CHANCE)
                    _rmax, _rgap = bot.get("rocket_max"), bot.get("rocket_gap")
                    if bot["rocket_burst"] and _rmax is not None and int(bot.get("rockets_fired", 0)) >= int(_rmax):
                        bot["rocket_burst"] = False      # out of DARTs: the Microgun only from now on
                    if bot["rocket_burst"] and _rgap is not None and now - float(bot.get("rocket_t", -1e9)) < float(_rgap):
                        bot["rocket_burst"] = False      # too soon after its last DART
                    left = random.randint(*(REAPER_ROCKET_COUNT if bot["rocket_burst"] else wp["burst"]))
                    if bot["rocket_burst"] and _rgap is not None:
                        left = 1                          # one DART at a time, _rgap s apart
                    if aim:
                        bot["on_target"] = (random.random() < _burst_on_target_chance(aim, kind, target, now)
                                            * range_factor(dist, diff.get("falloff", diff["sight"])) * wp.get("hit", 1.0))
                if aim and (wp is WEAPON_PROFILES["rifle"] or wp.get("kind") in ("rifle", "dmr")):
                    hit = random.random() < (aim[1] if bot.get("on_target") else aim[2])
                elif _STATE.get("shotgun_human") and is_shotgun(wp.get("weapon")):
                    hit = random.random() < shotgun_lands(dist)
                elif shotgun_pellets_on(wp):
                    reach = float((GUNS.get(int(wp["weapon"])) or {}).get("range_max") or diff.get("falloff", diff["sight"]))
                    hit = random.random() < diff["hit"] * range_factor(dist, reach)
                else:
                    hit = random.random() < diff["hit"] * range_factor(dist, diff.get("falloff", diff["sight"]))
                if hit and bot.get("flinch") is not None and random.random() >= flinch_keeps(bot, dist, now):
                    hit = False              # just hit itself: its aim is off (bot_flinch)
                exposed = _exposure(bot, target, tpos, now) if kind != "drone" else BODY_PART_SET
                if hit and not (exposed & BODY_PART_SET) and random.random() >= HEAD_ONLY_HIT:
                    hit = False              # only a head shows over the cover
                if hit and kind == "player" and target in _PLAYERS:
                    tp = _PLAYERS[target]        # a tally for the net log (login_flow._net_note)
                    tp["bot_hits"] = tp.get("bot_hits", 0) + 1
                dmg, part = _bot_hit(diff, dist, wp, exposed) if hit else (0.0, 2)
                if hit and kind in ("player", "bot") and headshot_only_blocks(int(wp["weapon"]), part):
                    hit, dmg, part = False, 0.0, 2   # Head shot only: into the body, no damage
                    if kind == "player" and target in _PLAYERS:
                        tp = _PLAYERS[target]
                        tp["bot_hits"] = max(0, tp.get("bot_hits", 0) - 1)
                if hit and kind != "drone" and not _hit_line_clear(bot["pos"], tpos,
                                                                  PART_AIM_HEIGHT.get(part, 120) * stance_scale(target)):
                    hit, dmg, part = False, 0.0, 2   # that part is behind cover: the bullet goes into it
                    if kind == "player" and target in _PLAYERS:
                        tp = _PLAYERS[target]
                        tp["bot_hits"] = max(0, tp.get("bot_hits", 0) - 1)
                        tp["hit_blocked"] = tp.get("hit_blocked", 0) + 1
                dart = bool(bot.get("rocket_burst")) and kind in ("player", "bot")
                weapon = REAPER_ROCKET_GUN if dart else int(wp["weapon"])
                rocket = ((weapon in LAUNCHER_ROUNDS or dart) and kind in ("player", "bot")
                          and _STATE.get("bot_launcher_rounds", True))
                if hit or not rocket:
                    if hit:
                        dst = tpos if not (snow and _STATE.get("bot_snowball_impact")) else _snow_lead(bot, target, tpos, now)
                    elif _STATE.get("bot_miss_ring", True):
                        # (Nov 28, spectating a bot in Search and Destroy) a miss landed anywhere in a 3 m
                        # square round the target, often right on the body, and the watching game drew the blood
                        # itself. A miss now passes BOT_MISS_RING_CM off the target's middle, beside the body.
                        # match_settings "bot_miss_ring": false = the square, as before.
                        ang, off = random.uniform(0.0, 2 * math.pi), random.uniform(*BOT_MISS_RING_CM)
                        if shotgun_pellets_on(wp):
                            off += SHOTGUN_MISS_SPREAD * dist     # outside the pellets' spread
                        dst = [tpos[0] + off * math.cos(ang), tpos[1], tpos[2] + off * math.sin(ang)]
                    else:
                        dst = [tpos[0] + random.uniform(-150, 150), tpos[1], tpos[2] + random.uniform(-150, 150)]
                else:
                    # a miss lands well off the target (its blast reaches 2-3 m)
                    ang, off = random.uniform(0.0, 2 * math.pi), random.uniform(*BOT_ROCKET_MISS_CM)
                    dst = [tpos[0] + off * math.cos(ang), tpos[1], tpos[2] + off * math.sin(ang)]
                fire_note(weapon, "shots")                   # (bot_fire_stats)
                fire_note(weapon, "cm", int(dist))
                if hit:
                    fire_note(weapon, "hits")
                _trigger(ent, bot, not dart and not snow, now, tcp)       # (a DART burst: no Microgun fire)
                tcp.extend(end_protection(ent))
                # the bullet goes where it hits: a head over cover, not the chest behind it
                aim_h = (PART_AIM_HEIGHT.get(part, 120) if hit else 120) * stance_scale(target)
                if kind == "drone":
                    aim_h = _drone_aim_height(target)
                if dart:
                    # a DART from its pods: the round alone (no Microgun shot)
                    bot["shot_t"] = now
                    bot["rockets_fired"] = int(bot.get("rockets_fired", 0)) + 1
                    bot["rocket_t"] = now
                    left -= 1
                    bot["burst_left"] = left
                    bot["next_shot"] = now + (random.uniform(*REAPER_ROCKET_GAP) if left > 0 else random.uniform(*wp["pause"]))
                    if rocket:
                        bot_launcher_round(ent, bot["pos"], dst, aim_h, weapon, now, tcp, tcp_out)
                    continue
                if not snow:
                    shots.append(_fire(ent, bot["pos"], dst, aim_h))
                    hear_shot(ent, int(wp["weapon"]), now)
                lines.append((ent, (bot["pos"][0], bot["pos"][1] + EYE_HEIGHT, bot["pos"][2]),
                              (dst[0], dst[1] + aim_h, dst[2]), int(wp["weapon"])))
                if snow or (int(wp["weapon"]) == SNOWBALL_GUN and kind in ("player", "bot")
                            and _STATE.get("bot_snowball_visible", True)):
                    bot_snowball(ent, bot["pos"], dst, aim_h, now, tcp, tcp_out)
                bot["shot_t"] = now
                left -= 1
                mag = bot.get("mag")
                if mag is None:
                    mag = bot_capacity(ent, int(wp["weapon"]))[0] or 30
                mag -= 1
                if mag <= 0:
                    left, mag = _empty_mag(ent, bot, wp, now, tcp)
                else:
                    bot["next_shot"] = now + (_shot_gap(wp) if left > 0 else random.uniform(*wp["pause"]))
                bot["mag"] = mag
                bot["burst_left"] = left
                if snow:
                    _snow_thrown(bot, now)
                if left <= 0:
                    bot["release_at"] = now + TRIGGER_RELEASE_AFTER
                if rocket:
                    # its blast does the damage, where it lands (bot_launcher_round)
                    bot_launcher_round(ent, bot["pos"], dst, aim_h, weapon, now, tcp, tcp_out)
                    continue
                if not hit:
                    continue
                if (kind in ("player", "bot") and int(wp["weapon"]) == SNOWBALL_GUN and _STATE.get("bot_snowball_impact")
                        and (snow or _STATE.get("bot_snowball_visible", True))):
                    _snow_aimed(ent, bot, kind, target, dst, part, now)      # it hurts when it gets there
                    continue
                if kind == "drone":
                    # outside the lock: the hook's drone-down handler takes it
                    drone_hits.append((ent, target, int(wp["weapon"]), list(bot["pos"])))
                    continue
                pellets = (shotgun_hits(diff, dist, wp, exposed, (dmg, part)) if shotgun_pellets_on(wp)
                           else [(dmg, part)])
                if diff.get("dmg_scale") is not None:
                    pellets = [(d_ * diff["dmg_scale"], p_) for d_, p_ in pellets]    # an NPC's gun damage modifier
                for dmg, part in pellets:          # one, or a shotgun's pellets (bot_shotgun_pellets)
                    if kind == "player":
                        p = _PLAYERS[target]
                        if p.get("dead"):
                            break
                        if shield_blocks(target, bot["pos"], part):
                            continue
                        dmg = live_damage(target, ent, dmg)
                        p["hp"] = p.get("hp", PLAYER_HP) - dmg
                        note_damage(target, ent)
                        knocked = knock_player(target, ent, bot_weapon(ent)) if p["hp"] <= 0 else None
                        if SEND_ATTACK_FROM_BOTS:
                            # HP left after the hit, except on the killing hit: a 0
                            # there (before KillPlayer) stops the death screen, so the
                            # lethal hit keeps the damage value as before.
                            tcp.append(_bot_attack(target, ent, bot["pos"], tpos,
                                                   p["hp"] if p["hp"] > 0 else dmg, part))
                        if knocked is not None:
                            tcp.extend(knocked)           # knocked down, not dead
                            break
                        tcp.append(change_hp(target, p["hp"]))
                        if p["hp"] <= 0:
                            p["dead"] = True
                            tcp.extend(kill_msgs(target, ent, bot_weapon(ent)))
                            kill_lines.append((ent, target, lines[-1][1], lines[-1][2], part, int(wp["weapon"])))
                            _add_team_point(bot.get("team", 0), ent)

                            if RESPAWN:
                                _STATE["timers"].append((now + PLAYER_RESPAWN_SECONDS,
                                                         arm_respawn(target, _player_back(target, tcp_out, respawn))))
                    else:
                        other = _STATE["bots"][target]
                        if other["hp"] <= 0:
                            break
                        dmg = live_damage(target, ent, dmg)
                        other["hp"] -= dmg
                        other["threat"] = (ent, now)
                        flinch_bot(other, target, ent, int(wp["weapon"]), part, dist, now)
                        note_damage(target, ent)
                        tcp.append(change_hp(target, other["hp"]))
                        if other["hp"] <= 0:
                            _kill_bot(target, ent, bot_weapon(ent), now, tcp, tcp_out)
    finally:
        if whole:
            lock.release()
    dhook = _STATE.get("drone_shot_hook")
    knifed = _STATE.pop("knife_drone_hits", None)
    if knifed:
        drone_hits.extend(knifed)           # knife-only bots' stabs on drones (_knife_hit)
    for shooter, obj, gun, src in drone_hits if dhook is not None else ():
        try:
            tcp.extend(dhook(shooter, obj, gun, src))
        except Exception:
            pass
    if shots:
        udp_out(shots)
    if tcp:
        tcp_out(tcp)
    khook = _STATE.get("kill_hook")
    if kill_lines and khook is not None:
        try:
            khook(kill_lines)            # outside the lock: where each kill was shot from
        except Exception:
            pass
    hook = _STATE.get("shots_hook")
    if lines and hook is not None:
        # windows the shots went through (login_flow.bot_shot_glass), outside the lock
        try:
            hook(lines)
        except Exception:
            pass
