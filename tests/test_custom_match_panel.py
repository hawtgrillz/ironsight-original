# SPDX-License-Identifier: AGPL-3.0-only
"""The results' gun panel and the numbers after a custom room's match (Dec 26, a tester)."""
import struct
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sightline_dev import login_flow as lf, weaponrec as wr  # noqa: E402

AID, GUN, OLD = 4711, 9, 20
BASE = lf.progress.data()["weapons"][str(GUN)]["base"]


class CustomMatchPanel(unittest.TestCase):
    def setUp(self):
        self.player = types.SimpleNamespace(account_id=AID, launch_id=b"P" * 16, entity=0x401)
        self.sent = []
        for name, value in (("match_settings", lambda: {"progression": {"accounts": "all"}}),
                            ("_boost_clock_stop", lambda a: None), ("_in_pug_room", lambda a: False),
                            ("_log_event", lambda *a, **k: None), ("_log_progress", lambda *a: None),
                            ("progress_change", lambda a, op, args: self.sent.append((op, args)) or {}),
                            ("_panel_guns", lambda a: {g: lf.progress.data()["weapons"][str(g)]["base"] for g in (GUN, OLD)}),
                            ("loadout_block", lambda a: b""),
                            ("parse_loadout_block", lambda b, at: ({"weapons": [[(GUN, BASE, 0)]]}, 0))):
            p = mock.patch.object(lf, name, value)
            p.start()
            self.addCleanup(p.stop)
        lf._CUSTOM_MATCH.add(AID)
        self.addCleanup(lf._CUSTOM_MATCH.discard, AID)
        self.addCleanup(lf._LAST_WEAPON_STATS.pop, AID, None)
        self.addCleanup(lf.bots._STATE.pop, "pug_match", None)
        for x in (lf._PROG_JOIN, lf._PROG_RESULTS):
            x.pop(AID, None)
        wr.drop(AID)
        for i in range(8):                                  # 8 shots, 2 hit
            if i in (0, 5):
                wr.hit(AID, GUN, 0 if i else 2)
            wr.shot(AID, GUN)
        wr.kill(AID, GUN)

    def panel(self):
        return struct.unpack_from("<HHHH", lf.view_stats(AID, b""), 1)      # item, shots, hits, kills

    def test_a_custom_room(self):
        lf._award_progress(self.player, True)
        self.assertEqual(self.panel(), (BASE, 8, 2, 1))
        self.assertEqual(self.sent, [])                     # still no progress
        self.assertEqual(wr.take(AID), {})



if __name__ == "__main__":
    unittest.main()
