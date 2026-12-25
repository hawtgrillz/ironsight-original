# SPDX-License-Identifier: AGPL-3.0-only
"""A refused room Start answered at once with the game's own "no" (Nov 19): StartGame 50 with
result 0x421 (the client's handler 0x1402d84e0 shows popup msg0010179) instead of nothing, which left the game's
wait popup to say "Time out" after 10 s. match_settings "room_start_popup": True, or a list of account ids; off
by default until the launcher with the text that fits both cases is public."""

from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from sightline_dev import custom_rooms as cr  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402

from test_room_join import A, B, InTheRoom, start  # noqa: E402

NO = b"\x50" + struct.pack("<I", 0x421)


class Popup(InTheRoom):
    def popup(self, on=True):
        self.settings = dict(self.settings, room_start_popup=on)

    def test_the_message_is_startgame_result_0x421(self):
        self.assertEqual(lf.START_REFUSED, NO)
        self.assertEqual(len(NO), 5)

    def test_off_by_default(self):
        cr.update(A, mode=101)                                  # the Gun Range: refused
        self.assertEqual(lf.room_start(self.s[A], start), [])

    def test_gun_range_refused_at_once(self):
        self.popup()
        cr.update(A, mode=101)
        self.assertEqual(lf.room_start(self.s[A], start), [NO])
        self.assertTrue(self.s[A].got)                          # the chat says why, as before
        self.assertNotIn(NO, self.s[B].got)                     # the others had no wait popup

    def test_not_ready(self):
        self.popup()
        self.settings = dict(self.settings, room_start_all_ready=True)
        out = lf.room_start(self.s[A], start)
        self.assertEqual(out[-1], NO)
        self.assertIn("Bravo".encode("utf-16-le"), out[0])

    def test_map_without_the_mode(self):
        self.popup()
        cr.update(A, mode=53, map=1019)                         # Capture the Flag on Tower
        self.assertEqual(lf.room_start(self.s[A], start), [NO])

    def test_no_free_slot(self):
        self.popup()
        self.addCleanup(setattr, lf, "_running_mode", lf._running_mode)
        lf._running_mode = lambda launch: 5
        self.assertEqual(lf.room_start(self.s[A], start), [NO])

    def test_a_list_of_accounts(self):
        cr.update(A, mode=101)
        self.popup([B])
        self.assertEqual(lf.room_start(self.s[A], start), [])
        self.popup([A])
        self.assertEqual(lf.room_start(self.s[A], start), [NO])

    def test_a_started_match_and_a_members_ready_are_unchanged(self):
        self.popup()
        out = lf.room_start(self.s[B], start)                   # a member's Start = Ready: no wait popup there
        self.assertNotIn(NO, out)
        self.assertEqual(lf.room_start(self.s[A], start), [start(A)])


if __name__ == "__main__":
    unittest.main()
