# SPDX-License-Identifier: AGPL-3.0-only
"""Resource Takeover (mode 23): both teams fight NPC sentinels for the
trinitium they drop; touching one scores a point for your team, the first
team to 80 wins (Quick Match), the clock (10 minutes) or the 12th Metal
Reaper's end goes by score.

From the game's own files (tools/takeover_data.py -> takeover_data.json):
gamemode_take.lua (wave_group_name sg_pvp_takeover, 600 s, respawn 3 s,
score_per_kill 0: kills score nothing), npc_spawn_group.xml sg_pvp_takeover
(48 groups, a rotation of four: zone a, b, c, then e with the Metal Reaper;
each group's NPCs come 15 s (start_delay_sec) after the last group's last
one went down, the first 15 s into the round: check_complete_spawn_first_
time, play time > 14 s), npc_property / npc_modifier / character_info (the
NPCs' characters, weapons and hp: a sentinel 400, a heavy 600, a sniper
300, the Metal Reaper 3,000), drop_pattern.xml (trinitum_small 1,
medium 2, large 6 / 10 / 15 of item 7007, give_type gamescore, value 1,
picked up by touch) and the maps' level files (sz_take_a/b/c/e: where each
group spawns). The Japanese wiki of the time (seesaawiki ironsight
"Resource Takeover") agrees: 1 / 2 / 15 trinitium a sentinel / heavy /
Reaper, gone after 30 s, the next group 15 s after the last one, A -> B ->
C -> Reaper, 12 Reapers end the match, first to 80.

Not built: the suicide bombers (npc_takeover_bomber, AI_suv_bomber: they
walk at you and blow up; left out), the NPCs' own AI (ai_behavior.xml:
ours fight as bots). match_settings "takeover_waves" turns it on (off
unless set).

The HUD (Nov 12, gamemode_take.lua / .trg): the players' games run the
zone markers and the banners themselves from the server's trigger events
(ActTrigger 98, as Front Line's): each NPC spawned at a zone sends s_npc_<z>
(the npc_spawn_group start_trigger) with the zone's hud_take_<z> object
state, its user_data the NPCs alive there (the server half of the trigger,
spawn_zone_on_off, adds 1), and each one down e_npc_<z> (less 1); the game's
spawn_zone_hud_control shows the zone's icon while it is above 0. A group's
last one down sends its group_final_trigger main_t_msg<n>, whose game half
moves the zone marker on (lua_call_set_enable_entity hud_take_*) and shows
banner 28 (27 for the Metal Reaper); 14 s later main_t_msg<n>_2 (on
start_take) shows banner 30 / 29. The first group, 15 s in, comes with
ck_complete_spawn_first_trg (banner 30). The round starts with start_take's
state carrying the four markers (hud_take_a on, as prepare_round_server),
also sent to late joiners with the zones' counts. match_settings
"takeover_hud": false leaves all of it out.
"""
from __future__ import annotations

import json
import math
import os
import struct

MODE = 23
NPC_TEAM = 3                       # gamemode_common.lua E_TEAM_ID_NPC
FIRST_AFTER_S = 15.0
NEXT_AFTER_S = 15.0                # start_delay_sec of every group
TRINITIUM_S = 30.0
REAPERS_END = 12
WIN = 80
REAPER = "npc_takeover_metalreaper"
BOMBER = "npc_takeover_bomber"
SKIP_PROPS = (BOMBER,)
PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "takeover_data.json")

try:
    with open(PATH, encoding="utf-8") as _fh:
        DATA = json.load(_fh)
except (OSError, ValueError):
    DATA = {}

ITEM = int(DATA.get("item", 7007))
ZONES = ("a", "b", "c", "e")
MSG2_AFTER_S = 14.0                # main_t_msg<n>_1: check_play_time 14000, then _2
TEAM_NONE = 6


def name_key(name: str) -> bytes:
    """A map object's 8-byte id: its name packed (tools/objkeys.py)."""
    v = len(name) << 60
    for i, c in enumerate(name.lower()):
        n = (ord(c) - 97 if "a" <= c <= "z" else 26 + ord(c) - 48 if "0" <= c <= "9" else 36)
        v |= n << (54 - 6 * i)
    return v.to_bytes(8, "little")


HUD_KEYS = {z: name_key(f"hud_take_{z}") for z in ZONES}
START_TAKE_KEY = name_key("start_take")


def reset(on: bool = False, map_id=None, win: int = WIN, first_after_s: float | None = None) -> None:
    """A new round. first_after_s: the first group's wait once the round is
    live (FIRST_AFTER_S; Nov 20, a player's report: match_settings
    "takeover_first_after_s")."""
    S.clear()
    try:
        first = float(first_after_s) if first_after_s is not None else FIRST_AFTER_S
    except (TypeError, ValueError):
        first = FIRST_AFTER_S
    S.update(on=bool(on), map=map_id, win=int(win or WIN), group=-1, next_at=None, alive={},
             score={0: 0, 1: 0}, reapers=0, winner=None, drops={}, hud={z: 0 for z in ZONES},
             marker="a", later=[], first_after=max(1.0, first))


