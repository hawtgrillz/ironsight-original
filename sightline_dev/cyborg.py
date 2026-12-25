# SPDX-License-Identifier: AGPL-3.0-only
"""Cyborg (mode 54): humans (EDEN) against cyborgs (NAF), infection style.

The rules are the game's own script, gamemode_cyb.lua (server half), with
the roles of player_role.lua and the characters of character_info.xml:

- Everyone starts as a human on EDEN (dead_player: team 1 is the humans,
  team 0 the cyborgs; lua_call_set_team_role EDEN "mod_human").
- 15 s after the round starts (DEF_VALUE_FIRST_CYBORG_TIME) one random
  player is turned into the first cyborg, on the spot
  (lua_call_random_user_change_team('NAF')). Team NAF's role is then
  "cyborg_h": the heavy one (character 43, 500 HP, Tactical Axe, Throwing
  Tomahawk, Tear Gas).
- A human who dies after that joins the cyborgs (lua_call_change_team NAF,
  banner 58 "You have been turned into a cyborg"). When the cyborgs were
  just the first one, NAF's role becomes "cyborg_s" from then on (the fast
  one: character 42, 80 HP, Claw Knife, Throwing Knife), for every cyborg
  that respawns after it, the first one too.
- The last human dying ends the match: the cyborgs win. At the clock (5
  minutes), the humans win if one of them is alive (round_time_out).
- If the cyborgs are gone again (the first one left) within 60 s
  (CYBORG_CONVERT_LIMIT_TIME) of the 15 s, a new first cyborg comes 15 s
  later; after that, no cyborg left means the humans win; no human left
  3 s after the first cyborg means the cyborgs win.

The countdown to the first cyborg (lua_call_cyborg_mode_countdown) goes
out as f9 02 <u32 seconds> (login_flow._cyborg_countdown; found in the
game's code, not in a recording). Not built (no recording of the mode; the
files alone don't tell): the weapons the round scatters for humans to pick up
(lua_call_create_drop_item_list): mod_human empties the gun slots, so the
humans keep their own guns here until we know how they armed themselves.
login_flow does the messages; this module keeps the state and the rules.
"""
from __future__ import annotations

import math
import random

MODE = 54
HUMAN, CYBORG = 1, 0               # EDEN, NAF
FIRST_AFTER_S = 15.0               # DEF_VALUE_FIRST_CYBORG_TIME
CONVERT_LIMIT_S = 60.0             # CYBORG_CONVERT_LIMIT_TIME
FIRST_GRACE_S = 5.0                # "check 5 s after the first one"
NO_HUMAN_AFTER_S = 3.0             # "3 s after the first one, no human: end"
BANNER = 58                        # banner_info.xml: cyborg conversion

ROLE_FIRST, ROLE_CYBORG, ROLE_HUMAN = b"cyborg_h", b"cyborg_s", b"mod_human"
# character_info.xml index and hp of each cyborg role's costume
CHARACTER = {ROLE_FIRST: 43, ROLE_CYBORG: 42}
HP = {ROLE_FIRST: 500.0, ROLE_CYBORG: 80.0}
# player_role.lua: item slot -> gun_info index; every other gun slot empty,
# slot 4 held (set_weapon_slot(4))
KIT = {
    ROLE_FIRST: {2: 227, 3: 216, 4: 199},      # Throwing Tomahawk, Tear Gas, Tactical Axe
    ROLE_CYBORG: {2: 226, 4: 197},             # Throwing Knife, Claw Knife
    ROLE_HUMAN: {2: 225, 4: 197},              # Claymore, Claw Knife (no guns: they lie on the map)
}
# The round's loot (Nov 14: the first official Cyborg recordings, three
# 2021 matches on Cruise, a player): gamemode_cyb.lua countdown calls
# lua_call_create_drop_item_list(0) (items) and (2) (weapons) as the round
# starts, and 105-137 items and 36-38 guns lay on the map ~12 s in: magazines
# (7016) and magazine boxes (7014, 7017) about half, grenades and tacticals
# (frag 5001, sticky 5002, explosive knife 5011, incendiary 5015, flash 5006,
# shock 5007, smoke 5008, tear gas 5016, syringe 5018, health grenade 5233)
# a third, sights and a few launchers the rest. The humans' role (mod_human)
# has no guns: they armed themselves from it. Ours: the guns, magazines,
# grenades and sights at random path points, as many per player as officially.
# Sights (Nov 14): 5-8 a match there (3001, 3002, 3003, 3005, 3006, 3007,
# 3009, 3011, 3014, 3015); a picked-up sight got the same answers as any item
# (b4, then the picker's 85 / 9c / f3), so the picker's game fits it itself.
# match_settings "cyborg_loot_sights": false leaves them out.
LOOT_GUNS_PER_HUMAN, LOOT_MAGS_PER_HUMAN, LOOT_NADES_PER_HUMAN = 3, 4, 3
LOOT_MIN_GUNS, LOOT_MIN_MAGS, LOOT_MIN_NADES = 12, 16, 12
LOOT_SIGHTS_PER_TWO_HUMANS, LOOT_MIN_SIGHTS = 1, 4
LOOT_SIGHTS = (3001, 3001, 3002, 3002, 3003, 3005, 3006, 3006, 3007, 3009, 3011, 3011, 3014, 3015, 3015)
LOOT_NADES = (5001, 5001, 5002, 5011, 5015, 5006, 5007, 5008, 5016, 5018, 5018, 5233)
# A grenade picked up goes into its own slot (item_list.xml baseindex and
# itemslot; official, the 2021 Cyborg recordings: 154 field item pickups,
# each grenade's PickupWeapon b5 into that slot with 1, or 1 and 1 more for
# a second of the same kind, then the b4): item -> (weapon, slot).
LOOT_NADE_GUNS = {5001: (220, 2), 5002: (221, 2), 5011: (254, 2), 5015: (236, 2),
                  5006: (228, 3), 5007: (229, 3), 5008: (230, 3), 5012: (237, 3), 5014: (217, 3),
                  5016: (216, 3), 5018: (235, 3), 5233: (233, 3)}
