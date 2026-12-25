# SPDX-License-Identifier: AGPL-3.0-only
"""Snowball's gift box (mode 69, gamemode_ctb.lua): the mode's real goal.

The game's own script: at the round start the server makes one box
(lua_call_create_tactical_weapon(253, 'gift_box', 1): gun 253, TRINITIUM,
model prop\\gamemode\\trinitium.b3d) at the map's 'gift_box' object (a type 8
box in the level file: Tower, Station), and a server trigger every second
(gamemode_ctb.trg item_check_update -> lua_UserHaveItem) gives whoever has
it ADD_POINT = 10 points (lua_call_add_point). Best score at 7 minutes wins
(winning_rule_for_timeout "score"); the top bar shows score for that reason.
No recording of the mode exists (Nov 12): built from the script, as a player
asked.

Here: the box lies on the map as a field object (the AddFieldObject b1 00 a
dropped gun has, gun 253, nobody's); a player takes it with the game's own
pickup (GetFieldObject b3), a bot by walking over it. Its holder is given
gun 253 in slot 6 as the SND bomb is (AddPlayerWeapon b5) so their game knows they
carry it, scores 10 a second, and drops it where they die or with the drop
key. The box is never gone: whoever holds it, or on the ground.
"""
from __future__ import annotations

import struct

MODE = 69
GUN = 253
POINTS = 10
TICK_S = 1.0
REACH_CM = 160.0            # a bot walking over it (sideways from its centre)
# The game makes the box with the call that makes the SND bomb
# (lua_call_create_tactical_weapon(248, 'snd_bomb', 1)) and the CTF flags, so
# its holder carries it as the bomb is carried: AddPlayerWeapon b5 into slot
# 6 in the bomb's form (snd.give_bomb), and hud_ctb_view has the bomb's
# marker (HI_BOMB). Nov 12, a player: in the tactical slot (3) as a gun entry the
# HUD showed the Ball in both grenade slots.
SLOT = 6
# Where the box lies on each Snowball map (gamemode_info.xml random_map 1019,
# 1024), on a floor at a bot path point (Tower y 84, Station -99, + 5 cm).
# Nov 14 (a player's test round; the test server, two Tower rounds Nov 13, nobody ever took it):
# Tower's spot was (314.5, 89, -1), 1.8 m from the nearest path point, over
# a gap with no floor within 4 m below it in the map's own geometry (the
# sight grid), so the box hung in the air or fell through. Now it lies on
# that path point. The current level files hold no 'gift_box' object (the
# name gamemode_ctb.lua asks for), so the spots are ours. Station's (Nov 14): on the middle bridge (deck at nav y 641, x -500..700, z
# -150..300, over the rails at y -96), by its path point (337, 641, 93);
# it lay on the rails under that bridge before.
SPOTS = {1019: (260.0, 89.0, -172.0), 1024: (250.0, 646.0, 90.0)}
# Dec 16, a player (Tower): a report. Tower's spot was on the turning centre (hazards.CENTRES): each press takes its floor down 221 cm, and
# the box stayed where the floor had been, out of reach in the shaft. Now it lies on the main floor by the south
# gate, a bot path point (895, 4, -1110) with solid floor 1.5 m around in the sight grid. reset(tower_centre=True)
# (match setting "snowball_gift_box_tower_centre") = the centre spot again.
TOWER_CENTRE_SPOT = SPOTS[1019]
SPOTS[1019] = (895.0, 9.0, -1110.0)
# The mode is the Winter 2023 event's "Trinitium" (localization_eng.xml:
# gfx0002159 "Trinitium", "Obtained as a reward during the Winter 2023
# Event"), and the game has its own banners for it (banner_info.xml, sender
# 4 = everyone): 61 "<name> picked up the Trinitium!", 62 "The Trinitium was
# dropped!", 63 "The Trinitium will reset after 10 seconds." So a dropped
# box nobody picks up goes back to its spot after RESET_S.
BANNER_TAKE, BANNER_DROP, BANNER_RESET = 61, 62, 63
RESET_S = 10.0
# A touch pickup is taken again the moment it lands at its dropper's feet
# (the SND bomb waits a second for everyone, snd.DROP_PICKUP_LOCK): the one
# who dropped it can't have it back for DROPPER_LOCK_S.
DROPPER_LOCK_S = 1.5
# On the ground it is the Trinitium item (7007, Takeover's: a touch pickup,
# b1 06, whose pickup plays weapon/pickup/pickup_trinitum, item_pickup_sound
# .xml; Nov 12, a player: no sound on pickup). 0 = gun 253 as a dropped gun (b1 00, the use key, no sound).
ITEM = 7007
# Nov 14, a player (a report, Station, their
# screenshot): the Trinitium item hangs about a metre over the deck it was
# laid on (y 646 by the deck's path point at 641; the official server laid
# its items at the floor's height too: Cyborg's 2021 loot, kill drops at the
# victim's feet). Laying it 40 cm lower (sent: y 606) changed nothing on their
# screen: the game sets the item on the floor under
# it and floats it there by itself. So the box lies as the game's own gift
# box, gun 253 in its dropped form (DEFAULT_ITEM 0: the Snowball script's
# lua_call_create_tactical_weapon(253, 'gift_box', 1), the model
# prop\gamemode\trinitium.b3d, flat on the floor as the S&D bomb), and the
# server hands it to a player who walks over it (HUMAN_REACH_CM), as to a
# bot. SINK_CM stays for the item form (match_settings
# "snowball_gift_box_sink_cm"), 0 by default.
SINK_CM = 0.0
DEFAULT_ITEM = ITEM
HUMAN_REACH_CM = 100.0
# What lies on the floor in that form (Nov 14, their Loadout screenshot):
# the Remote Bomb (gun 223, dropped as its C4 brick, objectdef c4_1.b3d at
# 1.5x) in its Winter Present skin (item 5019, skin_info 10977
# c4_winter.b3d, "Obtained as a reward during the Winter 2023 Event", the
# same event as this mode). Only the look on the ground: whoever takes it
# still gets gun 253 in the bomb's slot (give_msg), never a remote bomb.
# match_settings "snowball_gift_box_ground": [gun, item]; [253, 65535] is
# the game's own gift box model.
GROUND = (223, 5019)
# Nov 14, a player (screenshot of that bomb flat on Station's bridge):
# a report. The minimap mark and the touch pickup with its sound are
# the Trinitium item's (the game's own, for item 7007), so the box is that
# item again (DEFAULT_ITEM), and the Winter Present bomb hangs in its
# hologram as a second object, DECO_HANG_CM over the spot (a dropped gun
# is drawn where the server puts it): S["deco"], off the map with the box
# (deco_off), back with it (deco_msgs). Off by default since 18:40: the
# bomb didn't hang (the game laid it on the floor under the hologram; a player, which needs a field item of its own: a launcher
# change). match_settings "snowball_gift_box_deco": true = the two again.
DECO_HANG_CM = 110.0
DECO = False


