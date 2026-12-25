# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 23: a player who never picked drones has the game's start, Spy, Jammer and LaWS, in the lobby and in a match;
what they picked stays. Match setting "default_drones" (on). Patches only inside each test."""
import json
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from sightline_dev import login_flow as lf  # noqa: E402

AID = 990124
SPY, JAMMER, LAWS, CRAWLER, HYDRA = 5501, 5505, 5539, 5577, 5596


class Drones(unittest.TestCase):
    def setUp(self):
        self.settings = {}
        self.path = os.path.join(tempfile.mkdtemp(), "equips.json")
        for name, value in (("EQUIP_PATH", self.path), ("match_settings", lambda: self.settings),
                            ("_owned_uids", lambda a, *k: None)):
            p = mock.patch.object(lf, name, value)
            p.start()
            self.addCleanup(p.stop)
        lf._SAVED_EQUIPS.clear()
        self.addCleanup(lf._SAVED_EQUIPS.clear)

    def picked(self, **slots):
        with open(self.path, "w", encoding="utf-8") as fh:
            json.dump({str(AID): {f"c:{k[1]}": lf._equip_reply(0x0C, int(k[1]), 0, lf._uid_of_item(v)).hex()
                                  for k, v in slots.items()}}, fh)

    def lobby(self):
        lf._SAVED_EQUIPS.clear()
        out = {}
        for f in lf.saved_equips(AID):
            if f[:2] == b"\x55\x0c":
                out[f[2]] = lf._item_info(struct.unpack_from("<Q", f, 3)[0])[2]
        return out

    def match(self):
        lf._SAVED_EQUIPS.clear()
        d = lf.apply_equips({"drones": [(12, 5573, 0), (35, 5607, 0), (15, 5614, 0)]}, AID, 0)
        return [r[1] for r in d["drones"]]

    def test_never_picked(self):
        self.assertEqual(self.lobby(), {0: SPY, 1: JAMMER, 2: LAWS})
        self.assertEqual(self.match(), [SPY, JAMMER, LAWS])

    def test_picked_stays(self):
        self.picked(s0=HYDRA, s1=SPY, s2=JAMMER)
        self.assertEqual(self.lobby(), {0: HYDRA, 1: SPY, 2: JAMMER})
        self.assertEqual(self.match(), [HYDRA, SPY, JAMMER])

    def test_one_picked(self):
        self.picked(s1=HYDRA)
        self.assertEqual(self.match(), [SPY, HYDRA, LAWS])
        self.picked(s0=JAMMER)                       # never one drone twice
        got = self.match()
        self.assertEqual((got[0], len(set(got))), (JAMMER, 3))
        self.picked(s0=CRAWLER)                      # nor two kinds in one set
        self.assertEqual({lf._drone_attack(lf._uid_of_item(i)) for i in self.match()}, {lf._drone_attack(lf._uid_of_item(self.match()[0]))})

    def test_off(self):
        self.settings["default_drones"] = False
        self.assertEqual(self.lobby(), {})
        self.assertEqual(self.match(), [5573, 5607, 5614])


if __name__ == "__main__":
    unittest.main()