LOOT_NADE_MAX = 2           # of one grenade (official: never more than 2 in a 9c)
# The other throwables a player can hold there (the kit's Claymore, knife and
# tomahawk, Remote Bomb, S-Mine; item_list.xml), so one swapped out can lie
# on the ground and be taken again (Nov 15).
LOOT_NADE_GUNS.update({5003: (223, 2), 5004: (224, 2), 5005: (225, 2), 5009: (226, 2), 5010: (227, 2)})
NADE_ITEMS = {gun: item for item, (gun, _slot) in LOOT_NADE_GUNS.items()}
# Nov 15, a player's report: the magazine boxes 7014 / 7017 out, the
# magazines (7016) only.
LOOT_MAG_ITEMS = (7016,)
LOOT_EXTRA_GUNS = (181, 182, 183, 185, 193, 194)    # pistols, the M320 and the crossbow
# mod_human's drones (player_role.lua set_drone firefly / stormshield / hydra;
# the official human's block: (17, ffff, 0), (19, ffff, 0), (35, ffff, 0))
HUMAN_DRONES = ((17, 0xFFFF, 0), (19, 0xFFFF, 0), (35, 0xFFFF, 0))
HOLD = 4
MELEE = {ROLE_FIRST: 199, ROLE_CYBORG: 197}
# Knocked down (gamemode_cyb.lua: enable_revive "true", revive_distance 250,
# revive_action_time 3000, revive_count 1, groggy_no_damage_time 500,
# revive_hp_percentage 30): a human's lethal hit knocks them down and a human
# beside them for 3 s gets them up, once a match; the next one kills. Cyborgs
# are never knocked. login_flow's knock code does the rest (knock_down_modes
# with 54 in it; Dec 8).
REVIVE_COUNT = 1

def reset(on: bool = False) -> None:
    """A new match (on: this match is Cyborg with the infection on)."""
    S.clear()
    S.update(on=bool(on), clock_from=None, first_at=None, team_role=ROLE_FIRST,
             roles={}, winner=None, turned=[], revived={})


try:
    S   # a hot reload (importlib.reload) keeps the running match's state
except NameError:
    S: dict = {}
    reset()


def active() -> bool:
    return bool(S.get("on"))


def is_cyborg(key) -> bool:
    return key in S.get("roles", {})


def role_of(key):
    """The cyborg role a player or bot plays now (b"cyborg_h" / b"cyborg_s"),
    or None for a human."""
    return S.get("roles", {}).get(key)


def knock_ok(key, limit: int = REVIVE_COUNT) -> bool:
    """A lethal hit on this one knocks them down rather than kills: a human
    who has not used up their revives (revive_count). Cyborgs never."""
    if not active():
        return True
    if is_cyborg(key):
        return False
    return S.setdefault("revived", {}).get(key, 0) < int(limit)


def note_revived(key) -> None:
    """A human got back up (one of their revive_count)."""
    if active():
        rv = S.setdefault("revived", {})
        rv[key] = rv.get(key, 0) + 1


def team_of(key) -> int:
    return CYBORG if is_cyborg(key) else HUMAN


def first_due(now: float, live_at) -> bool:
    """Time to turn the first cyborg (15 s after the round went live, or
    after the countdown was started again)."""
    if not active() or S.get("first_at") is not None or S.get("winner") is not None:
        return False
    start = S.get("clock_from")
    if start is None:
        if live_at is None:
            return False
        start = S["clock_from"] = float(live_at)
    return now >= start + FIRST_AFTER_S


