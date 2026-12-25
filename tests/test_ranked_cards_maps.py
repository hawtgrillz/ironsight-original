# SPDX-License-Identifier: AGPL-3.0-only
"""(Dec 18, the owner's Ranked runs on one server: the game closed when the countdown ended). The Ranked Match and
Clan Match cards can be left locked (season_cards_closed) until the launcher's gamemode_info patch gives modes 48 and
35 map lists, and the Ranked Match vote can be held to the Ranked Match's own maps (ranked_map_pool): never a map
outside the lists the game's matching screen is given for these modes. Self-contained: every patch restored."""
from pathlib import Path
import random
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import clanqueue  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402

REC = lf.CONTENT_RECORD_SIZE


def keys(msg):
    if msg is None:
        return None
    out, off = [], 3
    for _ in range(msg[2]):
        out.append(struct.unpack_from("<H", msg, off)[0])
        off += 2 + REC
    return out


class Cards(unittest.TestCase):
    def setUp(self):
        self.settings = {"ranked": True}
        p = mock.patch.multiple(lf, match_settings=lambda: dict(self.settings), ranked_on=lambda: True,
                                clan_queue_on=lambda: True,
                                ranked_season=lambda now=None: {"index": 18, "start": 0, "end": 0})
        p.start()
        self.addCleanup(p.stop)

    def test_as_before_by_default(self):
        self.assertEqual(keys(lf.season_content_msg()), [7, 8, 9])
        self.settings["season_cards_closed"] = []
        self.assertEqual(keys(lf.season_content_msg()), [7, 8, 9])

    def test_ranked_and_clan_match_left_locked(self):
        self.settings["season_cards_closed"] = [8, 9]
        self.assertEqual(keys(lf.season_content_msg()), [7])           # Duel's card stays open
        self.settings["season_cards_closed"] = ["8"]
        self.assertEqual(keys(lf.season_content_msg()), [7, 9])
        self.settings["season_cards_closed"] = [7, 8, 9]
        self.assertIsNone(lf.season_content_msg())


class Maps(unittest.TestCase):
    def setUp(self):
        self.settings = {}
        p = mock.patch.object(lf, "match_settings", lambda: dict(self.settings))
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.dict(lf._MAP_OVERRIDE, {"map": 1016})          # Discovery: the owner's run A
        p.start()
        self.addCleanup(p.stop)
        state = random.getstate()
        self.addCleanup(random.setstate, state)
        random.seed(37)

    def offered(self, mode, n=300):
        seen = set()
        for _ in range(n):
            seen |= set(lf.vote_maps(mode))
        return seen

    def test_ranked_match_only_its_own_maps(self):
        self.settings["ranked_map_pool"] = True
        seen = self.offered(48)
        self.assertTrue(seen)
        self.assertLessEqual(seen, set(lf.RANKED_MATCH_MAPS))
        self.assertNotIn(1016, seen)                                    # Discovery
        self.assertLessEqual(seen, set(lf.PVP_MAPS.values()))
        self.assertTrue(all(lf.snd_map_ok(m) for m in seen))

    def test_ranked_match_as_before_without_the_setting(self):
        self.assertGreater(len(self.offered(48)), len(lf.RANKED_MATCH_MAPS))

    def test_clan_match_only_its_nine(self):
        seen = self.offered(35)
        self.assertTrue(seen)
        self.assertLessEqual(seen, set(clanqueue.MAPS))                 # gamemode_info.xml mode 35 random_map


if __name__ == "__main__":
    unittest.main()
