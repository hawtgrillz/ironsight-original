# SPDX-License-Identifier: AGPL-3.0-only
"""Nov 7, a player: a Team Deathmatch on Ironwork reached 100 for one
team; 350 ms later, with the end screens on their way, a kill still counted,
the other team reached 100 as well and the match ended a draw. Official: no
KillPlayer after the 3b 0e in 137 of 137 TDM matches. Once the match is
decided, hits do nothing and late kills score nothing."""
import struct
import time
import unittest

from sightline_dev import bots


class EndFreeze(unittest.TestCase):
    def setUp(self):
        self.saved = {k: bots._STATE.get(k) for k in ("finished", "end_freeze", "score", "bots")}
        self.addCleanup(bots._STATE.update, self.saved)
        bots._STATE["score"] = {0: 99, 1: 99}
        bots._STATE["end_freeze"] = True
        bots._STATE["bots"] = {0x6001: {"id": struct.pack("<I", 0x6001), "team": 0, "hp": 100.0,
                                        "pos": [0, 0, 0], "last": time.monotonic()}}

    def hit(self):
        h = bytearray(60)
        h[0] = 0x90
        struct.pack_into("<IIH", h, 1, 0x6001, 0x7001, 1)
        return bytes(h)

    def test_a_decided_match_takes_no_more_points(self):
        bots._STATE["finished"] = False
        bots._add_team_point(1)
        self.assertEqual(bots._STATE["score"], {0: 99, 1: 100})
        bots._STATE["finished"] = True
        bots._add_team_point(0)
        self.assertEqual(bots._STATE["score"], {0: 99, 1: 100})      # not a 100-100 draw

    def test_hits_on_bots_do_nothing_once_it_is_decided(self):
        bots._STATE["finished"] = True
        sent = []
        self.assertTrue(bots.on_hit(self.hit(), sent.extend))
        self.assertEqual(bots._STATE["bots"][0x6001]["hp"], 100.0)
        self.assertEqual(sent, [])

    def test_the_old_way_is_a_setting_away(self):
        bots._STATE["finished"] = True
        bots._STATE["end_freeze"] = False
        bots._add_team_point(0)
        self.assertEqual(bots._STATE["score"], {0: 100, 1: 99})


if __name__ == "__main__":
    unittest.main()
