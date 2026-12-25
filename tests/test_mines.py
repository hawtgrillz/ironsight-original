# SPDX-License-Identifier: AGPL-3.0-only
"""S-mines and claymores (Oct 24). Official: the owner arms it (99 01 4), the server trips it when an
enemy comes near (99 01 5 <entity>), the owner's game sets it off
(99 01 1 <where>) and the server sends the blast (8f) and the damage."""

import os
import struct
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots  # noqa: E402
from tests.test_bot_ai import BotCase, make_bot  # noqa: E402
from tests.test_grenades import PLAYER, throw  # noqa: E402

S_MINE, CLAYMORE = 224, 225


def f5(obj, at):
    return b"\xf5" + struct.pack("<IB", obj, 0) + bytes(7) + struct.pack("<3f", *at) + bytes(24)


def state(obj, st, at=None):
    if at is None:
        return b"\x99\x01" + struct.pack("<II", obj, st)
    return b"\x99\x01" + struct.pack("<IIf3h", obj, st, 0.45, *at) + b"\xff\xff"


class MineBase(BotCase):
    def setUp(self):
        super().setUp()
        self.sent = []
        self.saved = dict(bots._GRENADES)
        bots._GRENADES.clear()
        bots.set_nav(None)
        bots._PLAYERS[PLAYER] = {"pos": [0, 0, -3000], "team": 1, "t": time.monotonic(), "hp": 100}
        self.enemy = make_bot(0x2001, 0, (0, 0, 2000))
        self.mate = make_bot(0x2003, 1, (0, 0, 2100))
        bots._STATE["bots"] = {0x2001: self.enemy, 0x2003: self.mate}
        self.timers = list(bots._STATE["timers"])
        renamed = bots._RENAMED.pop(PLAYER, None)        # another test's respawn
        if renamed is not None:
            self.addCleanup(bots._RENAMED.__setitem__, PLAYER, renamed)

    def tearDown(self):
        bots._GRENADES.clear()
        bots._GRENADES.update(self.saved)
        bots._STATE["timers"][:] = self.timers
        super().tearDown()

    def lay(self, weapon=S_MINE):
        bots.on_throw(throw(weapon=weapon, fuse=360000), self.sent.extend)
        obj = next(iter(bots._GRENADES))
        bots.mine_stuck(obj, (0.0, 0.0, 2000.0 - 1000.0))
        self.sent.clear()
        return obj