def reset(on: bool = False, map_id=None, sink_cm: float = SINK_CM, ground=GROUND, deco: bool = DECO,
          tower_centre: bool = False) -> None:
    S.clear()
    try:
        gun, skin = (int(v) & 0xFFFF for v in ground)
    except (TypeError, ValueError):
        gun, skin = GROUND
    S.update(on=bool(on), map=map_id, opened=False, obj=None, pos=None, holder=None, tick_at=None,
             since=None, item=ITEM, dropped_at=None, sink=max(0.0, float(sink_cm or 0.0)), ground=(gun, skin),
             deco_on=bool(deco), deco=None, tower_centre=bool(tower_centre))


try:
    S   # a hot reload keeps the running match's state
except NameError:
    S: dict = {}
    reset()


def active() -> bool:
    return bool(S.get("on"))


def spot(map_id):
    if map_id is None:
        return None
    if int(map_id) == 1019 and S.get("tower_centre"):
        return TOWER_CENTRE_SPOT
    return SPOTS.get(int(map_id))


def _i16(v: float) -> int:
    return max(-32768, min(32767, int(round(v))))


def entry() -> bytes:
    """The box on the floor as a weapon entry nobody owned (bots.loot_entry's
    layout): GROUND's gun and skin item (S["ground"])."""
    gun, skin = S.get("ground") or GROUND
    return struct.pack("<HHQB", gun, skin, 0, 1) + b"\xff\xff" * 5


def ground_msg(obj: int, pos, item: int | None = None) -> bytes:
    """AddFieldObject for the box lying at pos: the Trinitium item (b1 06,
    login_flow._trinitium_msg's layout, no victim or killer; S["sink"] cm
    lower), or with item 0 gun 253 as a dropped gun (b1 00,
    bots.place_weapon's message). Kept
    out of the drop tables so only this module answers its pickup."""
    item = S.get("item", ITEM) if item is None else item
    if item:
        pos = (pos[0], pos[1] - float(S.get("sink") or 0.0), pos[2])      # SINK_CM
        return (b"\xb1\x06" + struct.pack("<HHQI", item, item, 0, obj)
                + struct.pack("<3h3h", *(_i16(v) for v in pos), 0, 0, 0)
                + bytes.fromhex("81da81daff7f") + struct.pack("<I", 0) + bytes(10)
                + struct.pack("<IIHI", 2, 5, 0, 0))
    return (b"\xb1\x00" + entry() + struct.pack("<I", obj)
            + struct.pack("<3h", *(_i16(v) for v in pos)) + struct.pack("<3H", 0, 0, 0x4000)
            + bytes.fromhex("ff7f0000ff7f") + struct.pack("<I", 0) + bytes(10)
            + struct.pack("<Ii", 2, -1) + bytes(6))


