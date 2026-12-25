# SPDX-License-Identifier: AGPL-3.0-only
"""Nov 17 (p: the starter K2C in a match instead of the gun picked):
every such fallback is logged with its reason."""
import os
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402

K2C = lf.PROGRESSION_DEFAULT_WEAPONS[0]
AK = 0x10000099


def equip(lo, uid):
    return (b"\x55\x00" + bytes([lo, 0xFF]) + struct.pack("<Q", uid)).hex()


class StarterFallback(unittest.TestCase):
    def setUp(self):
        lf._STARTER_NOTED.clear()

    def run_note(self, saved, owned, locked=frozenset(), weapon0=None, lo=2):
        d = {"weapons": [weapon0 if weapon0 is not None else [("ref", 0, K2C), 1, []]] + [None] * 12}
        logged = []
        with mock.patch.object(lf, "_ref_for", side_effect=lambda uid: ("ref", 0, uid)), \
                mock.patch.object(lf, "_load_json_cached", return_value={}), \
                mock.patch.object(lf, "_load_equips_items", return_value=[("k%d" % i, h) for i, h in enumerate(saved)]), \
                mock.patch.object(lf, "_item_info", side_effect=lambda uid: (0, 0) if uid in (K2C, AK) else (8, 20)), \
                mock.patch.object(lf, "_owned_uids", return_value=owned), \
                mock.patch.object(lf, "locked_for", return_value=set(locked)), \
                mock.patch.object(lf, "_log_event", side_effect=lambda ev, **kw: logged.append((ev, kw))):
            lf._note_starter_fallback(7, lo, d)
        return logged

    def test_not_owned(self):
        logged = self.run_note([equip(2, AK)], owned={K2C})
        self.assertEqual(logged[0][0], "starter_fallback")
        self.assertEqual(logged[0][1]["reason"], "not owned (progress copy)")
        self.assertEqual(logged[0][1]["saved"], [hex(AK)])

    def test_hidden(self):
        logged = self.run_note([equip(2, AK)], owned=None, locked={AK})
        self.assertEqual(logged[0][1]["reason"], "hidden")

    def test_nothing_saved_for_that_loadout(self):
        logged = self.run_note([equip(1, AK)], owned=None)
        self.assertEqual(logged[0][1]["reason"], "loadout never set up")

    def test_k2c_picked_is_fine(self):
        self.assertEqual(self.run_note([equip(2, K2C)], owned=None), [])

    def test_once_per_ten_minutes(self):
        self.assertEqual(len(self.run_note([equip(2, AK)], owned={K2C})), 1)
        self.assertEqual(self.run_note([equip(2, AK)], owned={K2C}), [])        # the next respawn

    def test_the_picked_gun_is_there(self):
        self.assertEqual(self.run_note([equip(2, AK)], owned=None, weapon0=[("ref", 0, AK), 1, []]), [])


if __name__ == "__main__":
    unittest.main()
