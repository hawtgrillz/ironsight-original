# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 17 (fix-reuse audit): Capture the Flag respawns added from Team Deathmatch points keep to the side rule
team_spawns got for Paloo (ctf.SIDE_RATIO), so Gas Station's NAF no longer respawns in the middle of the map."""

from pathlib import Path
import math
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import ctf, login_flow as lf  # noqa: E402

GAS = 1028
MIDDLE = [(3794, 2939), (3839, 2939), (3884, 2939)]


def respawns(settings):
    with mock.patch.object(lf, "match_settings", lambda: settings):
        return ctf.team_respawns(GAS, lf._all_tdm_points(GAS))


def near(pts, x, z):
    return any(math.hypot(p[0] - x, p[2] - z) < 5 for p in pts)


class GasStationRespawnSides(unittest.TestCase):
    def test_no_midfield_respawn(self):
        re = respawns({})
        self.assertTrue(re)
        for x, z in MIDDLE:
            self.assertFalse(near(re[0], x, z), (x, z))

    def test_every_added_point_clearly_on_its_side(self):
        re = respawns({})
        home = {t: ctf._obj(ctf.FLAG_TRIGGER[t], GAS)["pos"] for t in (0, 1)}
        base = ctf.team_spawns(GAS, lf._all_tdm_points(GAS))
        for t in (0, 1):
            for p in re[t]:
                if list(p) in [list(q) for q in base[t]]:
                    continue
                d_own = math.hypot(p[0] - home[t][0], p[2] - home[t][2])
                d_other = math.hypot(p[0] - home[1 - t][0], p[2] - home[1 - t][2])
                self.assertLessEqual(d_own, ctf.SIDE_RATIO * d_other, p)

    def test_setting_off_as_before(self):
        re = respawns({"ctf_respawn_side_rule": False})
        self.assertTrue(all(near(re[0], x, z) for x, z in MIDDLE))


if __name__ == "__main__":
    unittest.main()