class Mines(MineBase):
    def test_an_enemy_walking_by_trips_it(self):
        obj = self.lay()
        self.assertTrue(bots.mine_state(state(obj, 4), PLAYER, self.sent.extend))   # armed
        self.assertEqual(self.sent, [self.sent[0]])
        self.assertEqual(struct.unpack_from("<II", self.sent[0], 2), (obj, 4))
        self.sent.clear()
        bots.mine_triggers(self.sent.extend)
        self.assertEqual(self.sent, [])                          # nobody near
        self.mate["pos"] = [0, 0, 1050]                          # a teammate: nothing
        bots.mine_triggers(self.sent.extend)
        self.assertEqual(self.sent, [])
        self.enemy["pos"] = [150, 0, 1100]
        bots.mine_triggers(self.sent.extend)
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.sent[0][:2], b"\x99\x01")
        self.assertEqual(struct.unpack_from("<III", self.sent[0], 2), (obj, 5, 0x2001))
        self.assertEqual(len(self.sent[0]), 18)
        self.sent.clear()
        bots.mine_triggers(self.sent.extend)
        self.assertEqual(self.sent, [])                          # once
        # the owner's game: jump (6), then off (1) where it is now
        bots.mine_state(state(obj, 6), PLAYER, self.sent.extend)
        self.assertEqual(struct.unpack_from("<II", self.sent[0], 2), (obj, 6))
        self.sent.clear()
        bots.mine_state(state(obj, 1, (0, 20, 1000)), PLAYER, self.sent.extend)
        self.assertEqual(struct.unpack_from("<II", self.sent[0], 2), (obj, 1))
        self.assertEqual(self.sent[1][:5], b"\x8f" + struct.pack("<I", obj))
        self.assertEqual(struct.unpack_from("<3f", self.sent[1], 5), (0.0, 20.0, 1000.0))
        self.assertLess(self.enemy["hp"], 100.0)
        self.assertFalse(bots.is_placed(obj))

    def test_a_claymore_only_trips_in_front(self):
        """Oct 30 (a player): it went off all around it. Official: within 60
        degrees of the way it was thrown (95 % of 327 trips)."""
        obj = self.lay(CLAYMORE)                                 # thrown towards +z
        bots.mine_state(state(obj, 4), PLAYER, self.sent.extend)
        self.sent.clear()
        self.enemy["pos"] = [0, 0, 700]                          # 3 m behind it
        bots.mine_triggers(self.sent.extend)
        self.assertEqual(self.sent, [])
        self.enemy["pos"] = [300, 0, 1000]                       # 3 m to its side
        bots.mine_triggers(self.sent.extend)
        self.assertEqual(self.sent, [])
        self.enemy["pos"] = [80, 0, 1300]                        # 3 m in front
        bots.mine_triggers(self.sent.extend)
        self.assertEqual(struct.unpack_from("<III", self.sent[0], 2), (obj, 5, 0x2001))

    def test_the_server_sets_it_off_if_the_owner_never_does(self):
        obj = self.lay(CLAYMORE)
        bots._GRENADES[obj]["stuck_t"] -= 1.0                    # armed by its trigger time
        self.enemy["pos"] = [0, 0, 1300]                          # 3 m: inside a claymore's 4 m
        bots.mine_triggers(self.sent.extend)
        self.assertEqual(struct.unpack_from("<II", self.sent[0], 2), (obj, 5))
        bots._GRENADES[obj]["tripped"] -= bots.MINE_FALLBACK_SECONDS
        self.sent.clear()
        bots.mine_triggers(self.sent.extend)
        self.assertEqual(self.sent[1][:5], b"\x8f" + struct.pack("<I", obj))
        self.assertLess(self.enemy["hp"], 100.0)

    def test_only_its_owner_sets_it_off(self):
        obj = self.lay()
        self.assertTrue(bots.mine_state(state(obj, 1, (0, 0, 1000)), 0x4B2, self.sent.extend))
        self.assertEqual(self.sent, [])
        self.assertTrue(bots.is_placed(obj))
        self.assertFalse(bots.mine_state(state(0x7777, 4), PLAYER, self.sent.extend))   # not a mine

    def test_not_before_it_is_armed(self):
        obj = self.lay()
        self.enemy["pos"] = [0, 0, 1000]
        bots.mine_triggers(self.sent.extend)
        self.assertEqual(self.sent, [])


if __name__ == "__main__":
    unittest.main()


