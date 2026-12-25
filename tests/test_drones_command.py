# SPDX-License-Identifier: AGPL-3.0-only
"""!drones on the test server (Nov 10, the owner):
every drone slot of the player's class ready to call at once, used ones too."""
import os
import struct
import sys
import time
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import drones, login_flow as lf  # noqa: E402
from tests.test_name_change import S, said  # noqa: E402

AID, ENT, LAUNCH = 0x5201, 0x4101, b"D" * 16


class DronesCommand(unittest.TestCase):
    def setUp(self):
        self.ms = {"drones_command": True}
        self.sent = []
        self.player = SimpleNamespace(entity=ENT, account_id=AID, launch_id=LAUNCH)
        self.saved = (lf.match_settings, lf._player_of, lf._broadcast, lf._player_score, lf._log_event)
        lf.match_settings = lambda: self.ms
        lf._player_of = lambda s: self.player
        lf._broadcast = lambda msgs: self.sent.extend(msgs)
        lf._player_score = lambda e: 0
        lf._log_event = lambda *a, **k: None
        lf._round_clock[LAUNCH] = time.monotonic()
        lf._finished.discard(LAUNCH)
        # a Hydra (35), a UAV (1) and the Metal Reaper (14); nothing charged yet
        drones.join(ENT, [(35, 5535, 7), (1, 5501, 8), (14, 5514, 9)], now=time.monotonic())

    def tearDown(self):
        (lf.match_settings, lf._player_of, lf._broadcast, lf._player_score, lf._log_event) = self.saved
        lf._round_clock.pop(LAUNCH, None)
        drones._P.pop(ENT, None)

    def chat(self, text):
        return lf.chat_command(S(AID), b"\x00\x00" + lf._chat_wstr(text), lambda s: "Alice")

    def test_every_slot_ready_and_the_game_told(self):
        self.assertEqual(drones.ready(ENT, 0), [0, 0, 0])
        drones._P[ENT]["used"][2] = True                    # the Reaper called already
        out = self.chat("!drones")
        self.assertEqual(said(out), "Every drone slot is ready.")
        self.assertEqual(drones.ready(ENT, 0), [1, 1, 1])
        c9 = [m for m in out if m[:1] == b"\xc9"]
        self.assertEqual(len(c9), 1)
        for i in range(3):                                   # full points, not used
            pts, ms, used = struct.unpack_from("<HIB", c9[0], 1 + 7 * i)
            self.assertEqual((ms, used), (0, 0))
            self.assertGreaterEqual(pts, drones.call_cost(drones._P[ENT], drones._P[ENT]["slots"][i]["drone"]))
        d2 = [m for m in self.sent if m[:1] == b"\xd2"]
        self.assertEqual(d2, [b"\xd2\x00" + struct.pack("<I", AID) + bytes([1, 1, 1])])

    def test_not_a_slot_whose_drone_is_still_out(self):
        """A player: several placed drones of one kind at once: one of each."""
        drones._P[ENT]["used"] = [True, True, False]
        drones._OBJ[0x7A01] = {"owner": ENT, "slot": 0, "drone": 35, "called": True}   # the Hydra is out
        try:
            out = self.chat("!drones")
        finally:
            drones._OBJ.pop(0x7A01, None)
        self.assertIn("except the one still out", said(out))
        self.assertEqual(drones.ready(ENT, 0), [0, 1, 1])

    def test_only_where_it_is_on(self):
        self.ms = {}
        out = self.chat("!drones")
        self.assertIn("only works on the test servers", said(out))
        self.assertEqual(drones.ready(ENT, 0), [0, 0, 0])
        self.assertEqual(self.sent, [])

    def test_not_before_the_match_starts(self):
        lf._round_clock.pop(LAUNCH, None)
        self.assertIn("match that has started", said(self.chat("!drone")))
        self.assertEqual(drones.ready(ENT, 0), [0, 0, 0])

    def test_listed_in_help_on_bug_hunters_only(self):
        self.assertTrue("!drones" in said(lf.help_lines(AID)))
        self.ms = {}
        self.assertFalse("!drones" in said(lf.help_lines(AID)))


if __name__ == "__main__":
    unittest.main()
