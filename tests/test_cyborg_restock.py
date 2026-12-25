# SPDX-License-Identifier: AGPL-3.0-only
"""More Cyborg loot through the round (Nov 28):
every login_flow.RESTOCK_EVERY_S after the first cyborg, up to RESTOCK_WAVES times, magazines and grenades at
random path points, and a Server line to the living humans ("cyborg_restock")."""

from pathlib import Path
import random
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import cyborg, login_flow, matchstate  # noqa: E402

bots = login_flow.bots


class Restock(unittest.TestCase):
    def setUp(self):
        self.saved = (dict(cyborg.S), dict(bots._NAV))
        drops, items = dict(bots._DROPS), dict(bots._DROP_ITEMS)

        def put_back():                      # the items laid here would answer a later test's pickup
            bots._DROPS.clear(); bots._DROPS.update(drops)
            bots._DROP_ITEMS.clear(); bots._DROP_ITEMS.update(items)
        self.addCleanup(put_back)
        cyborg.reset(True)
        cyborg.S["first_at"] = 100.0
        bots._NAV["nodes"] = [[x * 1000.0, 0.0, 0.0] for x in range(-10, 11)]
        matchstate.MATCH.players.clear()
        self.human = matchstate.Player(b"H" * 16, 11, "h", 0x2401, 0)
        matchstate.MATCH.players[self.human.launch_id] = self.human
        bots._PLAYERS[0x2401] = {"pos": [0.0, 0.0, 0.0], "team": 1}
        self.humans = [("player", 0x2401, ("pid", 11))]
        self.settings = {"cyborg_loot": True}
        self.sent, self.pushed = [], []
        self.patches = [mock.patch.object(login_flow, "_broadcast", lambda msgs: self.sent.extend(msgs)),
                        mock.patch.object(login_flow, "_push_tcp", lambda p, msgs: self.pushed.append((p, msgs))),
                        mock.patch.object(login_flow, "_log_event", lambda *a, **k: None),
                        mock.patch.object(login_flow, "match_settings", lambda: dict(self.settings))]
        for pt in self.patches:
            pt.start()

    def tearDown(self):
        for pt in self.patches:
            pt.stop()
        bots._PLAYERS.pop(0x2401, None)
        matchstate.MATCH.players.clear()
        cyborg.S.clear(); cyborg.S.update(self.saved[0])
        bots._NAV.clear(); bots._NAV.update(self.saved[1])

    def test_waves_on_their_clock(self):
        due = login_flow._cyborg_restock_due
        self.assertFalse(due(100.0 + login_flow.RESTOCK_EVERY_S - 1))
        self.assertTrue(due(100.0 + login_flow.RESTOCK_EVERY_S))
        login_flow._cyborg_restock(self.humans, 160.0, random.Random(1))
        self.assertFalse(due(100.0 + login_flow.RESTOCK_EVERY_S + 5))
        self.assertTrue(due(100.0 + 2 * login_flow.RESTOCK_EVERY_S))
        for _ in range(login_flow.RESTOCK_WAVES):
            login_flow._cyborg_restock(self.humans, 0.0, random.Random(2))
        self.assertFalse(due(100.0 + 99 * login_flow.RESTOCK_EVERY_S))      # RESTOCK_WAVES at most

    def test_items_and_a_line(self):
        login_flow._cyborg_restock(self.humans, 160.0, random.Random(1))
        self.assertEqual(len(self.sent), login_flow.RESTOCK_MIN_MAGS + login_flow.RESTOCK_MIN_NADES)
        self.assertTrue(all(m[:2] == b"\xb1\x06" for m in self.sent))
        self.assertEqual(len(self.pushed), 1)

    def test_off(self):
        self.settings["cyborg_restock"] = False
        self.assertFalse(login_flow._cyborg_restock_due(1e6))
        self.settings = {}
        self.assertFalse(login_flow._cyborg_restock_due(1e6))                # no loot in the mode: nothing more


if __name__ == "__main__":
    unittest.main()