class ShotMines(MineBase):
    """Oct 25 (a player). Official (19/80.rep, 20/85.rep): the shooter's game sends
    97 for the mine; the server answers S 97 with 0 HP left, 99 01 <mine> 1,
    8f and the blast, the mine's owner credited."""

    def c97(self, shooter, obj, weapon=1):
        return (b"\x97" + struct.pack("<IIH", shooter, obj, weapon)
                + struct.pack("<3f", 5.0, 10.0, 990.0) + struct.pack("<3f", 0.0, 0.0, 1.0) + bytes(16))

    def test_an_enemy_shot_sets_it_off(self):
        obj = self.lay(CLAYMORE)
        self.enemy["pos"] = [100, 0, 1000]                   # standing by it
        enemies = lambda a, b: True                          # noqa: E731
        self.assertTrue(bots.shoot_placed(self.c97(0x2001, obj), 0x2001, enemies, self.sent.extend))
        s97 = self.sent[0]
        self.assertEqual(s97[:5], b"\x97" + struct.pack("<I", obj))
        self.assertEqual(struct.unpack_from("<fIH", s97, 29), (0.0, 0x2001, 1))
        ops = [m[:2] for m in self.sent]
        self.assertIn(b"\x99\x01", ops)
        self.assertTrue(any(m[:5] == b"\x8f" + struct.pack("<I", obj) for m in self.sent))
        self.assertNotIn(obj, bots._GRENADES)
        self.assertLess(self.enemy["hp"], 100)               # the blast hurt the shooter
        kills = [m for m in self.sent if m[:2] == b"\xae\x00"]
        if kills:
            self.assertEqual(struct.unpack_from("<I", kills[0], 2)[0], PLAYER)   # the owner's kill
        self.sent.clear()
        self.assertFalse(bots.shoot_placed(self.c97(0x2001, obj), 0x2001, enemies, self.sent.extend))  # gone

    def test_a_teammates_shot_or_someone_elses_report_does_nothing(self):
        obj = self.lay(S_MINE)
        self.assertTrue(bots.shoot_placed(self.c97(0x2003, obj), 0x2003, lambda a, b: False, self.sent.extend))
        self.assertTrue(bots.shoot_placed(self.c97(0x2001, obj), 0x9999, lambda a, b: True, self.sent.extend))
        self.assertEqual(self.sent, [])
        self.assertIn(obj, bots._GRENADES)

    def test_not_a_mine(self):
        self.assertFalse(bots.shoot_placed(self.c97(0x2001, 0x7777), 0x2001, None, self.sent.extend))

    def shot(self, shooter, obj, start, direction, dist):
        return (b"\x97" + struct.pack("<IIH", shooter, obj, 1) + struct.pack("<3f", *start)
                + struct.pack("<3f", *direction) + struct.pack("<3f", 0.0, 0.0, 0.0) + struct.pack("<f", dist))

    def blast_at(self, obj):
        b = [m for m in self.sent if m[:5] == b"\x8f" + struct.pack("<I", obj)]
        self.assertTrue(b)
        return struct.unpack_from("<3f", b[0], 5)

    def test_a_shot_remote_bomb_goes_off_where_it_lies(self):
        # Nov 13, a player's report. The first point of a 97 is
        # where the shot came from (the shooter's gun); a remote bomb's own
        # place (its f5) was never kept, so it blew up on the shooter.
        obj = self.lay(223)                                  # f5 at (0, 0, 1000)
        self.enemy["pos"] = [0, 0, 4000]                     # 30 m away
        enemies = lambda a, b: True                          # noqa: E731
        msg = self.shot(0x2001, obj, (0.0, 150.0, 4000.0), (0.0, -0.05, -1.0), 3000.0)
        self.assertTrue(bots.shoot_placed(msg, 0x2001, enemies, self.sent.extend))
        self.assertEqual(self.blast_at(obj), (0.0, 0.0, 1000.0))
        self.assertEqual(self.enemy["hp"], 100)              # out of its reach

    def test_without_its_place_the_shot_end_counts(self):
        bots.on_throw(throw(weapon=223, fuse=360000), self.sent.extend)
        obj = next(iter(bots._GRENADES))
        self.sent.clear()
        self.enemy["pos"] = [0, 0, 4000]
        msg = self.shot(0x2001, obj, (0.0, 0.0, 4000.0), (0.0, 0.0, -1.0), 2500.0)
        self.assertTrue(bots.shoot_placed(msg, 0x2001, lambda a, b: True, self.sent.extend))
        self.assertEqual(self.blast_at(obj), (0.0, 0.0, 1500.0))
        self.assertEqual(self.enemy["hp"], 100)

    def test_shot_end(self):
        self.assertEqual(bots.shot_end(self.shot(1, 2, (1.0, 2.0, 3.0), (1.0, 0.0, 0.0), 10.0)), (11.0, 2.0, 3.0))
        self.assertIsNone(bots.shot_end(self.shot(1, 2, (1.0, 2.0, 3.0), (1.0, 0.0, 0.0), 0.0)))
        self.assertIsNone(bots.shot_end(self.shot(1, 2, (1.0, 2.0, 3.0), (1.0, 0.0, 0.0), float("nan"))))
        self.assertIsNone(bots.shot_end(b"\x97" + bytes(30)))