def seconds_to_first(now: float):
    """The countdown the HUD shows to the first cyborg (whole seconds, 0 once
    it has come), or None when there is none to show (before the round, or
    after the first cyborg's 0 went out)."""
    if not active() or S.get("clock_from") is None or S.get("winner") is not None:
        return None
    if S.get("first_at") is not None:
        return 0
    return max(0, int(math.ceil(S["clock_from"] + FIRST_AFTER_S - now)))


def pick_first(candidates, rng=None):
    """lua_call_random_user_change_team('NAF'): any one of the humans."""
    c = list(candidates)
    return (rng or random).choice(c) if c else None


def turn(key, now: float) -> bytes:
    """key becomes a cyborg with NAF's role as it is now; returns the role."""
    role = S["team_role"]
    S["roles"][key] = role
    if S.get("first_at") is None:
        S["first_at"] = now
    S["turned"].append(key)
    S.setdefault("changed", set()).add(key)     # its next life goes out as a side change
    return role


def take_changed(key) -> bool:
    """Is this life the first on the new side (sent as bc to the player)?"""
    ch = S.get("changed")
    if ch is not None and key in ch:
        ch.discard(key)
        return True
    return False


# The first (big) cyborg comes back as a normal one (Nov 15): by the game's
# script it stays a cyborg_h until it turns its first human (NAF's role
# moves on then). FIRST_BACK_NORMAL = False keeps the script's way.
FIRST_BACK_NORMAL = True


def respawn_role(key):
    """A cyborg's role for a new life: NAF's role now (the first one comes
    back as a cyborg_s once the role has moved on, or at once with
    FIRST_BACK_NORMAL)."""
    if not is_cyborg(key):
        return None
    role = S["team_role"]
    turning = key in (S.get("changed") or ())        # this life is the one it turns with
    if role == ROLE_FIRST and not turning and S.get("first_back_normal", FIRST_BACK_NORMAL):
        role = ROLE_CYBORG
    S["roles"][key] = role
    return S["roles"][key]


def on_human_death(key, humans: int, cyborgs: int, now: float) -> str:
    """dead_player for a human (team 1). humans / cyborgs: the teams'
    members as they are, the victim still among the humans. Returns "stay"
    (no cyborg yet: back as a human), "turn" (joins the cyborgs) or "win"
    (the last human: the cyborgs win)."""
    if not active() or S.get("winner") is not None:
        return "stay"
    if S.get("first_at") is None:
        return "stay"
    if humans <= 1:
        # gamemode_cyb.lua dead_player: the last human's death only ends the
        # match (lua_call_finish_game, no change of team), so that player
        # loses with the humans. Ours turned them into a cyborg first, and
        # their end screen said Victory (Nov 13)
        S["winner"] = CYBORG
        return "win"
    if cyborgs == 1:
        S["team_role"] = ROLE_CYBORG
    turn(key, now)
    return "turn"


def check(now: float, humans: int, cyborgs: int) -> str | None:
    """check_first_cyborg_man (every 500 ms on the server). Returns "reset"
    (the first cyborg is gone early: a new one in 15 s), "humans" or
    "cyborgs" (that side won), or None."""
    if not active() or S.get("winner") is not None or S.get("clock_from") is None:
        return None
    start = S["clock_from"]
    first = S.get("first_at")
    window_end = start + FIRST_AFTER_S + CONVERT_LIMIT_S
    if first is not None and now < window_end and now > first + FIRST_GRACE_S and cyborgs == 0:
        S.update(first_at=None, clock_from=now, team_role=ROLE_FIRST)
        return "reset"
    if now > window_end and cyborgs == 0 and humans > 0:
        S["winner"] = HUMAN
        return "humans"
    if first is not None and now >= start + FIRST_AFTER_S + NO_HUMAN_AFTER_S and humans == 0 and cyborgs > 0:
        S["winner"] = CYBORG
        return "cyborgs"
    return None


def decided() -> bool:
    return active() and S.get("winner") is not None


def at_time(humans_alive: int) -> int:
    """round_time_out: EDEN wins if one of its players is alive, else NAF."""
    if S.get("winner") is None:
        S["winner"] = HUMAN if humans_alive > 0 else CYBORG
    return S["winner"]


def scores() -> dict:
    """The end screen's team scores: 1 for the winners, 0 for the others."""
    w = S.get("winner")
    if w is None:
        return {0: 0, 1: 0}
    return {w: 1, 1 - w: 0}


def kit_weapons(role, old_weapons: list) -> list:
    """The 13 weapon entries of a cyborg role: its own guns as role-given
    items (item 0xFFFF, uid 0, as every official role block), slot 9 kept."""
    new = [None] * 13
    for slot, gun in KIT[role].items():
        new[slot] = [(gun, 0xFFFF, 0), 0, []]
    if len(old_weapons) > 9:
        new[9] = old_weapons[9] or [(0, 0xFFFF, 0), 0, []]
    return new
