# SPDX-License-Identifier: AGPL-3.0-only
"""The Health Grenade (Nov 12): back in every inventory, and its heal
(bots.heal_tick): 15 s from the pop, 6 m, 5 HP a second to the thrower's
side, up to full."""

from pathlib import Path
import struct
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import bots, progress  # noqa: E402

ME, MATE, FOE = 0x3101, 0x3102, 0x3103


def throw(thrower=ME, pos=(0.0, 150.0, 0.0), direction=(0.0, 0.0, 1.0)):
    body = struct.pack("<3f", *pos) + bytes(12) + struct.pack("<3f", *direction) + bytes(16)
    return b"\x9b\x00" + struct.pack("<IH", thrower, bots.HEALTH_GRENADE) + body + struct.pack("<I", 1000)


class Heal(unittest.TestCase):
    def setUp(self):
        keys = ("bots", "ffa", "finished")
        saved = {k: bots._STATE.get(k) for k in keys}
        saved_players = dict(bots._PLAYERS)
        saved_heals = dict(bots._HEALS)
        saved_renamed = dict(bots._RENAMED)
        saved_timers = list(bots._STATE["timers"])

        def restore():
            for k, v in saved.items():
                if v is None:
                    bots._STATE.pop(k, None)
                else:
                    bots._STATE[k] = v
            bots._PLAYERS.clear()
            bots._PLAYERS.update(saved_players)
            bots._HEALS.clear()
            bots._HEALS.update(saved_heals)
            bots._RENAMED.clear()
            bots._RENAMED.update(saved_renamed)
            bots._STATE["timers"][:] = saved_timers
        self.addCleanup(restore)
        bots._HEALS.clear()
        bots._RENAMED.clear()
        bots._STATE["bots"] = {}
        bots._STATE["ffa"] = False
        bots._STATE["finished"] = False
        bots._PLAYERS.clear()
        bots._PLAYERS[ME] = {"pos": [0.0, 0.0, 0.0], "team": 1, "hp": 40.0}
        bots._PLAYERS[MATE] = {"pos": [300.0, 0.0, 0.0], "team": 1, "hp": 50.0}
        bots._PLAYERS[FOE] = {"pos": [0.0, 0.0, 300.0], "team": 0, "hp": 30.0}
        self.teams = {ME: 1, MATE: 1, FOE: 0}

    def same(self, a, b):
        return self.teams.get(a) == self.teams.get(b)

    def popped(self, at=(0.0, 0.0, 0.0), t=100.0):
        bots.heal_thrown(0x9901, ME, guess=None, now=t)
        bots.heal_contact(0x9901, at)
        bots.heal_state(0x9901, 1, now=t + 1.0)
        return t + 1.0

    def hp(self, msgs):
        return {struct.unpack_from("<I", m, 1)[0]: (m[5], struct.unpack_from("<f", m, 6)[0]) for m in msgs}

    def test_five_a_second_to_the_thrower_and_the_mate_not_the_enemy(self):
        pop = self.popped()
        got = self.hp(bots.heal_tick(self.same, now=pop))
        self.assertEqual(got, {ME: (8, 45.0), MATE: (8, 55.0)})
        self.assertEqual(bots.heal_tick(self.same, now=pop + 0.5), [])        # once a second
        got = self.hp(bots.heal_tick(self.same, now=pop + 1.0))
        self.assertEqual(got[ME], (8, 50.0))
        self.assertEqual(bots._PLAYERS[FOE]["hp"], 30.0)

    def test_six_metres_and_fifteen_seconds_and_full(self):
        bots._PLAYERS[MATE]["pos"] = [650.0, 0.0, 0.0]                         # out of reach
        bots._PLAYERS[ME]["hp"] = 98.0
        pop = self.popped()
        got = self.hp(bots.heal_tick(self.same, now=pop))
        self.assertEqual(got, {ME: (8, 100.0)})                                # up to full
        self.assertEqual(bots.heal_tick(self.same, now=pop + 1.0), [])
        bots._PLAYERS[ME]["hp"] = 10.0
        self.assertTrue(bots.heal_tick(self.same, now=pop + 14.5))
        self.assertEqual(bots.heal_tick(self.same, now=pop + 15.0), [])        # done
        self.assertNotIn(0x9901, bots._HEALS)

    def test_free_for_all_heals_the_thrower_only(self):
        bots._STATE["ffa"] = True
        pop = self.popped()
        got = self.hp(bots.heal_tick(lambda a, b: a == b, now=pop))
        self.assertEqual(set(got), {ME})

    def test_bots_on_the_side_heal_too(self):
        bots._STATE["bots"] = {0x2201: {"pos": [100.0, 0.0, 100.0], "team": 1, "hp": 20.0, "max_hp": 100.0}}
        self.teams[0x2201] = 1
        pop = self.popped()
        got = self.hp(bots.heal_tick(self.same, now=pop))
        self.assertEqual(got[0x2201], (8, 25.0))

    def test_a_throw_is_passed_on_and_pops_on_its_own_without_a_report(self):
        sent = []
        bots.on_throw(throw(), sent.extend)
        self.assertTrue(any(m[:1] == b"\x9b" for m in sent))
        obj = struct.unpack_from("<I", sent[0], 3)[0]
        self.assertIn(obj, bots._HEALS)
        self.assertNotIn(obj, bots._GRENADES)                                  # no blast of ours
        h = bots._HEALS[obj]
        self.assertIsNotNone(h["guess"])
        # a hair past the wait: t + 1.0 + 0.6 - t comes out as 1.5999... for
        # some clock values (it failed after a restart reset the clock)
        later = h["t"] + bots.HEAL_TRIGGER_S + bots.HEAL_REPORT_WAIT + 1e-6
        self.assertEqual([z[0] for z in bots.heal_zones(now=later)], [obj])
        self.assertAlmostEqual(h["pop"], h["t"] + bots.HEAL_TRIGGER_S)

    def test_in_everyones_inventory(self):
        self.assertIn(5233, progress.FREE_WEAPONS)
        self.assertEqual(progress.data()["weapons"]["233"]["base"], 5233)


if __name__ == "__main__":
    unittest.main()