def deco_msg(obj: int, pos) -> bytes:
    """The Winter Present bomb (GROUND) hanging DECO_HANG_CM over pos, as a
    dropped gun (b1 00)."""
    return ground_msg(obj, (pos[0], pos[1] + DECO_HANG_CM, pos[2]), item=0)


def deco_off() -> list[bytes]:
    """The hanging bomb off the map (RemoveFieldObject b8, kind 0)."""
    obj = S.get("deco")
    S["deco"] = None
    return [b"\xb8" + struct.pack("<IBI", obj, 0, 0)] if obj is not None else []


def deco_msgs(obj: int) -> list[bytes]:
    """The hanging bomb where the box lies now (the old one off first); none
    for the box in its dropped-gun form, or with "deco" off."""
    out = deco_off()
    if S.get("deco_on") and S.get("item") and S.get("obj") is not None and S.get("pos") is not None:
        S["deco"] = obj
        out.append(deco_msg(obj, S["pos"]))
    return out


def is_box(obj: int) -> bool:
    """obj is the box on the ground or the bomb hanging in it (a GetFieldObject
    on either takes the box)."""
    return obj is not None and obj in (S.get("obj"), S.get("deco"))


def remove_msg(obj: int) -> bytes:
    """RemoveFieldObject b8 <u32 object> <u8 kind> <u32 0> (bots' expiring
    drops: 6 for a b1 06 item, 0 for a b1 00 gun)."""
    return b"\xb8" + struct.pack("<IBI", obj, 6 if S.get("item", ITEM) else 0, 0)


def take_msg(entity: int, obj: int) -> bytes:
    """PickupFieldObject b4: off the ground for everyone."""
    return b"\xb4" + struct.pack("<II", entity, obj)


def give_msg(entity: int) -> bytes:
    """AddPlayerWeapon b5: gun 253 into slot 6, as the SND bomb's
    (u32 entity, u8 slot, u16 weapon, u16 0xFFFF, 11 x 0, 01 00)."""
    return (b"\xb5" + struct.pack("<IBHH", entity, SLOT, GUN, 0xFFFF) + bytes(11) + b"\x01\x00")


# (Dec 23, a tester: who carries the gift isn't on the minimap) It was 3, a UAV's sighting. The game's 9a handler does
# something for 0, 1 and 2 only (ironsight.exe 0x140314050: 1 = an Observer's tag, 2 = devices); a UAV's owner finds the
# marks in their own game and 3 is just passed on. 0 sets what the game's own Snowball code sets on whoever has gun 253
# (0x140104f0e: state 4, for 200 ms, on everyone's screen), which finds nobody with ours.
MARK_KIND = 0
MARK_MS = 1500


def mark_msg(viewer: int, holder: int) -> bytes:
    """DetectEnemy 9a <u8 kind> <u32 owner> <u32 marked> <u32 ms>, the viewer as the owner."""
    return b"\x9a" + bytes([MARK_KIND]) + struct.pack("<III", viewer, holder, MARK_MS)


def lay(obj: int, pos, dropped_at: float | None = None, dropper: int | None = None) -> bytes:
    """The box on the ground at pos (a new object id); dropped_at: when its
    holder (dropper) lost it (it goes back to its spot RESET_S later), None
    at the spot."""
    S.update(obj=obj, pos=[float(v) for v in pos], holder=None, since=None, dropped_at=dropped_at,
             dropper=dropper)
    return ground_msg(obj, pos)


def locked_for(entity: int, now: float) -> bool:
    """Just dropped by this one (DROPPER_LOCK_S)."""
    t = S.get("dropped_at")
    return t is not None and S.get("dropper") == entity and now - t < DROPPER_LOCK_S


def reset_due(now: float) -> bool:
    """Dropped, nobody has picked it up for RESET_S: back to its spot."""
    t = S.get("dropped_at")
    return S.get("obj") is not None and S.get("holder") is None and t is not None and now - t >= RESET_S


def take(entity: int, now: float) -> int | None:
    """Someone has it: returns the ground object it was (None if it wasn't
    on the ground)."""
    obj = S.get("obj")
    if obj is None:
        return None
    S.update(obj=None, holder=entity, since=now, dropped_at=None)
    return obj


def near(pos, reach: float = REACH_CM) -> bool:
    p = S.get("pos")
    if p is None or pos is None or S.get("obj") is None:
        return False
    return ((pos[0] - p[0]) ** 2 + (pos[2] - p[2]) ** 2) ** 0.5 <= reach and abs(pos[1] - p[1]) <= 250.0


def join_msgs() -> list[bytes]:
    """A late joiner's view: the box on the ground, if it is (and the bomb
    hanging in it)."""
    if not active() or S.get("obj") is None or S.get("pos") is None:
        return []
    out = [ground_msg(S["obj"], S["pos"])]
    if S.get("deco") is not None:
        out.append(deco_msg(S["deco"], S["pos"]))
    return out
