# SPDX-License-Identifier: AGPL-3.0-only
"""Shotgun Match's items on the map (live_items.py, match setting "live_items"; Dec 22, our own test): laid, taken,
used, their effects, and the messages byte for byte as in the 3 official recordings."""

import random
import struct
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import live_items as li, login_flow as lf  # noqa: E402
try:
    from quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401
except ImportError:
    from tests.quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401

bots = lf.bots
ME, BOT = 0x298, 0x2001


class Rules(unittest.TestCase):
    def setUp(self):
        self.s = li.new_state(1019)
        self.n = 100

    def place(self, item, pos):
        self.n += 1
        return self.n, li.lay_msg(item, self.n, pos)

    def test_messages_as_recorded(self):
        self.assertEqual(li.give_msg(ME, li.PLATE).hex(), "b598020000032e01f91500000000000000000001000000")
        self.assertEqual(li.used_msg(0x13c, li.DAMAGE - 2, True).hex(), "f9113c0100002d0101")
        self.assertEqual(li.used_msg(0x23e, li.SCORE, False).hex(), "f9113e0200002c0100")
        m = li.lay_msg(li.PLATE, 0x25e, (912, -180, 14))
        self.assertEqual(len(m), 64)
        self.assertEqual(m[:30].hex(), "b106f915f91500000000000000005e02000090034cff0e000000ffbf0000")
        self.assertEqual(m[50:].hex(), "0200000004000000000100000000")

    def test_every_spot_has_one_and_gets_another_later(self):
        self.assertEqual(len(li.due(self.s, 0.0, self.place)), 13)
        self.assertEqual(li.due(self.s, 5.0, self.place), [])
        obj = next(iter(self.s["objs"]))
        self.assertIn(li.take(self.s, obj, 5.0), li.SHARE)
        self.assertIsNone(li.take(self.s, obj, 5.0))
        self.assertEqual(li.due(self.s, 14.9, self.place), [])
        self.assertEqual(len(li.due(self.s, 21.1, self.place)), 1)

    def test_a_map_without_a_recording_gets_far_apart_path_points(self):
        nodes = [(100.0 * x, 0.0, 100.0 * z) for x in range(20) for z in range(20)]
        got = li.spots_for(1001, nodes)
        self.assertEqual(len(got), 13)
        self.assertGreater(min(sum((a - b) ** 2 for a, b in zip(p, q)) ** 0.5 for p in got for q in got if p != q), 350)
        self.assertEqual(li.spots_for(1001), [])
        self.assertEqual({p[1] for p in got}, {li.LIE_UP_CM})                 # over the floor, as the recorded ones

    def test_booster_and_plate(self):
        li.use(self.s, ME, li.DAMAGE, 0.0)
        self.assertEqual(li.damage(self.s, BOT, ME, 20.0, 19.0), 40.0)
        self.assertEqual(li.damage(self.s, BOT, ME, 20.0, 20.1), 20.0)
        li.use(self.s, BOT, li.PLATE, 30.0)
        self.assertEqual([li.damage(self.s, BOT, ME, d, 31.0) for d in (60.0, 60.0, 20.0)], [0.0, 10.0, 10.0])
        self.assertEqual(li.damage(self.s, BOT, ME, 20.0, 500.0), 10.0)       # for the rest of that life

    def test_ends_and_healing(self):
        hp = {ME: 40.0}
        look = lambda e: (hp[e], 100.0) if e in hp else None  # noqa: E731

        def put(e, v):
            hp[e] = v
            return b"hp"
        self.assertEqual(li.use(self.s, ME, li.STIM, 0.0), b"\xf9\x10" + struct.pack("<I", ME))
        for i in range(1, 41):
            li.tick(self.s, i * 0.1, look, put)
        self.assertAlmostEqual(hp[ME], 70.0, delta=1.0)                       # 7.5 a second
        for i in range(41, 230):
            li.tick(self.s, i * 0.1, look, put)
        self.assertEqual(hp[ME], 100.0)
        li.use(self.s, ME, li.SCORE, 30.0)
        self.assertEqual(li.tick(self.s, 49.9, look, put), [])
        self.assertEqual(li.tick(self.s, 50.0, look, put), [li.used_msg(ME, li.SCORE, False)])
        li.use(self.s, ME, li.PLATE, 60.0)
        hp.clear()                                                            # dead: gone with the life
        li.tick(self.s, 61.0, look, put)
        self.assertFalse(li.has(self.s, ME, li.PLATE, 61.0))


