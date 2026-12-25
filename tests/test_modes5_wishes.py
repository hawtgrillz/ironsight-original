# SPDX-License-Identifier: AGPL-3.0-only
"""A tester's list of Dec 23, late (each its own match setting, off in the original): Cyborg's boxes without LaWS and nothing for
cyborgs, bots at an Escort, reserve ammo without end, a line for a power-up, Takeover's NPCs on the map alone."""
import struct
import sys
import time
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from sightline_dev import cyborg, drones, live_items as li, login_flow as lf, takeover  # noqa: E402
from quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401
from test_one_weapon_modes import BOT, ME, THIRD, Case  # noqa: E402

bots = lf.bots
ESCORT = 0x7FFF0013


def text(msgs):
    return b"".join(msgs).replace(b"\0", b"").decode("latin1")


class Wishes(Case):
    def keep(self, *dicts):
        for d in dicts:
            saved = dict(d)
            self.addCleanup(lambda d=d, saved=saved: (d.clear(), d.update(saved)))


class CyborgLoot(Wishes):
    def setUp(self):
        super().setUp()
        self.keep(cyborg.S, bots._DROPS, bots._DROP_ITEMS, bots._WEAPON_DROPS, drones._P)
        cyborg.reset(True)

    def test_no_laws(self):
        self.patch(lf, "_cyborg_loot_points", lambda: [[i * 100.0, 0.0, 0.0] for i in range(400)])
        self.settings.update(cyborg_drone_boxes=30)
        rng = __import__("random").Random(3)

        def items():
            self.sent.clear()
            for _ in range(12):
                lf._cyborg_lay_boxes(12, rng)
            return {struct.unpack_from("<H", m, 2)[0] for m in self.sent}
        self.assertIn(5539, items())
        self.settings["cyborg_box_leave_out"] = [5539]
        left = items()
        self.assertNotIn(5539, left)
        self.assertGreater(len(left), 8)

    def test_a_cyborg_takes_nothing(self):
        self.settings.update(cyborg_drone_boxes=True, cyborg_loot=True, cyborg_infection=True)
        self.patch(lf, "_entity_of", lambda s: ME)
        self.patch(lf, "_player_of", lambda s: self.me)
        self.patch(cyborg, "is_cyborg", lambda key: True)
        lay = [bots.place_weapon(29, (0, 0, 0))] + [bots.place_item(i, (0, 0, 0)) for i in (7016, 7017, 5001, 5018, 3001, 5501)]
        objs = list(bots._WEAPON_DROPS) + [struct.unpack_from("<I", m, 14)[0] for m in lay[1:]]
        self.assertEqual(len(objs), 7)
        self.sent.clear()
        for obj in objs:
            self.assertTrue(obj in bots._WEAPON_DROPS or obj in bots._DROPS)
            self.assertEqual(lf.pickup(self.me, b"\xb3" + struct.pack("<I", obj)), [])
            self.assertTrue(obj in bots._WEAPON_DROPS or obj in bots._DROPS)
        self.assertEqual((self.sent, self.mine), ([], []))


class EscortFirst(Wishes):
    def setUp(self):
        super().setUp()
        self.keep(drones._OBJ)
        drones._OBJ[ESCORT] = {"drone": 13, "owner": ME, "called": True, "hp": 135,
                               "last12": struct.pack("<3h3h", 50, 200, 900, 0, 0, 0)}
        for name, v in (("_in_view", lambda *a: True), ("line_of_sight", lambda *a, **k: self.seen), ("_sees", lambda *a: True),
                        ("_protected", lambda b: False)):
            self.patch(bots, name, v)
        self.seen = True
        bots._PLAYERS[ME]["t"] = time.monotonic()
        bots._STATE.update(shoot_escorts=True, shoot_drones=True, drone_shot_hook=lambda *a: None, ffa=False)
        self.team = [{"hp": 100.0, "team": 0, "pos": [0.0, 0.0, 10.0 * i], "name": str(i)} for i in range(3)]
        bots._STATE["bots"] = {BOT + i: b for i, b in enumerate(self.team)}

    def aim(self, bot):
        got = bots._targets(bot, time.monotonic(), 5000.0)
        bot["target"] = got and got[1]
        return got and got[1]

    def test_two_at_the_drone_the_rest_at_its_owner(self):
        self.assertEqual(self.aim(self.team[0]), ME)
        bots._STATE["escort_first"] = True
        for b in self.team:
            b["target"] = None
        self.assertEqual([self.aim(b) for b in self.team], [ESCORT, ESCORT, ME])
        self.assertEqual(self.aim(self.team[0]), ESCORT)                     # it stays with it
        self.team[0]["melee_only"] = True
        self.assertEqual(self.aim(self.team[0]), ME)
        drones._OBJ[ESCORT]["destroyed"] = True
        self.assertEqual(self.aim(self.team[1]), ME)

    def test_not_ones_own_side_s(self):
        bots._STATE["escort_first"] = True
        bots._PLAYERS[ME]["team"] = 0
        self.assertIsNone(bots._escort_first(self.team[0], 0.0, 5000.0))


