# SPDX-License-Identifier: AGPL-3.0-only
"""Even teams of bots (Dec 17). Bots all play at the match's one difficulty; what differs between
them is the class (gun kind) each drew on its own. "bot_class_mirror" deals the kinds evenly across the two teams."""
import collections
import os
import random
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from sightline_dev import login_flow as lf  # noqa: E402
import test_bot_classes as _classes  # noqa: E402  (its match harness, borrowed: not its tests)

bots = lf.bots
SNIPER, SMG, AR = 112, 62, 1          # DSR-1, P90, AK12


class Rule(unittest.TestCase):
    def setUp(self):
        self.saved = (bots._STATE.get("bots"), bots._STATE.get("ffa"))
        self.settings = {}
        p = mock.patch.object(lf, "match_settings", lambda: self.settings)
        p.start()
        self.addCleanup(p.stop)
        bots._STATE["ffa"] = False

    def tearDown(self):
        bots._STATE["bots"], bots._STATE["ffa"] = self.saved

    def bots_(self, rows):
        bots._STATE["bots"] = {e: {"team": t, "gun": g, "dressed": g is not None} for e, t, g in rows}

    def test_roles_tell_kinds_and_types_apart(self):
        self.assertEqual(lf.class_role(SNIPER)[0], "sniper")
        self.assertNotEqual(lf.class_role(SMG), lf.class_role(AR))      # an SMG's bursts aren't a rifle's
        self.assertEqual(lf.class_role(AR), lf.class_role(5))           # two assault rifles fight alike

    def test_a_bot_takes_what_the_other_team_has_more_of(self):
        self.bots_([(1, 0, SNIPER), (2, 0, SNIPER), (3, 0, SMG), (4, 1, SNIPER), (5, 1, None)])
        pool = lf._class_pool(None)
        rng = random.Random(3)
        for _ in range(30):
            cls = lf.pick_class_even(pool, 1, rng)
            self.assertIn(lf.class_role(cls["gun"]), {lf.class_role(SNIPER), lf.class_role(SMG)})

    def test_free_draw_when_even(self):
        self.bots_([(1, 0, SNIPER), (4, 1, SNIPER), (5, 1, None)])
        pool = lf._class_pool(None)
        rng = random.Random(5)
        roles = {lf.class_role(lf.pick_class_even(pool, 1, rng)["gun"]) for _ in range(60)}
        self.assertGreater(len(roles), 2)

    def test_bots_being_dressed_again_dont_count_until_picked(self):
        self.bots_([(1, 0, SNIPER), (2, 1, SMG)])
        self.assertEqual(lf._team_roles(0, redo={1}), collections.Counter())
        self.assertEqual(lf._team_roles(0, pending={1: SMG}, redo={1}), collections.Counter({lf.class_role(SMG): 1}))

    def test_teams_dealt_in_turn(self):
        self.bots_([(1, 0, None), (2, 0, None), (3, 0, None), (7, 1, None), (8, 1, None)])
        self.assertEqual(lf._dress_order([1, 2, 3, 7, 8]), [1, 7, 2, 8, 3])

    def test_on_unless_free_for_all_or_switched_off(self):
        self.assertTrue(lf.bot_class_mirror_on())
        bots._STATE["ffa"] = True
        self.assertFalse(lf.bot_class_mirror_on())
        bots._STATE["ffa"] = False
        self.settings["bot_class_mirror"] = False
        self.assertFalse(lf.bot_class_mirror_on())


@unittest.skipUnless(os.path.exists(_classes.REPLAY), "needs the recorded replay")
class Matches(unittest.TestCase):
    setUp = _classes.InAMatch.setUp
    tearDown = _classes.InAMatch.tearDown
    join = _classes.InAMatch.join

    def roles(self):
        out = {0: collections.Counter(), 1: collections.Counter()}
        for b in bots._STATE["bots"].values():
            if b.get("team") in out and b.get("gun"):
                out[b["team"]][lf.class_role(b["gun"])] += 1
        return out

    def test_both_teams_get_the_same_kinds(self):
        for i in range(6):
            self.ms.MATCH.players.clear()
            bots._STATE["bots"] = {}
            self.join(1, bytes([65 + i]) * 16)
            r = self.roles()
            small, big = sorted((r[0], r[1]), key=lambda c: sum(c.values()))
            self.assertGreaterEqual(sum(small.values()), 3)
            self.assertFalse(small - big, (i, r))          # the smaller side's kinds, all on the other side too
            if sum(small.values()) == sum(big.values()):
                self.assertEqual(small, big, (i, r))

    def test_classes_still_vary(self):
        seen = set()
        for i in range(4):
            self.ms.MATCH.players.clear()
            bots._STATE["bots"] = {}
            self.join(1, bytes([75 + i]) * 16)
            seen |= {b["gun"] for b in bots._STATE["bots"].values() if b.get("gun")}
        self.assertGreater(len(seen), 5)

    def test_a_respawn_draw_keeps_its_kind(self):
        self.join(1)
        with mock.patch("random.random", return_value=0.0):      # always draws again (BOT_CLASS_SWITCH)
            for _ in range(5):
                for ent, b in list(bots._STATE["bots"].items()):
                    role = lf.class_role(b["gun"])
                    lf._bot_class_life(ent, b["block"])
                    self.assertEqual(lf.class_role(b["gun"]), role)

    def test_switched_off_as_before(self):
        self.settings["bot_class_mirror"] = False
        with mock.patch.object(lf, "pick_class_even", side_effect=AssertionError("mirror used")):
            self.join(1)
        self.assertTrue(all(b.get("gun") for b in bots._STATE["bots"].values()))

    def test_team_sniper_unchanged(self):
        self.join(61)
        for b in bots._STATE["bots"].values():
            self.assertEqual(bots.gun_kind(b["gun"]), "sniper")


if __name__ == "__main__":
    unittest.main()
