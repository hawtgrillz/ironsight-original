# SPDX-License-Identifier: AGPL-3.0-only
"""Nov 20, a player (Resource Takeover): a report.
bots.reset_player tells login_flow (respawn_early event) when a dead player comes back before the mode's respawn_delay."""
from pathlib import Path
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import bots, login_flow as lf  # noqa: E402


class EarlyRespawn(unittest.TestCase):
    def setUp(self):
        saved = dict(bots._PLAYERS)
        self.addCleanup(lambda: (bots._PLAYERS.clear(), bots._PLAYERS.update(saved)))
        delay = bots.RESPAWN_DELAY_SECONDS
        self.addCleanup(setattr, bots, "RESPAWN_DELAY_SECONDS", delay)
        bots.RESPAWN_DELAY_SECONDS = 3.0
        self.events = []
        log = lf._log_event
        self.addCleanup(setattr, lf, "_log_event", log)
        lf._log_event = lambda ev, **kw: self.events.append((ev, kw))
        lf._EARLY_RESPAWNS.clear()

    def test_back_after_half_a_second_is_logged(self):
        bots._PLAYERS[0x7101] = {"team": 1, "dead": True, "dead_at": time.monotonic() - 0.5}
        bots.reset_player(0x7101)
        ev = [kw for e, kw in self.events if e == "respawn_early"]
        self.assertEqual(len(ev), 1)
        self.assertAlmostEqual(ev[0]["since"], 0.5, delta=0.2)
        self.assertEqual(ev[0]["delay"], 3.0)
        self.assertTrue(ev[0]["path"])

    def test_back_on_time_is_not(self):
        bots._PLAYERS[0x7102] = {"team": 1, "dead": True, "dead_at": time.monotonic() - 3.1}
        bots.reset_player(0x7102)
        self.assertFalse([e for e, _kw in self.events if e == "respawn_early"])

    def test_a_join_is_not(self):
        bots.reset_player(0x7103)
        self.assertFalse([e for e, _kw in self.events if e == "respawn_early"])


if __name__ == "__main__":
    unittest.main()
