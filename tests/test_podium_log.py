# SPDX-License-Identifier: AGPL-3.0-only
"""The podium log of a Free For All end (Nov 14: a black
screen after some wins against bots only)."""
import unittest
from unittest import mock

from sightline_dev import bots, matchstate
from sightline_dev import login_flow as lf


class PodiumLog(unittest.TestCase):
    def test_the_top_three_and_their_characters(self):
        fake = {0x9001: {"id": 0x7F0000A1, "name": "[BOT] Noah", "block": None},
                0x9002: {"id": 0x7F0000A2, "name": "[BOT] Mia", "block": None},
                0x9003: {"id": 0x7F0000A3, "name": "[BOT] Liam", "block": None},
                0x9004: {"id": 0x7F0000A4, "name": "[BOT] Ava", "block": None}}
        ranks = {0x7F0000A1: (30, 3), 0x7F0000A2: (90, 9), 0x7F0000A3: (10, 1), 0x7F0000A4: (60, 6)}
        logged = []
        with mock.patch.dict(bots._STATE["bots"], fake, clear=True), \
                mock.patch.dict(matchstate.MATCH.players, {}, clear=True), \
                mock.patch.object(lf, "_ffa_rank", lambda pid: ranks.get(pid, (0, 0))), \
                mock.patch.object(lf, "_log_event", lambda ev, **kw: logged.append((ev, kw))):
            lf._log_podium(2, None)
        self.assertEqual(len(logged), 1)
        ev, kw = logged[0]
        self.assertEqual(ev, "podium")
        self.assertEqual([r["name"] for r in kw["top"]], ["[BOT] Mia", "[BOT] Ava", "[BOT] Noah"])
        self.assertTrue(all(r["bot"] and r["char"] is None for r in kw["top"]))


if __name__ == "__main__":
    unittest.main()
