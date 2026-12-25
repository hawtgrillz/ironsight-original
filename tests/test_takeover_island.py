# SPDX-License-Identifier: AGPL-3.0-only
"""Resource Takeover on Island (Dec 13: no sentinel points or sentinels on Island, the match fell back to
Team Deathmatch with the Takeover HUD). Island has its four zones now, and a Takeover map without zones is never picked."""
import unittest

from sightline_dev import login_flow, takeover


class TakeoverIsland(unittest.TestCase):
    def test_island_has_zones(self):
        self.assertTrue(takeover.has_map(1014))
        for z in "abce":
            self.assertIsNotNone(takeover.zone(1014, z))

    def test_every_listed_map_fits(self):
        for m in login_flow.mode_maps(login_flow.TAKEOVER_MODE):
            self.assertTrue(login_flow.map_fits_mode(login_flow.TAKEOVER_MODE, m), m)

    def test_zoneless_map_refused(self):
        saved = dict(takeover.DATA["maps"])
        try:
            takeover.DATA["maps"].pop("1014")
            self.assertFalse(login_flow.map_fits_mode(login_flow.TAKEOVER_MODE, 1014))
            self.assertNotIn(1014, login_flow.vote_maps(login_flow.TAKEOVER_MODE, count=20))
        finally:
            takeover.DATA["maps"].clear()
            takeover.DATA["maps"].update(saved)


if __name__ == "__main__":
    unittest.main()
