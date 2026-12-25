# SPDX-License-Identifier: AGPL-3.0-only
"""Late-match elites in Resource Takeover (Nov 15): with takeover_elites the match clock sets the least
rotation of the wave table (plain, blue, red, gold, holo sentinels), one
more every ELITE_STEP_S. takeover.due."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import takeover as tk  # noqa: E402

LIVE = 1000.0


class Elites(unittest.TestCase):
    def setUp(self):
        saved = dict(tk.S)
        self.addCleanup(lambda: (tk.S.clear(), tk.S.update(saved)))
        tk.reset(True, 1022)

    def next_group(self, at, step=tk.ELITE_STEP_S):
        tk.S["next_at"], tk.S["alive"] = at, {}
        return tk.due(at, LIVE, step)

    def test_off_the_table_in_order(self):
        tk.S["group"] = 1
        g = self.next_group(LIVE + 500.0, None)
        self.assertEqual(tk.S["group"], 2)
        self.assertEqual(g["zone"], "c")

    def test_early_in_the_match_nothing_changes(self):
        tk.S["group"] = 0
        self.next_group(LIVE + 60.0)
        self.assertEqual(tk.S["group"], 1)

    def test_the_clock_moves_to_the_tougher_rotation_same_place(self):
        tk.S["group"] = 1                                   # B of the plain rotation done
        g = self.next_group(LIVE + 2.5 * tk.ELITE_STEP_S)    # 5:00 in: red's rotation (8-11)
        self.assertEqual(tk.S["group"], 10)
        self.assertEqual(g["zone"], "c")
        self.assertEqual(g["msg"], tk.groups()[2]["msg"])
        self.assertTrue(all(r["prop"].endswith("_red") or r["prop"] in (tk.BOMBER, tk.REAPER)
                            for r in g["spawns"]))

    def test_never_back_and_never_past_the_table(self):
        tk.S["group"] = 20
        self.next_group(LIVE + 3 * tk.ELITE_STEP_S)          # already past red: on in order
        self.assertEqual(tk.S["group"], 21)
        tk.S["group"] = 2
        g = self.next_group(LIVE + 100 * tk.ELITE_STEP_S)
        self.assertEqual(tk.S["group"], 47)                  # the last Reaper group
        self.assertEqual(g["zone"], "e")


if __name__ == "__main__":
    unittest.main()