def first_after() -> float:
    return float(S.get("first_after", FIRST_AFTER_S))


try:
    S   # a hot reload keeps the running match's state
except NameError:
    S: dict = {}
    reset()


def active() -> bool:
    return bool(S.get("on"))


def has_map(map_id) -> bool:
    return str(map_id) in (DATA.get("maps") or {})


def zone(map_id, letter: str):
    """{"pos": [x, y, z], "yaw", "half": [x, y, z]} of sz_take_<letter>."""
    return ((DATA.get("maps") or {}).get(str(map_id)) or {}).get("zones", {}).get(letter)


def groups() -> list:
    return DATA.get("groups") or []


# Late-match elites (Nov 15). The wave table already gets
# tougher every rotation of four groups (A, B, C, Reaper): plain, then blue,
# red, gold and holo sentinels, more of them, more bombers. But a rotation
# takes about three minutes, so a 10-minute match rarely got past red. With
# elite_step_s the match clock sets the least rotation too: one more every
# ELITE_STEP_S of play (blue from 2:00, red 4:00, gold 6:00, holo 8:00), the
# next group then the same place (zone, banner) of that rotation.
# match_settings "takeover_elites" (login_flow) and
# "takeover_elite_step_s".
ELITE_STEP_S = 120.0
ROTATION = 4


