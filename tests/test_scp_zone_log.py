# SPDX-License-Identifier: AGPL-3.0-only
"""scp_zone lines (Nov 26, Dam: 'Contesting' with only dead enemy bodies in the zone): who
the server counts in the zone, each time that changes, with team, HP and where from the centre."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots, scp  # noqa: E402


class ZoneLog(unittest.TestCase):
    def setUp(self):
        saved_s, saved_b, saved_p, hook = dict(scp.S), dict(bots._STATE["bots"]), dict(bots._PLAYERS), scp.EVENT_HOOK

        def restore():
            scp.S.clear(); scp.S.update(saved_s)
            bots._STATE["bots"].clear(); bots._STATE["bots"].update(saved_b)
            bots._PLAYERS.clear(); bots._PLAYERS.update(saved_p)
            scp.EVENT_HOOK = hook
        self.addCleanup(restore)
        self.lines = []
        scp.EVENT_HOOK = lambda **kw: self.lines.append(kw)
        scp.S.clear()
        scp.S.update(map=1009, site="a", zone={"state": 1, "user_data": 1, "conflict": False})
        bots._STATE["bots"].clear()
        bots._PLAYERS.clear()

    def test_a_line_per_change(self):
        c = scp.map_data().get("zones", {})["a"]["pos"]
        bots._STATE["bots"][0x2001] = {"team": 0, "hp": 0, "pos": [c[0] + 100, c[1], c[2]]}
        inside = {0x2001: (0, 0x5C001)}
        scp._log_inside(inside, scp.S["zone"], "update")
        scp._log_inside(inside, scp.S["zone"], "update")              # nothing changed: no line
        self.assertEqual(len(self.lines), 1)
        row = self.lines[0]["inside"][0]
        self.assertEqual(row[:6], [0x2001, 0x5C001, 0, 0, "bot", True])
        self.assertEqual(row[6:], [100, 0, 0])
        scp._log_inside({}, scp.S["zone"], "death 0x2001")
        self.assertEqual(len(self.lines), 2)


if __name__ == "__main__":
    unittest.main()
