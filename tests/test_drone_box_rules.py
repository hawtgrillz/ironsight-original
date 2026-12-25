# SPDX-License-Identifier: AGPL-3.0-only
"""A box's drone (Dec 23, a tester): free once, then points like any other; into the first empty slot, never over another; with
three drones the box stays and says so. Match settings "drone_box_once" and "drone_box_free_slot", off in the original."""
import struct
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from sightline_dev import cyborg, drones, login_flow as lf  # noqa: E402
from quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401
from test_one_weapon_modes import ME, Case  # noqa: E402

bots = lf.bots
SPY, FIREFLY, BLADE, SHIELD = 5501, 5503, 5536, 5589          # drones 1, 17, 8 (slot 1), 19 (slot 2)


class Boxes(Case):
    def setUp(self):
        super().setUp()
        self.patch(drones, "SPEED", [1.0])
        for d in (cyborg.S, drones._P, drones._OBJ, drones.MS_MODE, drones.ROOM, bots._DROPS, bots._DROP_ITEMS, lf._drone_box_at, lf._drone_box_said):
            saved = dict(d)
            self.addCleanup(lambda d=d, saved=saved: (d.clear(), d.update(saved)))
            d.clear()
        cyborg.reset(True)
        self.patch(lf, "_player_score", lambda ent: 0)
        self.patch(lf, "_entity_of", lambda s: ME)
        self.patch(lf, "_player_of", lambda s: self.me)
        self.settings.update(cyborg_drone_boxes=True, drone_box_free_slot=True, drone_box_once=True)
        drones.join(ME, [None] * 3)

    def box(self, item, pos=(0.0, 0.0, 900.0)):
        return struct.unpack_from("<I", lf._lay_drone_box(item, pos), 14)[0]

    def take(self, item):
        obj = self.box(item)
        self.sent.clear()
        self.mine.clear()
        lf.pickup(self.me, b"\xb3" + struct.pack("<I", obj))
        return obj

    def slots(self):
        return [s and s["drone"] for s in drones._P[ME]["slots"]]

    def fly(self, slot, now):
        _all, mine = drones.reserve(ME, slot, 0, now)
        if not mine:
            return False
        drones.call(ME, b"\xa2" + mine[0][6:10] + bytes(36), 0, now)
        return True

    def test_the_first_empty_slot(self):
        for item, want in ((SHIELD, [19, None, None]), (SPY, [19, 1, None]), (SPY, [19, 1, 1])):
            self.take(item)
            self.assertEqual(self.slots(), want)
            self.assertEqual([m[:1] for m in self.mine], [b"\xfc", b"\xc9"])
        self.assertEqual(drones.ready(ME), [1, 1, 1])

    def test_as_it_was_without_the_setting(self):
        self.settings.pop("drone_box_free_slot")
        for item in (SPY, FIREFLY, BLADE):
            self.take(item)
        self.assertEqual(self.slots(), [17, 8, None])

    def test_full(self):
        for item in (SPY, SPY, SPY):
            self.take(item)
        obj = self.take(BLADE)
        self.assertEqual(self.slots(), [1, 1, 1])
        self.assertIn(obj, bots._DROPS)                                      # still there, for someone else
        self.assertEqual(self.sent, [])
        self.assertEqual(len(self.mine), 1)
        self.assertIn("Unable to use", self.mine[0].replace(b"\0", b"").decode("latin1"))
        lf.pickup(self.me, b"\xb3" + struct.pack("<I", obj))
        self.assertEqual(len(self.mine), 1)                                  # said once

    def test_who_comes_near_one_is_told(self):
        for item in (SPY, SPY, SPY):
            self.take(item)
        self.box(BLADE, (3000.0, 0.0, 0.0))
        self.mine.clear()

        def look():
            lf._TBR["box_look"] = 0.0
            lf._drone_box_tick()
            return len(self.mine)
        self.addCleanup(lf._TBR.pop, "box_look", None)
        self.assertEqual(look(), 0)
        bots._PLAYERS[ME]["pos"] = [2900.0, 0.0, 50.0]
        self.assertEqual((look(), look()), (1, 1))
        lf._drone_box_said.clear()
        self.settings["drone_box_full_line"] = False
        self.assertEqual(look(), 1)
        self.settings.pop("drone_box_full_line")
        drones._P[ME]["slots"][1] = None
        self.assertEqual(look(), 1)

    def test_free_once(self):
        now = time.monotonic()
        self.take(SPY)
        self.assertTrue(self.fly(0, now))
        self.assertEqual(drones.ready(ME, 0, now + 1), [0, 0, 0])
        self.assertFalse(self.fly(0, now + 1))
        full = drones.cost(1) * drones.MS_PER_POINT[drones.DRONES[1][3]] / 1000.0
        self.assertEqual(drones.ready(ME, 0, now + full * 0.9), [0, 0, 0])
        self.assertEqual(drones.ready(ME, 0, now + full * 1.1), [1, 0, 0])   # its points over time, as any other
        self.settings["drone_box_once"] = False
        self.take(SPY)
        self.assertTrue(self.fly(1, now))
        self.assertTrue(self.fly(1, now + 1) or self.fly(0, now + 1) or drones._P[ME]["used"][1])

    def test_without_the_setting_it_was_free_for_ever(self):
        self.settings["drone_box_once"] = False
        now = time.monotonic()
        self.take(SPY)
        self.assertTrue(self.fly(0, now) and self.fly(0, now + 1) and self.fly(0, now + 2))

    def test_one_never_put_down_is_free_again(self):
        now = time.monotonic()
        self.take(SHIELD)
        self.fly(0, now)
        drones._P[ME]["used"][0] = True
        drones.unplaced_left_behind(ME, refund=True)
        self.assertEqual(drones.ready(ME, 0, now), [1, 0, 0])

    def test_the_mark_for_the_launcher(self):
        kind = lambda: struct.unpack_from("<I", lf._lay_drone_box(SPY, (0, 0, 0)), 54)[0]  # noqa: E731
        self.assertEqual(kind() >> 8, lf.BOX_MARK)
        self.settings.pop("drone_box_free_slot")
        self.assertEqual(kind() >> 8, 0)


class FullRoom(Case):
    """"cyborg_full_room": twelve people with one player, all on the humans' side (it was seven)."""

    def bots_of(self, both, per_side):
        made = []
        self.patch(bots, "_make_bot", lambda ctx, src, team, ent, pid, pos: made.append((ent, team)) or len(made))
        self.patch(bots, "TEAM_BOTS", {0: 0, 1: per_side})
        ents = {e for e, _t in bots.BOT_ROSTER} | {c[0] for c in bots.BOT_CLONES}
        bots._STATE["roster_both"] = both
        bots.setup([struct.pack("<I", e) for e in ents], [], {}, lambda af: 0, None)
        return made

    def test_the_other_sides_bots_join_the_humans(self):
        self.assertEqual(len(self.bots_of(False, 11)), 6)
        made = self.bots_of(True, 11)
        self.assertEqual({t for _e, t in made}, {1})
        self.assertEqual((len(made), len({e for e, _t in made})), (11, 11))


if __name__ == "__main__":
    unittest.main()
