# SPDX-License-Identifier: AGPL-3.0-only
"""Nov 29: set_sight's path checks gave the same graph for the same map every match
(p50 ~200 ms at each match start); the result is kept per map (bots.NAV_PRUNED_KEPT) and a later match
gets a copy of it. "nav_prune_cache": false prunes every match again."""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots, login_flow  # noqa: E402

KEYS = ("nav_prune_cache", "climbs", "map_name", "sight3d", "nav_pockets", "audit", "jump_logs", "sight3d_error")


class NavPruneCache(unittest.TestCase):
    def setUp(self):
        saved_nav = dict(bots._NAV)
        saved_kept = list(bots._NAV_PRUNED)
        had = {k: k in bots._STATE for k in KEYS}
        old = {k: bots._STATE.get(k) for k in KEYS}

        def restore():
            bots._NAV.clear()
            bots._NAV.update(saved_nav)
            bots._NAV_PRUNED[:] = saved_kept
            for k in KEYS:
                if had[k]:
                    bots._STATE[k] = old[k]
                else:
                    bots._STATE.pop(k, None)
        self.addCleanup(restore)
        bots._NAV_PRUNED.clear()
        self.nav = login_flow._load_json_cached(login_flow.NAV_PATH, {})

    def load(self, name, cache=True):
        bots.set_nav(self.nav.get(name))
        bots._STATE["climbs"] = login_flow.map_climbs(name)      # (match_settings: can set the extras again)
        bots._STATE["map_name"] = name
        bots._STATE["nav_prune_cache"] = cache
        bots.set_sight(name)
        return json.dumps(dict(bots._NAV), sort_keys=True)

    def test_same_graph_as_a_fresh_prune(self):
        for name in ("tower", "rust"):
            fresh = self.load(name, cache=False)
            self.assertEqual([k for k, _o, _s in bots._NAV_PRUNED if k[0] == name], [])     # off: nothing kept
            first = self.load(name)
            self.assertEqual(len(bots._NAV_PRUNED), 1 if name == "tower" else 2)
            again = self.load(name)
            self.assertEqual(fresh, first)
            self.assertEqual(fresh, again)

    def test_a_match_changing_its_copy_leaves_the_kept_one(self):
        fresh = self.load("tower")
        bots._NAV["nodes"][0][1] += 999.0                          # the press / lift heights do this
        bots._NAV["edges"][0].append(0)
        self.assertEqual(self.load("tower"), fresh)

    def test_other_settings_are_another_entry(self):
        self.load("tower")
        bots._STATE["ramp_floor_check"], had = False, bots._STATE.get("ramp_floor_check", True)
        try:
            self.load("tower")
        finally:
            bots._STATE["ramp_floor_check"] = had
        self.assertEqual(len(bots._NAV_PRUNED), 2)

    def test_a_new_file_is_a_miss(self):
        self.load("tower")
        copy = json.loads(json.dumps(self.nav["tower"]))          # the file read again after a change
        bots._STATE["nav_prune_cache"] = True
        bots.set_nav(copy)
        bots.set_sight("tower")
        self.assertEqual(len(bots._NAV_PRUNED), 2)

    def test_the_setting(self):
        with open(bots.__file__, encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn('_STATE["nav_prune_cache"] = settings.get("nav_prune_cache", True) is not False', src)


if __name__ == "__main__":
    unittest.main()
