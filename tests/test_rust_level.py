# SPDX-License-Identifier: AGPL-3.0-only
"""Rust's Search and Destroy and Secure Point against its level files (Dec 18; 100% list "rest on one replay or none"; map_rust.wpg from the game install). rust.trg is empty (22 bytes) and rust.lua
holds only the barrier size, so Rust runs no map chain: its S&D reset between rounds is the plain maps' 39 rows,
byte for byte the rows Observatory, Cloud 9, Haruyama, Gas Station and Tower sent. Its desks stand on rust.bsn's
snd_tar_a / snd_tar_b, its plant chains name the level's inst_a_s / inst_a_lp / inst_b_s / inst_b_lp, its bomb lies on
snd_bomb (test_scp_level_data), its plant spots are inside bombsite_a / b and its Secure Point zones are scp_a / b / c
(test_level_data_tower_outpost_rust)."""
import json
import math
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

DEV = Path(__file__).resolve().parents[1] / "sightline_dev"
SND_TAR = {"a": (-3649.6, 607.0, 877.0), "b": (775.0, 1226.8, -525.0)}          # rust.bsn
LEVEL_OBJECTS = {"inst_a_s", "inst_a_lp", "inst_b_s", "inst_b_lp"}               # rust.bsn nodes


def load(name):
    d = json.loads((DEV / name).read_text(encoding="utf-8"))
    return d.get("maps", d)


class RustLevel(unittest.TestCase):
    def test_between_rounds_is_the_plain_maps_reset(self):
        rr = load("snd_round_reset.json")
        self.assertEqual(len(rr["1022"]), 39)
        for m in ("1004", "1005", "1025", "1028", "1019"):
            self.assertEqual(rr["1022"], rr[m], m)

    def test_desks_on_the_levels_targets(self):
        desks = load("snd_desks.json")["1022"]
        for i, k in enumerate(("a", "b")):
            self.assertLessEqual(math.dist(desks[i][:3], SND_TAR[k]), 1.0, k)

    def test_plant_chains_name_the_levels_objects(self):
        chains = json.dumps(load("snd_map_triggers.json")["1022"])
        for o in LEVEL_OBJECTS:
            self.assertIn(o, chains)


if __name__ == "__main__":
    unittest.main()
