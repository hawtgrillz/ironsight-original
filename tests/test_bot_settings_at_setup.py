# SPDX-License-Identifier: AGPL-3.0-only
"""The match's settings reach the bots before the map's paths are prepared (Dec 18;
login_flow._setup_bots, match setting "bot_settings_at_setup", off by default).

bots.set_extras ran only at round_start, after _setup_bots had prepared the paths (set_sight): the path settings
(nav_ground_drops, nav_edge_pull, nav_pocket_max_maps, nav_air_up_maps ...) were the previous match's, or the
defaults in a server's first match. nav_ground_drops was on in main and still Mart's drop end (793, 433, -3541)
stayed 146 cm over its floor: the bot_air reports at Mart's and Observatory's drops."""
from pathlib import Path
import math
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import bots  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402

ROOT = Path(__file__).resolve().parents[1] / "sightline_dev"
HAVE = (ROOT / "map_nav.json").exists() and (ROOT / "map_sight").is_dir()
import json  # noqa: E402
# the original copy's settings carry the main servers' path settings (its recorded routes hold this drop)
ORIGINAL = json.loads((ROOT / "original_settings.json").read_text()) if (ROOT / "original_settings.json").exists() else {}
LOW = (793, 433, -3541)          # Mart: the drop's low end, recorded mid-jump
FLOOR_Y = 288.0                  # its floor (287.5 in the sight grid)


class _Stop(Exception):
    pass


def setup_mart(settings):
    """login_flow._setup_bots for Mart up to the paths (set_sight), from a state with the setting unset."""
    s = dict(ORIGINAL, **settings, nav_prune_cache=False)
    s.setdefault("bot_settings_at_setup", False)
    bots.set_extras({})                      # a server's first match: nothing read yet
    lf._NAV_MERGED.clear()
    seen = {}

    def stop():
        seen["ground_drops"] = bots._STATE.get("nav_ground_drops")
        seen["dropped"] = list(bots._STATE.get("nav_ground_dropped") or [])
        seen["nodes"] = [list(n) for n in bots._NAV.get("nodes") or []]
        raise _Stop

    with mock.patch.object(lf, "match_settings", lambda: s), \
            mock.patch.object(lf, "current_map", lambda: lf.PVP_MAPS["mart"]), \
            mock.patch.object(lf, "_set_vault_panes", stop):
        try:
            lf._setup_bots([], 0)
        except _Stop:
            pass
    return seen


def low_end(nodes):
    n = min(nodes, key=lambda n: math.hypot(n[0] - LOW[0], n[2] - LOW[2]))
    assert math.hypot(n[0] - LOW[0], n[2] - LOW[2]) <= 30.0, n
    return n


@unittest.skipUnless(HAVE, "no path or sight data here")
class SettingsAtSetup(unittest.TestCase):
    def tearDown(self):
        lf._NAV_MERGED.clear()
        bots.set_walkgrid(None)
        bots.set_nav(None)
        bots._STATE["climbs"] = None
        bots._STATE["map_name"] = None
        bots.set_extras({})

    def test_off_as_before(self):
        # (Dec 21: the original copy these settings start from has it on)
        seen = setup_mart({"nav_ground_drops": True, "bot_settings_at_setup": False})
        self.assertFalse(seen["ground_drops"])          # the paths were made without it
        self.assertEqual(seen["dropped"], [])
        self.assertAlmostEqual(low_end(seen["nodes"])[1], LOW[1], delta=5)

    def test_on_paths_get_the_match_settings(self):
        seen = setup_mart({"nav_ground_drops": True, "bot_settings_at_setup": True})
        self.assertTrue(seen["ground_drops"])
        self.assertEqual(len(seen["dropped"]), 1)
        self.assertAlmostEqual(low_end(seen["nodes"])[1], FLOOR_Y, delta=5)

    def test_on_with_drops_off_changes_nothing(self):
        seen = setup_mart({"nav_ground_drops": False, "bot_settings_at_setup": True})
        self.assertFalse(seen["ground_drops"])
        self.assertEqual(seen["dropped"], [])
        self.assertAlmostEqual(low_end(seen["nodes"])[1], LOW[1], delta=5)


if __name__ == "__main__":
    unittest.main()
