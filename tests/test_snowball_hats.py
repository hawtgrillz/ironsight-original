# SPDX-License-Identifier: AGPL-3.0-only
"""Snowball's Christmas hats (Nov 11)."""
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf  # noqa: E402

HATS = {item for _base, item in lf.SNOWBALL_HATS}


class SnowballHats(unittest.TestCase):
    def setUp(self):
        self.settings = {}
        p = mock.patch.object(lf, "match_settings", lambda: dict(self.settings))
        p.start()
        self.addCleanup(p.stop)
        q = mock.patch.dict(lf._MATCH_INFO, {"started_at": 1234.5})
        q.start()
        self.addCleanup(q.stop)
        saved = lf.bots._STATE.get("bots")
        self.addCleanup(lf.bots._STATE.__setitem__, "bots", saved)
        lf.bots._STATE["bots"] = {}                 # (other tests' bots, not of this match)

    def block(self, char=1001):
        return {"char": (char, char, 0), "gear": [None, (1001, 15001, 0)] + [None] * 8}

    def test_a_hat_of_the_three_the_same_all_match(self):
        a = lf._snowball_hat(self.block(), ("pid", 41))["gear"][lf.HEAD_GEAR]
        self.assertIn(a[1], HATS)
        self.assertEqual(lf._snowball_hat(self.block(), ("pid", 41))["gear"][lf.HEAD_GEAR], a)
        picked = {lf._snowball_hat(self.block(), ("pid", n))["gear"][lf.HEAD_GEAR][1] for n in range(40)}
        self.assertEqual(picked, HATS)                          # all three come up

    def test_custom_characters_only(self):
        """Nov 11, a player: no hat on a named character (Valerie 5, ACE-01 39)."""
        for char in (1001, 2001, 3001):
            self.assertIn(lf._snowball_hat(self.block(char), ("pid", 41))["gear"][lf.HEAD_GEAR][1], HATS)
        for char in (5, 39):
            self.assertEqual(lf._snowball_hat(self.block(char), ("pid", 41))["gear"][lf.HEAD_GEAR], (1001, 15001, 0))

    def test_setting_off(self):
        self.settings["snowball_hats"] = False
        self.assertEqual(lf._snowball_hat(self.block(), ("pid", 41))["gear"][lf.HEAD_GEAR], (1001, 15001, 0))

    def test_bots_get_them_in_snowball(self):
        seen = []

        def rewrite(fn, only=None):
            seen.append(fn(("bot", only), self.block())["gear"][lf.HEAD_GEAR][1])
            return 1
        with mock.patch.object(lf, "_rewrite_bot_blocks", rewrite), \
                mock.patch.object(lf, "_class_pool", lambda profile: []), \
                mock.patch.object(lf, "_look_pool", lambda: []):
            lf.dress_bots("snowball", only=[0x2001, 0x2002])
            self.assertTrue(seen and all(h in HATS for h in seen))
            seen.clear()
            self.assertEqual(lf.dress_bots("rifle", only=[0x2001]), 0)  # not in other modes
            self.assertEqual(seen, [])


if __name__ == "__main__":
    unittest.main()