class InTheServer(unittest.TestCase):
    def setUp(self):
        saved = dict(bots._STATE)
        self.addCleanup(lambda: (bots._STATE.clear(), bots._STATE.update(saved)))
        players = dict(bots._PLAYERS)
        self.addCleanup(lambda: (bots._PLAYERS.clear(), bots._PLAYERS.update(players)))
        self.sent = []
        self.me = types.SimpleNamespace(entity=ME, launch_id=b"live items", account_id=9)
        for name, v in (("_broadcast", self.sent.extend), ("_push_tcp", lambda p, m: self.sent.extend(m)),
                        ("_round_clock", {b"live items": 0.0}), ("_live_pending", {}), ("_finished", set())):
            p = mock.patch.object(lf, name, v)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(lf.matchstate.MATCH, "players", {9: self.me})
        p.start()
        self.addCleanup(p.stop)
        random.seed(4)
        self.addCleanup(random.seed)
        bots._PLAYERS.clear()
        bots._PLAYERS[ME] = {"hp": 100.0, "team": 1, "dead": False}
        bots._STATE.update(live_items={"map": 1019}, finished=False,
                           bots={BOT: {"hp": 100.0, "team": 0, "pos": [9000.0, 0.0, 0.0]}})

    def s(self):
        return bots._STATE["live_items"]

    def obj_of(self, item):
        obj, (i, _old) = next(iter(self.s()["objs"].items()))
        self.s()["objs"][obj] = (i, item)
        return obj

    def test_laid_when_live_taken_and_used(self):
        lf._live_pending[self.me.launch_id] = 1
        lf._live_items_tick()
        self.assertEqual(self.sent, [])                          # still counting down
        lf._live_pending.clear()
        lf._live_items_tick()
        self.assertEqual(sum(m[:2] == b"\xb1\x06" for m in self.sent), 13)
        obj = self.obj_of(li.DAMAGE)
        got = lf._live_item_pickup(ME, b"\xb3" + struct.pack("<I", obj))
        self.assertEqual(got, [li.give_msg(ME, li.DAMAGE), b"\xb4" + struct.pack("<II", ME, obj)])
        self.assertEqual(lf._live_item_pickup(ME, b"\xb3" + struct.pack("<I", obj)), [])
        self.assertEqual(bots.live_damage(BOT, ME, 10.0), 10.0)              # not used yet
        self.sent.clear()
        self.assertTrue(lf._live_item_use(self.me, b"\x9b\x01\x03" + struct.pack("<H", 303) + bytes(12)))
        self.assertEqual(self.sent, [li.used_msg(ME, li.DAMAGE, True)])
        self.assertEqual(bots.live_damage(BOT, ME, 10.0), 20.0)

    def test_a_bot_takes_what_it_walks_over(self):
        lf._live_items_tick()
        obj = self.obj_of(li.SCORE)
        spot = self.s()["spots"][self.s()["objs"][obj][0]][0]
        bots._STATE["bots"][BOT]["pos"] = [spot[0] + 20.0, spot[1] + 5.0, spot[2]]
        self.sent.clear()
        lf._live_items_tick()
        self.assertIn(b"\xb4" + struct.pack("<II", BOT, obj), self.sent)
        self.assertIn(li.used_msg(BOT, li.SCORE, True), self.sent)
        self.assertEqual((bots.live_points(BOT), bots.live_points(ME)), (2.0, 1.0))

    def test_a_late_player_sees_them(self):
        lf._live_items_tick()
        late = types.SimpleNamespace(entity=0x300, launch_id=b"late", account_id=10)
        lf.matchstate.MATCH.players[10] = late
        lf._round_clock[b"late"] = 1.0
        self.sent.clear()
        lf._live_items_tick()
        self.assertEqual(sum(m[:2] == b"\xb1\x06" for m in self.sent), 13)
        self.sent.clear()
        lf._live_items_tick()
        self.assertEqual(self.sent, [])

    def settings(self, **kw):
        p = mock.patch.object(lf, "match_settings", lambda: dict(live_items=True, **kw))
        p.start()
        self.addCleanup(p.stop)

    def take(self, ent, item):
        obj = self.obj_of(item)
        self.assertTrue(lf._live_item_pickup(ent, b"\xb3" + struct.pack("<I", obj)))

    def test_a_stimpack_waits_for_its_key(self):
        """Official: 47 taken, used 0.8 s to 9 s later or never; it was used up at 0.6 s here."""
        lf._live_items_tick()
        self.take(ME, li.STIM)
        self.sent.clear()
        with mock.patch.object(lf.time, "monotonic", lambda t=lf.time.monotonic() + 30: t):
            lf._live_items_tick()
        used = b"\xf9\x10" + struct.pack("<I", ME)
        self.assertNotIn(used, self.sent)
        key = b"\x9b\x01\x03" + struct.pack("<H", 234) + bytes(12)
        self.assertTrue(lf._live_item_use(self.me, key))
        self.assertIn(used, self.sent)
        self.assertFalse(lf._live_item_use(self.me, key))                    # one, once

    def test_a_bot_keeps_it_until_it_is_hurt(self):
        lf._live_items_tick()
        self.s()["stim"] = {BOT: 0.0}
        used = b"\xf9\x10" + struct.pack("<I", BOT)
        lf._live_items_tick()
        self.assertNotIn(used, self.sent)
        bots._STATE["bots"][BOT]["hp"] = 50.0
        lf._live_items_tick()
        self.assertIn(used, self.sent)

    def test_a_dead_carriers_stimpack(self):
        for drops, left in ((False, 0), (True, 1)):
            self.settings(live_stim_drops=drops)
            bots._STATE["bots"][BOT]["hp"] = 100.0
            lf._live_items_tick()
            self.s()["stim"] = {BOT: 0.0}
            bots._STATE["bots"][BOT]["hp"] = 0.0
            self.sent.clear()
            with mock.patch.object(bots, "_drop_pos", lambda e: [500.0, 10.0, 600.0]):
                lf._live_items_tick()
            self.assertEqual(len(self.s().get("loose", {})), left)
            self.assertFalse(self.s()["stim"])
        obj = next(iter(self.s()["loose"]))
        self.assertEqual(struct.unpack_from("<3h", self.sent[-1], 18), (500, 50, 600))
        self.assertTrue(lf._live_item_pickup(ME, b"\xb3" + struct.pack("<I", obj)))
        self.assertFalse(self.s()["loose"])
        self.assertIn(ME, self.s()["stim"])

    def test_the_score_booster_counts_for_the_team(self):
        """Official: the KillPlayer's team point is 2 with it, 38 of 38; 1 without, 258 of 258."""
        lf._live_items_tick()
        bots._STATE.update(team_goal=5, team_point_hook=lambda: True, score={0: 0, 1: 0})
        self.assertEqual(bots._team_point(ME), 1)
        bots._add_team_point(1, ME)
        li.use(self.s(), ME, li.SCORE, lf.time.monotonic())
        self.assertEqual(bots._team_point(ME), 2)
        bots._add_team_point(1, ME)
        self.assertEqual(bots._STATE["score"][1], 3)
        bots._STATE["score"][1] = 4
        bots._add_team_point(1, ME)
        self.assertEqual(bots._STATE["score"][1], 5)                         # never past the goal
        bots._STATE["team_point_hook"] = lambda: False
        bots._STATE["score"][1] = 0
        self.assertEqual(bots._team_point(ME), 0)

    def test_a_score_booster_and_a_new_life(self):
        new = 0x299
        for keep in (False, True):
            self.settings(live_score_keeps=keep)
            lf._live_items_tick()
            self.s()["fx"].clear()
            li.use(self.s(), ME, li.SCORE, lf.time.monotonic())
            with mock.patch.object(bots, "_stat_key", lambda e: ("pid", 9) if e in (ME, new) else ("bot", e)):
                bots._PLAYERS[ME]["dead"] = True
                lf._live_items_tick()
                bots._PLAYERS[new] = {"hp": 100.0, "team": 1, "dead": False}
                lf._live_items_tick()
            self.assertEqual(bots.live_points(new), 2.0 if keep else 1.0)
            bots._PLAYERS.pop(new)
            bots._PLAYERS[ME]["dead"] = False

    def test_the_damage_booster_on_a_real_hit(self):
        """A SPAS-12 pellet at 4 m: 24, with the booster 48 (official: twice, 168 of 168)."""
        lf._live_items_tick()
        hp = []
        hit = bytearray(61)
        hit[0] = 0x90
        struct.pack_into("<IIH", hit, 1, BOT, ME, 191)
        struct.pack_into("<f", hit, 49, 400.0)
        for boosted in (False, True):
            bots._STATE["bots"][BOT] = {"hp": 100.0, "team": 0, "pos": [0.0, 0.0, 400.0], "name": "x"}
            if boosted:
                li.use(self.s(), ME, li.DAMAGE, lf.time.monotonic())
            with mock.patch.object(bots, "hit_part", lambda h: 2), mock.patch.object(bots, "_protected", lambda b: False):
                bots.on_hit(bytes(hit), lambda m: None)
            hp.append(100.0 - bots._STATE["bots"][BOT]["hp"])
        self.assertEqual(hp, [24.0, 48.0])

    def test_off_there_is_nothing(self):
        bots._STATE["live_items"] = None
        lf._live_items_tick()
        self.assertEqual(self.sent, [])
        self.assertEqual((bots.live_damage(BOT, ME, 10.0), bots.live_points(ME)), (10.0, 1.0))
        self.assertFalse(lf._live_item_use(self.me, b"\x9b\x01\x03" + struct.pack("<H", 303) + bytes(12)))


if __name__ == "__main__":
    unittest.main()
