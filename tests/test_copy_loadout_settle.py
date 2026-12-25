# SPDX-License-Identifier: AGPL-3.0-only
"""Copy Loadout floods (Nov 8, a player through the owner). An equip right after another gets its plain answer; when the frames
stop, every gun they touched is put right once (_equip_settle)."""

import os
import struct
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from sightline_dev import login_flow as lf  # noqa: E402
from test_loadout_items import attach, equip, items, login, parts_of_kinds  # noqa: E402


def primary():
    """A primary no loadout holds by default (the AK-12 is in all ten)."""
    return next(u for u in items(0, 80) if lf._item_info(u)[1] == 0 and u not in lf.DEFAULT_WEAPONS)


class S:
    account_id = 4518
    launch_id = b"c" * 8


class Settle(unittest.TestCase):
    window = 0.5

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = lf.EQUIP_PATH, lf.match_settings, lf._push_aid
        lf.EQUIP_PATH = os.path.join(self.tmp.name, "equips.json")
        orig = self.saved[1]
        lf.match_settings = lambda: dict(orig(), equip_settle_seconds=self.window)
        self.pushed = []
        lf._push_aid = lambda aid, frames: self.pushed.extend(frames)
        self._forget()

    def tearDown(self):
        self._forget()
        lf.EQUIP_PATH, lf.match_settings, lf._push_aid = self.saved
        self.tmp.cleanup()

    def _forget(self):
        st = lf._EQUIP_SETTLE.pop(S.account_id, None)
        if st and st.get("timer") is not None:
            st["timer"].cancel()

    def _five_loadouts(self):
        """A player's: the same gun and parts in loadouts 5-9 (indexes 4-8)."""
        gun = primary()
        a, b = parts_of_kinds(2)
        for lo in range(4, 9):
            lf.equip_item(S(), equip(gun, lo))
            lf.equip_item(S(), attach(a, lo, 0, gun))
            lf.equip_item(S(), attach(b, lo, 1, gun))
        self._forget()
        return gun, a, b

    def test_a_copy_is_answered_plainly_then_settled_once(self):
        gun, a, b = self._five_loadouts()
        game = login(S.account_id)
        out = []
        # the copy into Loadout 10: the gun, then its two parts, ms apart
        out += lf.equip_item(S(), equip(gun, 9))            # the first one: as before
        first = len(out)
        out += lf.equip_item(S(), attach(a, 9, 0, gun))
        out += lf.equip_item(S(), attach(b, 9, 1, gun))
        self.assertEqual(len(out) - first, 2)              # just the two parts, no 57/55 steps
        game.feed(out)
        settle = lf._equip_settle(S.account_id)
        self.assertTrue(settle)
        self.assertEqual(settle, self.pushed)
        game.feed(settle)
        for lo in range(4, 10):
            self.assertEqual(game.parts(lo, gun), {0: a, 1: b}, lo)
        self.assertEqual(lf._equip_settle(S.account_id), [])      # once
        # one round of steps for the whole copy, not one per frame (a player:
        # 349 frames in 30 s): Loadouts 5-9 step aside once
        self.assertEqual([f[:1] for f in settle].count(b"\x57"), 5)
        self.assertLess(len(out) + len(settle), 3 * first)

    def test_the_timer_sends_it(self):
        self.window = 0.05
        gun, a, b = self._five_loadouts()
        lf.equip_item(S(), equip(gun, 9))
        lf.equip_item(S(), attach(a, 9, 0, gun))
        deadline = time.monotonic() + 2.0
        while not self.pushed and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertTrue(self.pushed)
        self.assertIn(b"\x57", [f[:1] for f in self.pushed])

    def test_slow_clicks_are_unchanged(self):
        gun, a, b = self._five_loadouts()
        lf._equip_burst(S.account_id, now=time.monotonic() - 10)   # the last click long ago
        out = lf.equip_item(S(), attach(a, 9, 0, gun))
        self.assertIn(b"\x57", [f[:1] for f in out])        # _parts_to straight away
        self.assertFalse(lf._EQUIP_SETTLE[S.account_id]["guns"])

    def test_off_without_the_setting(self):
        self.window = 0
        gun, a, b = self._five_loadouts()
        lf.equip_item(S(), equip(gun, 9))
        out = lf.equip_item(S(), attach(a, 9, 0, gun))
        self.assertIn(b"\x57", [f[:1] for f in out])
        self.assertNotIn(S.account_id, lf._EQUIP_SETTLE)

    def test_a_removed_gun_leaves_earlier_loadouts_their_parts(self):
        self.window = 0
        gun = primary()
        a, b = parts_of_kinds(2)
        for lo in (0, 2):
            lf.equip_item(S(), equip(gun, lo, 0))
            lf.equip_item(S(), attach(a if lo == 0 else b, lo, 0, gun))
        game = login(S.account_id)
        self.assertEqual(game.parts(0, gun), {0: a})
        out = lf.remove_equip(S(), b"\x57\x00" + struct.pack("<QBB", gun, 2, 0))
        game.feed(out)
        self.assertIsNone(game.parts(2, gun))                # gone from Loadout 3
        self.assertEqual(game.parts(0, gun), {0: a})         # Loadout 1 kept its part


if __name__ == "__main__":
    unittest.main()