class ShotGrenades(MineBase):
    """Nov 13, a player: a thrown grenade that's shot goes off where
    it is. Official: 47 gun shots on thrown grenades in 52 recordings, each
    answered with 99 01 <grenade> 1 and its blast (8f, last byte 0)."""

    def shot(self, shooter, obj, start, direction, dist, weapon=1):
        return (b"\x97" + struct.pack("<IIH", shooter, obj, weapon) + struct.pack("<3f", *start)
                + struct.pack("<3f", *direction) + struct.pack("<3f", 0.0, 0.0, 0.0) + struct.pack("<f", dist))

    def thrown(self, weapon=220):
        from tests.test_grenades import throw
        bots.on_throw(throw(weapon=weapon, fuse=5000), self.sent.extend)
        obj = [o for o, g in bots._GRENADES.items() if not g.get("placed")][-1]
        self.sent.clear()
        return obj

    def test_an_enemy_shoots_a_frag_and_it_blows_up_there(self):
        obj = self.thrown()
        self.enemy["pos"] = [0, 0, 1000]                    # by the grenade
        msg = self.shot(0x2001, obj, (0.0, 150.0, 3000.0), (0.0, 0.0, -1.0), 2000.0)
        self.assertTrue(bots.shoot_thrown(msg, 0x2001, lambda a, b: True, self.sent.extend))
        self.assertNotIn(obj, bots._GRENADES)
        b = [m for m in self.sent if m[:5] == b"\x8f" + struct.pack("<I", obj)]
        self.assertEqual(struct.unpack_from("<3f", b[0], 5), (0.0, 150.0, 1000.0))
        self.assertEqual(b[0][-1], 0)                        # a blast
        self.assertIn(b"\x99\x01" + struct.pack("<II", obj, 1), [m[:10] for m in self.sent])
        self.assertLess(self.enemy["hp"], 100)

    def test_a_teammates_shot_or_the_flytrap_laser_does_nothing_here(self):
        obj = self.thrown()
        msg = self.shot(0x2003, obj, (0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 100.0)
        self.assertTrue(bots.shoot_thrown(msg, 0x2003, lambda a, b: False, self.sent.extend))
        self.assertIn(obj, bots._GRENADES)
        laser = self.shot(0x2001, obj, (0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 100.0, weapon=bots.FLYTRAP_LASER)
        self.assertFalse(bots.shoot_thrown(laser, 0x2001, lambda a, b: True, self.sent.extend))
        self.assertEqual(self.sent, [])

    def test_placed_and_unknown_objects_are_not_its(self):
        obj = self.lay(224)
        msg = self.shot(0x2001, obj, (0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 100.0)
        self.assertFalse(bots.shoot_thrown(msg, 0x2001, lambda a, b: True, self.sent.extend))
        self.assertFalse(bots.shoot_thrown(self.shot(0x2001, 0x7777, (0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 1.0),
                                           0x2001, lambda a, b: True, self.sent.extend))


class ChainBlasts(MineBase):
    """Nov 13, a player: a blast sets off the thrown grenades within
    its max_range. Official: 1,261 frags, 849 flashes, 360 Semtex... went
    off ~30 ms after another blast within that blast's max_range, the server
    sending 97 <grenade> (the blast's centre, its thrower and weapon), then
    99 01 <grenade> 1 and the grenade's 8f where it was."""

    def setUp(self):
        super().setUp()
        self._delay = bots.CHAIN_DELAY_S
        bots.CHAIN_DELAY_S = 0.0
        self._chain = bots._STATE.get("chain_blasts")
        bots._STATE["chain_blasts"] = True
        self._friendly = bots._STATE.get("chain_friendly")
        bots._STATE["chain_friendly"] = True          # (these grenades all have one thrower)

    def tearDown(self):
        bots.CHAIN_DELAY_S = self._delay
        if self._friendly is None:
            bots._STATE.pop("chain_friendly", None)
        else:
            bots._STATE["chain_friendly"] = self._friendly
        if self._chain is None:
            bots._STATE.pop("chain_blasts", None)
        else:
            bots._STATE["chain_blasts"] = self._chain
        super().tearDown()

    def thrown(self, weapon=220):
        from tests.test_grenades import throw
        bots.on_throw(throw(weapon=weapon, fuse=5000), self.sent.extend)
        obj = [o for o, g in bots._GRENADES.items() if not g.get("placed")][-1]
        self.sent.clear()
        return obj

    def go_off(self, obj, at):
        from tests.test_grenades import client_8f
        self.assertTrue(bots.on_explode(client_8f(obj, at), self.sent.extend))

    def test_a_frag_sets_off_a_flash_in_its_reach(self):
        frag, flash = self.thrown(220), self.thrown(228)
        bots.note_object_pos(flash, (0, 0, 500))              # 5 m away, in flight
        self.go_off(frag, (0, 0, 0))
        self.assertNotIn(flash, bots._GRENADES)
        s97 = [m for m in self.sent if m[:5] == b"\x97" + struct.pack("<I", flash)]
        self.assertEqual(len(s97), 1)
        self.assertEqual(struct.unpack_from("<3f", s97[0], 5), (0.0, 0.0, 0.0))     # the frag's centre
        self.assertEqual(struct.unpack_from("<H", s97[0], 37)[0], 220)             # the frag's weapon
        self.assertIn(b"\x99\x01" + struct.pack("<II", flash, 1), [m[:10] for m in self.sent])
        b = [m for m in self.sent if m[:5] == b"\x8f" + struct.pack("<I", flash)]
        self.assertEqual(struct.unpack_from("<3f", b[0], 5), (0.0, 0.0, 500.0))
        self.assertEqual(b[0][-1], 0)

    def test_out_of_reach_or_never_seen_it_flies_on(self):
        frag, far, unseen = self.thrown(220), self.thrown(220), self.thrown(221)
        bots.note_object_pos(far, (0, 0, 900))               # beyond the frag's 750 cm
        self.go_off(frag, (0, 0, 0))
        self.assertIn(far, bots._GRENADES)
        self.assertIn(unseen, bots._GRENADES)

    def test_one_chain_sets_off_the_next(self):
        a, b, c = self.thrown(220), self.thrown(220), self.thrown(220)
        bots.note_object_pos(b, (0, 0, 600))
        bots.note_object_pos(c, (0, 0, 1300))                # only in b's reach
        self.go_off(a, (0, 0, 0))
        self.assertNotIn(b, bots._GRENADES)
        self.assertNotIn(c, bots._GRENADES)

    def test_its_throwers_own_report_after_is_not_shown_again(self):
        frag, flash = self.thrown(220), self.thrown(228)
        bots.note_object_pos(flash, (0, 0, 300))
        self.go_off(frag, (0, 0, 0))
        self.sent.clear()
        self.go_off(flash, (0, 0, 310))
        self.assertEqual(self.sent, [])

    def test_the_throwers_movement_packets_say_where_it_is(self):
        from sightline_dev import login_flow
        obj = self.thrown(220)
        inner = b"\x84\x05\x10" + struct.pack("<I", obj) + struct.pack("<f3h3H", 0.0, 10, 20, 30, 0, 0, 0)
        self.assertIsNotNone(login_flow.split_states(inner))
        self.assertEqual(bots._GRENADES[obj]["seen"], (10.0, 20.0, 30.0))

    def test_own_grenades_are_not_set_off(self):
        # (Dec 11) by default a blast
        # leaves its thrower's own grenades (and a teammate's) flying
        bots._STATE["chain_friendly"] = False
        frag, flash = self.thrown(220), self.thrown(228)
        bots.note_object_pos(flash, (0, 0, 300))
        self.go_off(frag, (0, 0, 0))
        self.assertIn(flash, bots._GRENADES)
        # an enemy's grenade in reach still goes off
        bots._GRENADES[flash]["thrower"] = 987654
        from tests.test_grenades import PLAYER
        bots._PLAYERS[987654] = {"team": 1 - int((bots._PLAYERS.get(PLAYER) or {}).get("team") or 0)}
        self.addCleanup(bots._PLAYERS.pop, 987654, None)
        frag2 = self.thrown(220)
        self.go_off(frag2, (0, 0, 0))
        self.assertNotIn(flash, bots._GRENADES)

    def test_the_setting_turns_it_off(self):
        bots._STATE["chain_blasts"] = False
        frag, flash = self.thrown(220), self.thrown(228)
        bots.note_object_pos(flash, (0, 0, 300))
        self.go_off(frag, (0, 0, 0))
        self.assertIn(flash, bots._GRENADES)

    # Dec 5, a player: a grenade's blast left claymores and mines
    # lying. Official: 79 claymores, 123 S-mines and a remote bomb set off by
    # another blast (S 97 <mine> with that blast's weapon), a median 4 m away.
    def placed_chain(self, value):
        old = bots._STATE.get("chain_placed")
        bots._STATE["chain_placed"] = value
        self.addCleanup(lambda: bots._STATE.pop("chain_placed", None) if old is None
                        else bots._STATE.__setitem__("chain_placed", old))

    def test_a_frag_sets_off_a_claymore_and_mine_where_they_lie(self):
        self.placed_chain(True)
        for w in (CLAYMORE, S_MINE, 223):
            mine = self.lay(w)                               # lies at (0, 0, 1000)
            frag = self.thrown(220)
            self.go_off(frag, (0, 0, 500))                   # 5 m away
            self.assertNotIn(mine, bots._GRENADES, w)
            s97 = [m for m in self.sent if m[:5] == b"\x97" + struct.pack("<I", mine)]
            self.assertEqual(len(s97), 1, w)
            self.assertEqual(struct.unpack_from("<H", s97[0], 37)[0], 220)        # the frag's weapon
            self.assertIn(b"\x99\x01" + struct.pack("<II", mine, 1), [m[:10] for m in self.sent])
            b = [m for m in self.sent if m[:5] == b"\x8f" + struct.pack("<I", mine)]
            self.assertEqual(struct.unpack_from("<3f", b[0], 5), (0.0, 0.0, 1000.0), w)
            self.sent.clear()

    def test_a_claymore_set_off_keeps_its_turn_and_hurts_who_is_near(self):
        self.placed_chain(True)
        mine = self.lay(CLAYMORE)
        self.enemy["pos"] = [0, 0, 1100]
        self.go_off(self.thrown(228), (0, 0, 400))           # a flash sets it off too
        self.assertNotIn(mine, bots._GRENADES)
        self.assertLess(self.enemy["hp"], 100)

    def test_out_of_reach_not_yet_stuck_or_off_it_stays(self):
        self.placed_chain(True)
        far = self.lay(S_MINE)
        bots._GRENADES[far]["at"] = (0.0, 0.0, 2000.0)       # 20 m from the blast
        bots.on_throw(throw(weapon=CLAYMORE, fuse=360000), self.sent.extend)
        flying = [o for o, g in bots._GRENADES.items() if g.get("placed") and "at" not in g][0]
        self.go_off(self.thrown(220), (0, 0, 0))
        self.assertIn(far, bots._GRENADES)
        self.assertIn(flying, bots._GRENADES)
        self.placed_chain(False)
        bots._GRENADES[far]["at"] = (0.0, 0.0, 300.0)
        self.go_off(self.thrown(220), (0, 0, 0))
        self.assertIn(far, bots._GRENADES)


class GoneWithTheOwner(MineBase):
    """A player's placed S-mines, claymores and remote bombs go at their
    respawn (b8 <obj> 00 <f32 10.0>); Oct 26, a player: a remote bomb from the
    last life stayed on the map and couldn't be set off."""

    def test_mines_and_remote_bombs(self):
        REMOTE_BOMB = 223
        for w in (S_MINE, REMOTE_BOMB):
            self.lay(w)
        objs = list(bots._GRENADES)
        self.assertEqual(len(objs), 2)
        got = bots.remove_mines_of(PLAYER)
        self.assertEqual(sorted(got), sorted(b"\xb8" + struct.pack("<IBf", o, 0, 10.0) for o in objs))
        self.assertEqual([o for o in objs if o in bots._GRENADES], [])

    def test_not_someone_elses(self):
        self.lay(223)
        self.assertEqual(bots.remove_mines_of(0x2001), [])


class PickedBackUp(MineBase):
    """F on your own placed S-mine, claymore or remote bomb picks it up
    (official: b2 <weapon> <ms> to the owner, b4 <entity> <obj> to all);
    Oct 26, a player's report"""

    def test_owner_picks_it_up(self):
        from sightline_dev import login_flow
        for weapon in (S_MINE, CLAYMORE, 223):
            self.lay(weapon)
            obj = max(bots._GRENADES)
            got = login_flow.thrown_pickup(PLAYER, b"\xb3" + struct.pack("<I", obj))
            self.assertEqual(got, [b"\xb4" + struct.pack("<II", PLAYER, obj)])
            self.assertNotIn(obj, bots._GRENADES)

    def test_not_someone_elses(self):
        from sightline_dev import login_flow
        obj = self.lay(S_MINE)
        self.assertEqual(login_flow.thrown_pickup(0x2001, b"\xb3" + struct.pack("<I", obj)), [])
        self.assertIn(obj, bots._GRENADES)

    def test_not_a_grenade_in_flight(self):
        from sightline_dev import login_flow
        bots.on_throw(throw(weapon=228, fuse=1700), self.sent.extend)     # a flash
        obj = max(bots._GRENADES)
        self.assertEqual(login_flow.thrown_pickup(PLAYER, b"\xb3" + struct.pack("<I", obj)), [])


class ClaymoreTurn(MineBase):
    """(Nov 28)
    a claymore's 8f carries its turn (official: from the owner's armed report, never 0, 0, 0)."""
    def lay_claymore(self, direction):
        bots.on_throw(throw(weapon=CLAYMORE, fuse=360000, direction=direction), self.sent.extend)
        obj = next(iter(bots._GRENADES))
        bots.mine_stuck(obj, (0.0, 0.0, 1000.0))
        self.sent.clear()
        return obj

    def blast_turn(self, obj):
        self.sent.clear()
        bots.mine_state(state(obj, 1, (0, 0, 1000)), PLAYER, self.sent.extend)
        b = [m for m in self.sent if m[:1] == b"\x8f"]
        self.assertEqual(len(b), 1)
        return struct.unpack_from("<3f", b[0], 17)

    def test_turn_from_the_armed_report(self):
        obj = self.lay_claymore((0.0, 0.0, 1.0))
        armed = b"\x99\x01" + struct.pack("<II", obj, 4) + struct.pack("<I3h3h", 0, 31, 149, -4000, -2, -2669, 0)
        self.assertTrue(bots.mine_state(armed, PLAYER, self.sent.extend))
        self.assertEqual(len(self.sent[0]), 38)                       # passed on whole
        self.assertEqual(self.sent[0][22:38], armed[10:26])
        turn = self.blast_turn(obj)
        for got, want in zip(turn, (-0.011, -14.661, 0.0)):
            self.assertAlmostEqual(got, want, places=2)

    def test_turn_from_the_throw_without_a_report(self):
        obj = self.lay_claymore((-0.34, -0.11, -0.934))
        bots.mine_state(state(obj, 4), PLAYER, self.sent.extend)
        self.assertEqual(len(self.sent[0]), 18)
        turn = self.blast_turn(obj)
        self.assertAlmostEqual(turn[1], 160.0, delta=0.5)            # official: 160.03 for this throw
        self.assertEqual((turn[0], turn[2]), (0.0, 0.0))

    def test_off_and_other_mines(self):
        bots._STATE["claymore_blast_turn"] = False
        self.addCleanup(bots._STATE.pop, "claymore_blast_turn", None)
        obj = self.lay_claymore((-0.34, -0.11, -0.934))
        self.assertEqual(self.blast_turn(obj), (0.0, 0.0, 0.0))
        bots._STATE["claymore_blast_turn"] = True
        obj = self.lay()                                              # an S-mine: no turn
        self.assertEqual(self.blast_turn(obj), (0.0, 0.0, 0.0))