def due(now: float, live_at, elite_step_s: float | None = None) -> dict | None:
    """The next group when its time has come (the round's first 15 s in,
    then 15 s after the last group's last NPC went down), or None. The
    caller spawns it (spawns()) and notes each NPC (spawned())."""
    if not active() or S.get("winner") is not None:
        return None
    if S["next_at"] is None:
        if S["group"] >= 0 or live_at is None:
            return None
        S["next_at"] = float(live_at) + first_after()
    if now < S["next_at"] or S["alive"]:
        return None
    gs = groups()
    if S["group"] + 1 >= len(gs):
        return None
    nxt = S["group"] + 1
    if elite_step_s and live_at is not None and float(elite_step_s) > 0:
        tier = int(max(0.0, now - float(live_at)) // float(elite_step_s))
        if tier > nxt // ROTATION:
            jump = tier * ROTATION + nxt % ROTATION
            last = (len(gs) - 1) - (len(gs) - 1 - nxt % ROTATION) % ROTATION      # that place's last rotation
            nxt = min(jump, last)
    S["group"] = nxt
    S["next_at"] = None
    return gs[S["group"]]


# Nov 15, a player's report: each bomber row's count times BOMBER_RATE, the fraction
# drawn (1 a group becomes 1 or 2, 1.5 on average). match_settings
# "takeover_bomber_rate" (login_flow passes it).
BOMBER_RATE = 1.5


# Health (Nov 15): plain, blue,
# red, gold, holo, in the order they were given them. The Metal Reaper keeps
# its 3,000. match_settings "takeover_hp": false = the game's own numbers
# (sentinel 400, sniper 300, heavy 600, bomber 100, more for the colours).
HP = {
    "npc_takeover_sentinel": 300.0, "npc_takeover_sentinel_blue": 450.0, "npc_takeover_sentinel_red": 500.0,
    "npc_takeover_sentinel_gold": 550.0, "npc_takeover_sentinel_holo": 600.0,
    "npc_takeover_sr": 200.0, "npc_takeover_sr_blue": 250.0, "npc_takeover_sr_red": 300.0,
    "npc_takeover_sr_gold": 350.0, "npc_takeover_sr_holo": 400.0,
    "npc_takeover_heavy": 500.0, "npc_takeover_heavy_blue": 550.0, "npc_takeover_heavy_red": 600.0,
    "npc_takeover_heavy_gold": 650.0, "npc_takeover_heavy_holo": 700.0,
    "npc_takeover_bomber": 150.0,
    "npc_takeover_dropbot": 400.0,
}


# Health v2 (Nov 21): every colour alike; the Metal Reaper the
# player's Metal Reaper drone's 1,800 (drones.DRONES[14], drone_info carrier_type 14). match_settings
# "takeover_hp_v2" over "takeover_hp".
HP_V2 = {}
for _c in ("", "_blue", "_red", "_gold", "_holo"):
    HP_V2["npc_takeover_sentinel" + _c] = 150.0
    HP_V2["npc_takeover_sr" + _c] = 150.0
    HP_V2["npc_takeover_heavy" + _c] = 300.0
HP_V2.update({"npc_takeover_bomber": 100.0, "npc_takeover_dropbot": 100.0, "npc_takeover_metalreaper": 1800.0})


def hp_table(settings: dict):
    """The health by prop a match uses: HP_V2 with "takeover_hp_v2", HP with "takeover_hp" (default on), else
    None (the wave table's own)."""
    if settings.get("takeover_hp_v2", False):
        return HP_V2
    return HP if settings.get("takeover_hp", True) else None


# The Drop Bot (Nov 21): the game's unused farming bot (character 10044, named npc00033 "Drop
# Bot"), no gun, walks about and never fights (bots "pacifist"), its coin worth 4 (COIN_VALUES). One comes with a
# group with the chance dropbot_rate (match_settings "takeover_dropbots"), never with the
# Metal Reaper's. The game has no wave row for it: its bar is drawn against the character's 100 (game_hp).
DROPBOT = "npc_takeover_dropbot"
DROPBOT_CHAR = 10044
DROPBOT_GAME_HP = 100.0


def spawns(group: dict, bombers: bool = False, bomber_rate: float = BOMBER_RATE, rng=None,
           hp: dict | None = None, dropbot_rate: float = 0.0) -> list[dict]:
    """The group's NPCs one by one: {"prop", "modifier", "hp", "drop" (how
    many trinitium), "gun", "char", "reaper", "bomber"}; the suicide
    bombers only with bombers (match_settings "takeover_bombers": bots._bomber_go). hp: health by prop over the wave
    table's (HP, match_settings "takeover_hp")."""
    out = []
    drops = DATA.get("drops") or {}
    props = DATA.get("props") or {}
    for row in group.get("spawns") or []:
        if row.get("prop") in SKIP_PROPS and not (bombers and row.get("prop") == BOMBER):
            continue
        p = props.get(row.get("prop")) or {}
        count = max(0, int(row.get("count") or 0))
        if row.get("prop") == BOMBER and count:
            import math as _m
            import random as _r
            want = count * max(0.0, float(bomber_rate))
            count = int(_m.floor(want)) + (1 if (rng or _r).random() < want - _m.floor(want) else 0)
        for _ in range(count):
            out.append({"prop": row["prop"], "modifier": row.get("modifier") or "",
                        "hp": float((hp or {}).get(row["prop"]) or row.get("hp") or 100.0),
                        "game_hp": float(row.get("hp") or 100.0),       # the game's bar is drawn against this
                        "drop": int(drops.get(row.get("drop"), 0)),
                        "gun": int(p.get("gun") or 0), "char": p.get("char"),
                        "reaper": row["prop"] == REAPER, "bomber": row["prop"] == BOMBER,
                        "zone": group.get("zone") or "a"})
    if dropbot_rate > 0 and not any(n["reaper"] for n in out):
        import random as _r
        if (rng or _r).random() < float(dropbot_rate):
            out.append({"prop": DROPBOT, "modifier": "", "hp": float((hp or HP).get(DROPBOT) or 400.0),
                        "game_hp": DROPBOT_GAME_HP, "drop": 1, "gun": 0, "char": DROPBOT_CHAR,
                        "reaper": False, "bomber": False, "dropbot": True, "zone": group.get("zone") or "a"})
    return out


# Overlab guns for the sentinels (Nov 14): (gun, skin item) of the six Overlab skins (item_list
# baseindex). match_settings "takeover_overlab": false = the npc_property's
# own gun, as before.
#
# Their parts (Nov 14; their screenshots of the two Variant Scope Overlabs): each gun
# comes with its own attachments, (attach_info index, item) as a player's
# EquipAttachItem would put them in the loadout block, and the heavies
# (any colour) carry the MG3 Nuclear. match_settings "takeover_parts":
# false = the bare guns; "takeover_heavy_loadout": false = the heavies'
# npc_property guns (MG3, PKP, Ultimax, MK46 by colour).
EMP_BULLETS = (105, 3105)
CLEAR_SIGHT_OVERLAB = (11, 30072)
SILENCER_OVERLAB = (15, 32431)
# A player: a report (npc_takeover_sr, any
# colour; "takeover_sniper_loadout": false = their npc_property gun).
SENTINEL_LOADOUTS = (
    (5, 30071, (CLEAR_SIGHT_OVERLAB, SILENCER_OVERLAB, EMP_BULLETS)),       # K2C Overlab
    (21, 30690, ((18, 30691), SILENCER_OVERLAB, EMP_BULLETS)),              # SCAR-H: Rifle Scope Overlab
    (62, 31936, (CLEAR_SIGHT_OVERLAB, SILENCER_OVERLAB, EMP_BULLETS)),      # P90 TR Overlab
)
SNIPER_LOADOUTS = (
    (112, 30100, ((10, 30101), (47, 3038), EMP_BULLETS)),                   # DSR-1: Variant Scope Overlab (the first), Cheek Pad
    (125, 32239, ((10, 32240), EMP_BULLETS)),                               # L96A1: Variant Scope Overlab (the L96's)
    (123, 33090, ((9, 3010), (2, 3036), EMP_BULLETS)),                      # VSS: Thermal Scope, Expanded Magazine +10
)
HEAVY_LOADOUT = (154, 32689, (CLEAR_SIGHT_OVERLAB, (31, 3025), EMP_BULLETS))   # MG3 Nuclear: Modified Rifling


def overlab(npc: dict, choice=None, heavy: bool = False, sniper: bool = False) -> dict:
    """npc with one of the Overlab loadouts in hand if it is a sentinel (any
    colour), a sniper one if it is a sniper and sniper is set, the MG3
    Nuclear one if it is a heavy and heavy is set; others unchanged.
    "parts": the gun's attachments."""
    import random
    prop = str(npc.get("prop") or "")
    if prop.startswith("npc_takeover_sentinel"):
        gun, skin, parts = (choice or random.choice)(SENTINEL_LOADOUTS)
    elif sniper and prop.startswith("npc_takeover_sr"):
        gun, skin, parts = (choice or random.choice)(SNIPER_LOADOUTS)
    elif heavy and prop.startswith("npc_takeover_heavy"):
        gun, skin, parts = HEAVY_LOADOUT
    else:
        return npc
    return dict(npc, gun=gun, skin=skin, parts=[list(p) for p in parts])


# Loadouts by body colour (Nov 21, five groups by
# robot body: the guard and shooter bodies of a colour share a list, its heavy body has one gun). Item ids from the
# game's item_list (gun base index, skin item; attachments (attach_info index, item)). A sentinel draws from its
# group's non-sniper guns, a sniper (npc_takeover_sr) from its sniper guns (cat 2; any light gun where the group has
# none), a robot brought by !robots from all of them; the heavies carry the group's heavy gun. A pistol (Desert Eagle,
# M1911) goes in the sidearm slot and is held (login_flow._npc_costume). match_settings
# "takeover_colour_loadouts" over takeover_overlab's loadouts.
MOD_RIFLING = (31, 3025)
STRAIGHT_PULL = (37, 3031)
EXP_MAG10 = (2, 3036)
PISTOL_MAG = (57, 3039)
PRECISION_BARREL = (30, 3024)
HAIR_TRIGGER = (36, 3030)
BIPOD = (23, 3017)
SNIPER_GUNS = frozenset({112, 123, 125, 110})        # DSR-1, VSS, L96A1, CF-X50 (item_list category 2)
COLOUR_GROUPS = (
    # (light bodies, heavy body, light loadouts, heavy loadout)
    ((10007, 10008), 10009, (                                                    # 1: Overlab
        (5, 30071, (CLEAR_SIGHT_OVERLAB, MOD_RIFLING, EMP_BULLETS)),                # K2C
        (62, 31936, (CLEAR_SIGHT_OVERLAB, MOD_RIFLING, EMP_BULLETS)),               # P90 TR
        (112, 30100, ((10, 30101), STRAIGHT_PULL, EMP_BULLETS)),                    # DSR-1, Variant Scope (the older)
        (125, 32239, ((10, 32240), STRAIGHT_PULL, EMP_BULLETS)),                    # L96A1, Variant Scope (the newer)
        (123, 33090, ((9, 3010), EXP_MAG10, EMP_BULLETS))),                         # VSS, Thermal Scope (default)
     (21, 30690, ((18, 30691), PRECISION_BARREL, EMP_BULLETS))),                    # SCAR-H, Rifle Scope Overlab
    ((10028, 10032), 10036, (                                                    # 2: City
        (11, 30025, ((11, 30121), MOD_RIFLING, EMP_BULLETS)),                       # ARX160, Clear Sight City
        (9, 30026, ((12, 30050), PRECISION_BARREL, EMP_BULLETS)),                   # M4 ACC-M, Detecting Sight City
        (23, 30526, ((8, 30051), HAIR_TRIGGER, EMP_BULLETS)),                       # M39 EMR, ACOG City
        (112, 30028, ((10, 30538), STRAIGHT_PULL, EMP_BULLETS)),                    # DSR-1, Variant Scope City
        (123, 30472, ((9, 30052), EXP_MAG10, EMP_BULLETS))),                        # VSS, Thermal Scope City
     (154, 30027, ((7, 30087), BIPOD, EMP_BULLETS))),                               # MG3, Holographic Scope City
    ((10027, 10031), 10035, (                                                    # 3: Metal Blood
        (10, 31471, ((3, 30172), MOD_RIFLING, EMP_BULLETS)),                        # Honey Badger, Quick Shot Sight MB
        (61, 30187, ((3, 30172), EXP_MAG10, EMP_BULLETS))),                         # MP7A1
     (110, 30059, ((20, 30107), HAIR_TRIGGER, EMP_BULLETS))),                       # CF-X50, POSP Scope MB
    ((10029, 10033), 10037, (                                                    # 4: Black Gold
        (10, 31439, ((5, 31467), MOD_RIFLING, EMP_BULLETS)),                        # Honey Badger, SR3 Black Gold
        (185, 32035, ((21, 23075), PISTOL_MAG, EMP_BULLETS)),                       # Desert Eagle, Scout Scope (gold)
        (180, 31783, ((44, 32824), PISTOL_MAG, EMP_BULLETS))),                      # M1911, ERO
     (2, 31923, ((5, 31467), MOD_RIFLING, EMP_BULLETS))),                           # SG553, SR3 Black Gold
    ((10030, 10034), 10038, (                                                    # 5: ARTIUM
        (9, 30158, ((12, 30159), PRECISION_BARREL, EMP_BULLETS)),                   # M4 ACC-M, Detecting Sight ARTIUM
        (69, 31754, ((12, 30159), MOD_RIFLING, EMP_BULLETS)),                       # MP5 A5
        (112, 32843, ((10, 32844), STRAIGHT_PULL, EMP_BULLETS))),                   # DSR-1, Variant Scope ARTIUM
     (3, 30099, ((8, 30102), PRECISION_BARREL, EMP_BULLETS))),                      # G36C, ACOG ARTIUM
)


def colour_loadout(npc: dict, choice=None) -> dict:
    """npc with its body's group loadout (COLOUR_GROUPS) in hand; others (the Reaper, bombers, bodies in no
    group) unchanged."""
    import random
    char = npc.get("char")
    try:
        char = int(char) if char is not None else None
    except (TypeError, ValueError):
        return npc
    prop = str(npc.get("prop") or "")
    for light, heavy, lights, heavy_loadout in COLOUR_GROUPS:
        if char == heavy:
            gun, skin, parts = heavy_loadout
        elif char in light:
            pool = list(lights)
            if prop.startswith("npc_takeover_sr"):
                pool = [l_ for l_ in lights if l_[0] in SNIPER_GUNS] or pool
            elif prop.startswith("npc_takeover_sentinel") and not npc.get("robot"):
                pool = [l_ for l_ in lights if l_[0] not in SNIPER_GUNS] or pool
            gun, skin, parts = (choice or random.choice)(pool)
        else:
            continue
        return dict(npc, gun=gun, skin=skin, parts=[list(p_) for p_ in parts])
    return npc


# Their names (Nov 14, with
# an open-beta shot: "Heavy Sentinel" over one, "Guard Sentinel" in the kill
# feed). For an NPC-flag AddPlayer the game takes the name field as a
# localization key, not a name: 0x14030dd5d narrows it to at most 10
# characters and 0x1403a5d80 looks it up in the game text before setting it
# (0x1400cf4e0). So it is npc_property.xml's name_local: npc00011 (Guard
# Sentinel, the snipers too), npc00008 (Heavy Sentinel), npc00009 (Metal
# Reaper), npc00013 (Bomber). Nov 15, a player: with the plain
# English names the sentinels showed nothing and the Reaper "CALLSIGN"; with
# a recorded player's name (before) nothing either.
# match_settings "takeover_npc_names": false = as before.
NPC_NAMES = (("npc_takeover_sentinel", "npc00011"), ("npc_takeover_sr", "npc00011"),
             ("npc_takeover_heavy", "npc00008"), ("npc_takeover_metalreaper", "npc00009"),
             ("npc_takeover_bomber", "npc00013"), ("npc_takeover_dropbot", "npc00033"))


def npc_name(prop) -> str | None:
    p = str(prop or "")
    return next((name for start, name in NPC_NAMES if p.startswith(start)), None)


def part_refs(npc: dict) -> list:
    """The primary's five part refs for the loadout block: (index, item,
    uid 0) for each of npc's parts, then empty places."""
    refs = [(int(a), int(item) & 0xFFFF, 0) for a, item in (npc.get("parts") or [])[:5]]
    return refs + [None] * (5 - len(refs))


# The NPCs on every player's minimap (Nov 14): each living NPC marked to each player
# every MARK_EVERY_S (DetectEnemy 9a, owner = the viewer, MARK_MS so the
# mark never lapses between two), giftbox.mark_msg's form and kind: 0, the
# minimap mark. It was 3, a UAV's sighting, which the game's 9a handler
# (0x140314050) passes over; 1 is an Observer's tag (seen through walls), 2
# is for devices, not characters. match_settings "takeover_npc_marks":
# false = none.
MARK_KIND = 0
MARK_MS = 1500
MARK_EVERY_S = 1.0


# The Metal Reaper keeps its own map icon (Nov 15, their map shot): the game draws it with its mech icon, and our mark put a red
# enemy dot beside it. It gets no mark (reaper_mark False).


def mark_msgs(viewer: int, reaper_mark: bool = False) -> list[bytes]:
    return [b"\x9a" + bytes([MARK_KIND]) + struct.pack("<III", viewer, ent, MARK_MS)
            for ent, npc in sorted(S.get("alive", {}).items())
            if reaper_mark or (npc or {}).get("prop") != REAPER]


# (Dec 23, a tester) The 9a's state (character
# +0x1760) is drawn both ways: 0x1402f6960 puts the mark over the character, through walls, 0x1402d47ad the dot on the
# map; kind 1 the same and more. The map alone shows whom one's own UAV finds, counted by the UAV in the viewer's game
# (+0x1ac8), which no message sets. So "takeover_npc_marks": "map" sends no 9a: an object nobody can see or reach lies far under
# each of them, for the icon the map gives a lying power-up of that gun number (live_items.map_mark; MAP_GUN: the Damage
# Booster's), laid again when they have gone MAP_STEP_CM.
MAP_GUN, MAP_STEP_CM = 303, 250.0


def map_marks(where: dict, viewers, lay, reaper_mark: bool = False) -> tuple[list, dict]:
    """(messages for everyone, {viewer new to them: messages}) for the NPCs as they are now. where(entity) -> position or
    None; lay(position) -> (object, message)."""
    have, told = S.setdefault("map_marks", {}), S.setdefault("map_told", set())
    want = {ent: where(ent) for ent, npc in S.get("alive", {}).items()
            if reaper_mark or (npc or {}).get("prop") != REAPER}
    old = {ent: m for ent, m in have.items()}
    out = []
    for ent, (obj, at, _msg) in list(have.items()):
        pos = want.get(ent)
        if pos is None or math.hypot(pos[0] - at[0], pos[2] - at[2]) > MAP_STEP_CM:
            out.append(b"\xb8" + struct.pack("<IBI", obj, 0, 0))
            del have[ent]
    for ent, pos in want.items():
        if pos is not None and ent not in have:
            obj, msg = lay(pos)
            have[ent] = (obj, tuple(pos), msg)
            out.append(msg)
    late = {v: [m[2] for ent, m in have.items() if old.get(ent) is m] for v in viewers if v not in told}
    S["map_told"] = set(viewers)
    return out, late


def marks_due(now: float) -> bool:
    if now < float(S.get("marks_at") or 0.0):
        return False
    S["marks_at"] = now + MARK_EVERY_S
    return True


# EMP Bullets on the NPCs (Nov 14): the game's hit table (hittype_damage_info.xml) gives the
# sentinels' armour (material sentinel / sentinel_w) emp 20 and the NPC drone
# (drone_npc) emp 60, and the EMP Bullet adds Emp_Damage 0.005 x the gun's
# damage x that (login_flow.EMP_AMMO_BONUS is the drones' emp 100): +10% on
# a sentinel or heavy, +30% on the Metal Reaper.
EMP_RATE = {"sentinel": 20, "reaper": 60}
EMP_DAMAGE = 0.005
# Sentinels and heavies fight with a knife once an enemy is close, as the
# bots do (Nov 14; their picture: the Bowie Knife's Overlab skin
# "Varient White"): gun 204 with skin item 32221 in their melee slot. The
# Metal Reaper doesn't. match_settings "takeover_npc_melee": false = none.
# Nov 14, a player's report: the Karambit (gun 197) with skin item
# 30668 (Varient White) for the sentinels and snipers, 30667 (Varient Black)
# for the heavies, whatever their colour (npc_takeover_heavy_red ...).
MELEE = (197, 30668)
MELEE_HEAVY = (197, 30667)


def melee_for(prop) -> tuple:
    """(gun, skin item) in a Takeover NPC's melee slot."""
    return MELEE_HEAVY if str(prop or "").startswith("npc_takeover_heavy") else MELEE


def emp_rate(entity: int) -> int:
    npc = S.get("alive", {}).get(entity)
    if npc is None:
        return 0
    return EMP_RATE["reaper"] if npc.get("prop") == REAPER else EMP_RATE["sentinel"]


def spawned(entity: int, npc: dict) -> None:
    S["alive"][entity] = dict(npc)


def rekey(old: int, new: int) -> None:
    if old in S.get("alive", {}):
        S["alive"][new] = S["alive"].pop(old)


def is_npc(entity: int) -> bool:
    return entity in S.get("alive", {})


def died(entity: int, now: float):
    """An NPC went down: its spec (how many trinitium to drop), or None for
    anything else. The group's last one starts the 15 s to the next; the
    12th Metal Reaper ends the match on the score."""
    npc = S.get("alive", {}).pop(entity, None)
    if npc is None:
        return None
    if npc.get("reaper"):
        S["reapers"] += 1
        if S["reapers"] >= REAPERS_END and S.get("winner") is None:
            S["winner"] = by_score()
    if not S["alive"]:
        S["next_at"] = now + NEXT_AFTER_S
    return npc


# --- the HUD's trigger events (see the module's notes) ---------------------

def _state(key: bytes, user_data: int = 0, ents=()) -> bytes:
    """A trigger object's state (frn._state's layout): id, u8 team, u32
    owner, u32 0, u32 state, u32 0, i32 score, u32 user_data, u8 enabled,
    u32 entity count, (id, u8 on) each."""
    return (key + bytes([TEAM_NONE]) + struct.pack("<IIIIiI", 0, 0, 0, 0, 0, int(user_data) & 0xFFFFFFFF)
            + b"\x01" + struct.pack("<I", len(ents)) + b"".join(k + bytes([1 if on else 0]) for k, on in ents))


def _trigger(name: str, body: bytes = b"") -> bytes:
    n = name.encode("latin1")
    return b"\x98" + bytes([len(n)]) + n + struct.pack("<I", 0) + body


def _marker_for(zone: str) -> str:
    return zone if zone in ZONES else "a"


def start_state() -> bytes:
    """start_take with the four zone markers (the one to go to on)."""
    on = S.get("marker", "a")
    return _state(START_TAKE_KEY, 0, [(HUD_KEYS[z], z == on) for z in ZONES])


def state_msgs() -> list[bytes]:
    """For the round's start and late joiners: start_take's markers and each
    zone's NPC count."""
    if not active():
        return []
    return [b"\xc4" + start_state()] + [b"\xc4" + _state(HUD_KEYS[z], S["hud"].get(z, 0)) for z in ZONES]


def npc_in(zone: str) -> list[bytes]:
    """An NPC spawned at zone: s_npc_<zone> with the zone's new count."""
    z = _marker_for(zone)
    S["hud"][z] = S["hud"].get(z, 0) + 1
    return [_trigger(f"s_npc_{z}", _state(HUD_KEYS[z], S["hud"][z]))]


def npc_out(zone: str) -> list[bytes]:
    z = _marker_for(zone)
    S["hud"][z] = max(0, S["hud"].get(z, 0) - 1)
    return [_trigger(f"e_npc_{z}", _state(HUD_KEYS[z], S["hud"][z]))]


def first_msgs() -> list[bytes]:
    """The round's first group (banner 30)."""
    if S.get("first_told"):
        return []             # its own _2 (first_countdown) said it already
    return [_trigger("ck_complete_spawn_first_trg")]


# The first group announced as every later one is (Nov 15):
# the game's own script has the first group come with banner 30 alone
# (ck_complete_spawn_first_trg -> sentinel_spawn_first). Now the trigger that
# brings every group into the first group's zone (the rotation's last
# group's group_final_trigger, main_t_msg3 -> sentinel_spawn_a_1: the
# marker on A, banner 28) goes when the round is live, FIRST_AFTER_S before
# the group, and its _2 (banner 30) MSG2_AFTER_S after, in place of
# ck_complete_spawn_first_trg. login_flow "takeover_first_countdown".
def first_countdown(now: float, live_at) -> list[bytes]:
    if not active() or live_at is None or S.get("group", -1) >= 0 or S.get("first_told"):
        return []
    gs = groups()
    if len(gs) < ROTATION:
        return []
    msg = gs[ROTATION - 1].get("msg")
    if not msg:
        return []
    S["first_told"] = True
    S["marker"] = _marker_for(gs[0].get("zone") or "a")
    # its _2 (banner 30) as late before the group as the game's own (FIRST_AFTER_S - MSG2_AFTER_S)
    S.setdefault("later", []).append((float(live_at) + max(0.0, first_after() - (FIRST_AFTER_S - MSG2_AFTER_S)),
                                      msg + "_2"))
    return [_trigger(msg)]


# The Metal Reaper's health bar (Nov 15): the game shows it in
# metalreaper_spawn_1 (gamemode_take.lua: lua_call_show_metalreaper_hp(true)
# with banner 27 "Metal Reaper will be spawned soon" and the marker moved to
# zone e), the trigger the group before the Reaper's sends when its last NPC
# goes down, 15 s before the Reaper comes; nothing hides it again until the
# next round. With reaper_bar_late the marker moves then (start_take's state,
# as for a late joiner) and the trigger itself waits until REAPER_BAR_LEAD_S
# before the Reaper comes; its _2 (banner 29 "Metal Reaper has appeared") as
# it comes. match_settings "takeover_reaper_bar_late" (login_flow).
REAPER_ZONE = "e"
REAPER_BAR_LEAD_S = 1.5


def group_done(now: float, reaper_bar_late: bool = False) -> list[bytes]:
    """The group just cleared: its group_final_trigger now (the game moves
    the marker on and shows its banner), its _2 MSG2_AFTER_S later."""
    gs = groups()
    g = gs[S["group"]] if 0 <= S.get("group", -1) < len(gs) else None
    msg = (g or {}).get("msg")
    if not msg:
        return []
    nxt = gs[S["group"] + 1] if S["group"] + 1 < len(gs) else None
    if nxt is not None:
        S["marker"] = _marker_for(nxt.get("zone") or "a")
    if reaper_bar_late and nxt is not None and (nxt.get("zone") or "") == REAPER_ZONE:
        comes = now + NEXT_AFTER_S
        S["later"].append((comes - REAPER_BAR_LEAD_S, msg, False))
        S["later"].append((comes, msg + "_2", True))
        return [b"\xc4" + start_state()]          # the marker on zone e, no banner, no bar yet
    S["later"].append((now + MSG2_AFTER_S, msg + "_2"))
    return [_trigger(msg)]


def later_msgs(now: float) -> list[bytes]:
    """main_t_msg<n>_2 when its 14 s are up (on start_take); with
    reaper_bar_late the Reaper's own group_final_trigger too (no object)."""
    later = S.get("later", [])
    due_now = [e for e in later if now >= e[0]]
    if not due_now:
        return []
    S["later"] = [e for e in later if now < e[0]]
    return [_trigger(e[1], _state(START_TAKE_KEY)) if (e[2] if len(e) > 2 else True) else _trigger(e[1])
            for e in sorted(due_now, key=lambda e: e[0])]


def drop(obj: int, pos, now: float, value: int = 1) -> None:
    S["drops"][obj] = {"pos": list(pos), "until": now + TRINITIUM_S, "value": max(1, int(value))}


# One coin a unit, worth its unit's points (Nov 21): match_settings "takeover_coin_values"
# (true = COIN_VALUES, or a {prop prefix: points} table). The snipers are small sentinels.
COIN_VALUES = (("npc_takeover_metalreaper", 10), ("npc_takeover_dropbot", 4), ("npc_takeover_bomber", 3),
               ("npc_takeover_heavy", 2), ("npc_takeover_sentinel", 1), ("npc_takeover_sr", 1))
# The coin's look by its points: the game's own trinitium sizes (ingame_item_info 7007 small, 7008 medium, 7009
# large, 7010 large2, 7011 large3), match_settings "takeover_coin_sizes" (off: every coin the small one).
COIN_ITEMS = ((10, 7011), (4, 7010), (3, 7009), (2, 7008), (1, 7007))


def coin_value(prop, table=None) -> int:
    p = str(prop or "")
    rows = sorted(table.items(), key=lambda kv: -len(kv[0])) if isinstance(table, dict) else COIN_VALUES
    for start, pts in rows:
        if p.startswith(start):
            return max(0, int(pts))
    return 1


def coin_item(value: int) -> int:
    return next((item for pts, item in COIN_ITEMS if value >= pts), ITEM)


def picked(obj: int, team: int) -> bool:
    """A trinitium touched by someone of team: a point for it (True), or
    False when obj isn't one (or it's gone). The first to the target wins."""
    d = S.get("drops", {}).get(obj)
    if d is None:
        return False
    if team not in (0, 1) or S.get("winner") is not None:
        # (Dec 13: trinitium they can't pick up) it stays where it lies: it used to be dropped here
        # with no pickup sent, so it lay on in everyone's game and no one could take it again
        return False
    S["drops"].pop(obj, None)
    S["last_value"] = int(d.get("value") or 1)          # what this coin was worth (login_flow._takeover_pickup)
    S["score"][team] = S["score"].get(team, 0) + int(S.get("last_value") or 1)
    if S["score"][team] >= S["win"]:
        S["winner"] = team
    return True


def expired(now: float) -> list[int]:
    gone = [o for o, d in S.get("drops", {}).items() if now >= d["until"]]
    for o in gone:
        S["drops"].pop(o, None)
    return gone


def by_score():
    a, b = S["score"].get(0, 0), S["score"].get(1, 0)
    return 0 if a > b else 1 if b > a else None


def decided() -> bool:
    return active() and (S.get("winner") is not None or (S.get("reapers", 0) >= REAPERS_END))


def scores() -> dict:
    return {0: S["score"].get(0, 0), 1: S["score"].get(1, 0)}
