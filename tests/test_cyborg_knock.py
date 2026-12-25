# SPDX-License-Identifier: AGPL-3.0-only
"""Cyborg's knocked-down humans (Dec 8; gamemode_cyb.lua enable_revive "true",
revive_count 1): a human's lethal hit knocks them down, a human beside them
gets them up once a match, the next lethal hit kills; cyborgs never go down.
Uses the knock code of Team Battle Royale (test_knock_down)."""

from pathlib import Path
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_knock_down import KnockDown, A, B, ENEMY, login_flow, bots  # noqa: E402

cyborg = login_flow.cyborg


class CyborgKnock(KnockDown):
    def setUp(self):
        super().setUp()
        for p in (self.a, self.b, self.e):
            login_flow._match_mode[p.launch_id] = cyborg.MODE
        self.settings["knock_down_modes"] = [cyborg.MODE]
        self.saved_cyborg = dict(cyborg.S)
        cyborg.reset(True)
        cyborg.S["first_at"] = time.monotonic() - 30.0
        cyborg.S["roles"][bots._stat_key(ENEMY)] = cyborg.ROLE_FIRST

    def tearDown(self):
        cyborg.S.clear()
        cyborg.S.update(self.saved_cyborg)
        super().tearDown()

    def revive_a(self):
        bots._PLAYERS[B]["pos"] = [100.0, 0.0, 50.0]
        t = time.monotonic()
        login_flow._knock_tick(t)
        login_flow._knock_tick(t + 3.2)
        bots._PLAYERS[B]["pos"] = [5000.0, 0.0, 0.0]
        bots._STATE.pop("knock_tick_at", None)
        bots._PLAYERS[A]["protected_until"] = 0.0       # (groggy_no_damage_time is long over in a game)

    # the KnockDown tests run again in Cyborg; these are its own
    def test_a_human_is_revived_once_a_match(self):
        self.hit(self.a)
        self.assertTrue(bots._PLAYERS[A].get("knocked"))
        self.revive_a()
        self.assertFalse(bots._PLAYERS[A].get("knocked"))
        self.assertEqual(cyborg.S["revived"].get(bots._stat_key(A)), 1)
        out = self.hit(self.a)
        self.assertTrue(any(m[:2] == b"\xae\x00" for m in out))      # out of revives: the kill
        self.assertTrue(bots._PLAYERS[A]["dead"])

    def test_the_count_is_a_setting(self):
        self.settings["cyborg_revive_count"] = 2
        self.hit(self.a)
        self.revive_a()
        out = self.hit(self.a)
        self.assertIn(bots.knock_msg(A, ENEMY, 18), out)

    def test_a_cyborg_is_never_knocked(self):
        cyborg.S["roles"][bots._stat_key(A)] = cyborg.ROLE_CYBORG
        out = self.hit(self.a)
        self.assertFalse(any(m[:2] == b"\xae\x01" for m in out))
        self.assertTrue(any(m[:2] == b"\xae\x00" for m in out))

    def test_a_new_match_gives_the_revive_back(self):
        cyborg.note_revived(bots._stat_key(A))
        self.assertFalse(cyborg.knock_ok(bots._stat_key(A)))
        cyborg.reset(True)
        self.assertTrue(cyborg.knock_ok(bots._stat_key(A)))


if __name__ == "__main__":
    unittest.main()
