# SPDX-License-Identifier: AGPL-3.0-only
"""Search and Destroy's reset between rounds (Dec 18). On every map with both an official
S&D and an official Secure Point recording, S&D's reset between rounds is Secure Point's without its start_scp and
zone rows: the same rows in the same order (14 maps). Ironwork had no S&D reset between rounds (its rounds reset
nothing; snd_map_ok passed on its level-file plant spots); its Secure Point one is recorded, so its S&D one is those
rows."""
import json
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import snd  # noqa: E402

DEV = Path(__file__).resolve().parents[1] / "sightline_dev"
RECORDED_BOTH = ("1001", "1004", "1005", "1006", "1009", "1013", "1014", "1015", "1016", "1017", "1020", "1024",
                 "1025", "1028")
START = "c4c02348e414019394"
ZONES = ("c400000000403e8254", "c400000040403e8254", "c400000080403e8254")


def core(rows):
    return [h for h in rows if not h.startswith(START) and not h.startswith(ZONES)]


class SndRoundReset(unittest.TestCase):
    def setUp(self):
        self.scp = json.loads((DEV / "scp_maps.json").read_text(encoding="utf-8"))["maps"]
        self.rr = json.loads((DEV / "snd_round_reset.json").read_text(encoding="utf-8"))

    def test_the_rule_on_every_map_recorded_in_both(self):
        for m in RECORDED_BOTH:
            self.assertEqual(self.rr[m], core(self.scp[m]["round_reset"]), m)

    def test_ironwork_resets_between_rounds(self):
        self.assertEqual(self.rr["1008"], core(self.scp["1008"]["round_reset"]))
        self.assertEqual(len(self.rr["1008"]), 56)
        with mock.patch.dict(snd.S, {"map": "1008", "reset_rows": None}):
            rows = snd.map_reset()
        self.assertEqual(rows, [bytes.fromhex(h) for h in self.rr["1008"]])
        names = {r[2:2 + r[1]] for r in rows if r[0] == 0x98}
        self.assertIn(b"explosive_outline_1", names)                    # the bomb-site outlines come back

    def test_outposts_is_its_recorded_one_without_outlines(self):
        """(Dec 18) Outpost's 39 rows were assembled from its opening: its outline rows were byte for byte
        the opening's, which no recorded map's between-round ones are. outpost.lua sets init_trigger_restart_round
        "false", as Titan's, Oceanfront's and Bio Lab's do: none of them sends outlines between rounds."""
        self.assertEqual(self.rr["1011"], core(self.scp["1011"]["round_reset"]))
        tdm = json.loads((DEV / "tdm_maps.json").read_text(encoding="utf-8"))["maps"]
        for m in ("1001", "1007", "1011", "1015"):
            names = {bytes.fromhex(h)[2:2 + bytes.fromhex(h)[1]] for h in self.rr[m] if h.startswith("98")}
            self.assertFalse({n for n in names if n.startswith((b"explosive_outline", b"switch_outline"))}, m)
        for m, rows in self.rr.items():                  # nowhere are the between-round outlines the opening's
            opening = set((tdm.get(m) or {}).get("reset") or [])
            self.assertFalse([h for h in rows if h in opening and b"outline" in bytes.fromhex(h)[:40]], m)


if __name__ == "__main__":
    unittest.main()
