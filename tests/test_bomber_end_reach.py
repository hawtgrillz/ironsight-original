# SPDX-License-Identifier: AGPL-3.0-only
"""(Dec 13; trinitium they can't pick up) a bomber at the end of its route, as close as its
paths get, goes off within BOMBER_END_REACH (bots._bomber_at_end; match_settings "takeover_bomber_end_reach")."""
import os
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from sightline_dev import bots  # noqa: E402

NAV = {"nodes": [[0.0, 0.0, 0.0], [1000.0, 0.0, 0.0]], "edges": [[1], [0]]}


class AtEnd(unittest.TestCase):
    def setUp(self):
        p = mock.patch.dict(bots._NAV, NAV, clear=True)
        p.start(); self.addCleanup(p.stop)
        st = mock.patch.dict(bots._STATE, {"bomber_end_reach": bots.BOMBER_END_REACH})
        st.start(); self.addCleanup(st.stop)

    def test_on_its_last_point_with_the_player_3m_off(self):
        bot = {"pos": [20.0, 0.0, 0.0]}
        self.assertTrue(bots._bomber_at_end(bot, [0], [300.0, 0.0, 0.0], bots.BOMBER_RISE))
        self.assertTrue(bots._bomber_at_end(bot, [], [300.0, 0.0, 0.0], bots.BOMBER_RISE))

    def test_not_while_its_route_goes_on_or_too_far(self):
        bot = {"pos": [20.0, 0.0, 0.0]}
        self.assertFalse(bots._bomber_at_end(bot, [0, 1], [300.0, 0.0, 0.0], bots.BOMBER_RISE))
        self.assertFalse(bots._bomber_at_end(bot, [0], [500.0, 0.0, 0.0], bots.BOMBER_RISE))     # 4.8 m
        self.assertFalse(bots._bomber_at_end(bot, [0], [300.0, 400.0, 0.0], bots.BOMBER_RISE))   # a floor up
        far = {"pos": [400.0, 0.0, 0.0]}                                                          # still on its way
        self.assertFalse(bots._bomber_at_end(far, [1], [600.0, 0.0, 0.0], bots.BOMBER_RISE))

    def test_off(self):
        bots._STATE["bomber_end_reach"] = 0
        self.assertFalse(bots._bomber_at_end({"pos": [0.0, 0.0, 0.0]}, [], [300.0, 0.0, 0.0], bots.BOMBER_RISE))

    def test_bomber_go_blasts_at_the_end(self):
        bot = {"pos": [0.0, 0.0, 0.0], "hp": 100, "armed_at": 0.0}
        with mock.patch.object(bots, "_melee_route", lambda b, t: [0]), \
                mock.patch.object(bots, "_bomber_blast", mock.Mock(return_value=1)) as blast, \
                mock.patch.object(bots, "_trigger", lambda *a, **k: None):
            bots._bomber_go(7, bot, "player", 9, [300.0, 0.0, 0.0], time.monotonic(), [], [], lambda m: None)
            self.assertEqual(blast.call_count, 1)
            bot["armed_at"] = time.monotonic() + 60                         # not armed yet: it waits
            bots._bomber_go(7, bot, "player", 9, [300.0, 0.0, 0.0], time.monotonic(), [], [], lambda m: None)
            self.assertEqual(blast.call_count, 1)
            self.assertEqual(bot["path"], [0])


class CoinStays(unittest.TestCase):
    def test_a_touch_that_does_not_count_leaves_the_coin(self):
        from sightline_dev import takeover as tk
        saved = {k: v for k, v in tk.S.items()}
        self.addCleanup(lambda: (tk.S.clear(), tk.S.update(saved)))
        tk.reset(True)
        tk.drop(5, [0, 0, 0], 0.0)
        self.assertFalse(tk.picked(5, None))           # taken for neither side: it stays
        self.assertIn(5, tk.S["drops"])
        self.assertTrue(tk.picked(5, 1))
        self.assertNotIn(5, tk.S["drops"])


if __name__ == "__main__":
    unittest.main()