class EndlessReserve(Wishes):
    def shot(self, mode, reserve, **settings):
        self.settings.clear()
        self.settings.update(settings)
        self.mine.clear()
        a = [181, 7, 3, reserve, 15, 60]
        self.patch(lf, "_ammo_state", lambda e: {1: a})
        with mock.patch.dict(lf._match_mode, {self.me.launch_id: mode}):
            lf._refill_after(self.me, bytes(23) + struct.pack("<I", 1), thrown=False)
        return a[2:4], self.mine[:]

    def test_only_with_the_setting_and_there(self):
        self.assertEqual(self.shot(67, 2), ([3, 2], []))
        self.assertEqual(self.shot(1, 2, mode_endless_reserve=True), ([3, 2], []))
        self.assertEqual(self.shot(67, 2, mode_endless_reserve=[70]), ([3, 2], []))
        self.assertEqual(self.shot(67, 20, mode_endless_reserve=True), ([3, 20], []))
        ammo, sent = self.shot(67, 2, mode_endless_reserve=True)
        self.assertEqual(ammo, [3, 45])                                      # the magazine stays as it is
        self.assertEqual(sent, [b"\x9c" + struct.pack("<IQHHH", ME, 7, 181, 3, 45)])

    def test_a_thrown_grenade_does_not_come_back(self):
        self.settings["mode_endless_reserve"] = True
        self.patch(lf, "_ammo_state", lambda e: {3: [229, 0, 0, 0, 1, 1]})
        with mock.patch.dict(lf._match_mode, {self.me.launch_id: 67}):
            lf._refill_after(self.me, b"\x9b\x00" + struct.pack("<IH", ME, 229), thrown=True)
        self.assertEqual(self.mine, [])


class PowerUpLine(Wishes):
    def test_a_line_for_each_kind(self):
        self.assertEqual(set(li.LINES), set(li.GUN_OF))
        self.settings.update(live_items_at_once=True)
        bots._STATE["live_items"] = s = {"map": 1019, "extra": True}
        lf._live_items_tick()
        for on in (False, True):
            self.settings["live_items_line"] = on
            for item in li.LINES:
                obj, (i, _old) = next(iter(s["objs"].items()))
                s["objs"][obj] = (i, item)
                self.mine.clear()
                self.assertTrue(lf._live_item_pickup(ME, b"\xb3" + struct.pack("<I", obj)))
                self.assertEqual(li.LINES[item] in text(self.mine), on)


class NpcsOnTheMap(Wishes):
    def setUp(self):
        super().setUp()
        self.keep(takeover.S)
        takeover.reset(True)
        bots._STATE["bots"] = {BOT: {"hp": 100.0, "team": 2, "pos": [100.0, 50.0, 200.0]}}
        takeover.S["alive"] = {BOT: {"prop": "guard_sentinel"}, THIRD: {"prop": takeover.REAPER}}

    def look(self):
        self.sent.clear()
        self.mine.clear()
        lf._takeover_map_marks()
        return [m[:2] for m in self.sent], [m[:2] for m in self.mine]

    def test_one_object_that_goes_with_them(self):
        self.assertEqual(self.look(), ([b"\xb1\x00"], []))
        self.assertEqual(struct.unpack_from("<3h", self.sent[0], 19), (100, -2450, 200))
        self.assertEqual(self.look(), ([], []))
        bots._STATE["bots"][BOT]["pos"] = [900.0, 50.0, 200.0]
        self.assertEqual(self.look()[0], [b"\xb8" + self.sent[0][1:2], b"\xb1\x00"])
        lf.matchstate.MATCH.players[10] = types.SimpleNamespace(entity=0x300, launch_id=b"late", account_id=10)
        lf._round_clock[b"late"] = 1.0
        self.assertEqual(self.look(), ([], [b"\xb1\x00"]))
        bots._STATE["bots"][BOT]["hp"] = 0
        self.assertEqual([m[:1] for m in self.look()[0]], [b"\xb8"])

    def test_no_mark_over_them(self):
        self.settings["takeover_npc_marks"] = "map"
        self.patch(takeover, "mark_msgs", mock.Mock(side_effect=AssertionError("a 9a")))
        takeover.S["marks_at"] = 0.0
        lf._takeover_tick()
        self.assertIn(b"\xb1\x00", {m[:2] for m in self.sent})


if __name__ == "__main__":
    unittest.main()
