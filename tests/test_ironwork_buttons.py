# SPDX-License-Identifier: AGPL-3.0-only
"""Ironwork's two platform buttons (Oct 29: no F prompt at either
panel all match). Every player's opening (tdm_maps.json reset) ended with a
recorded player's press of button 1 that never finished: button 1 switched
off, button 2 never switched on. And the map's ambient tape (built from
Secure Point rounds) played the round start again every 185 s, switching
button 2 off in the middle of a Team Deathmatch."""
import unittest

from sightline_dev import login_flow as lf
from sightline_dev import map_ambient


def names(msgs):
    return [m[2:2 + m[1]].decode("latin1") for m in msgs if m[:1] == b"\x98"]


class Ironwork(unittest.TestCase):
    def test_the_opening_presses_nothing(self):
        got = lf.tdm_map_reset(1008, 1)
        n = names(got)
        self.assertEqual(n[-1], "main_start_trg")
        self.assertIn("main_start_hide", n)                       # button 2 off at the start, as official
        for bad in ("main_tr_button1", "on_off_button_1on1", "start_wait_button_1f", "iw_dr_01_enter"):
            self.assertNotIn(bad, n)
        for m in got:
            if m[:1] == b"\x98":
                body = m[2 + m[1]:]
                self.assertEqual(body[:4], bytes(4), names([m]))   # nobody's press

    def test_no_round_start_every_185_s(self):
        times, msgs = map_ambient.schedule_for(1008)
        self.assertEqual(names([p for p, _ in msgs]), [])


if __name__ == "__main__":
    unittest.main()
