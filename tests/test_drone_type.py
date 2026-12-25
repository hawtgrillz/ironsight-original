# SPDX-License-Identifier: AGPL-3.0-only
"""Nov 21, a player: the Equipment Drone tab's "Change Type".

The game sends ChangeDroneCategory 55 0A <u8: 0 Offensive, 1 Tactical>; official, the three drone slots then took
the kind's defaults (Offensive: Crawler, Firefly, Escort; Tactical: Spy, Jammer, LAWS). Ours ignored it.
"""

import json
import os
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402


class S:
    account_id = 4242
    launch_id = b"d" * 8


def drones_shown(frames):
    return {f[2]: struct.unpack_from("<Q", f, 3)[0] for f in frames if f[:2] == b"\x55\x0c"}


def item_of(uid):
    return json.load(open(lf.UNLOCK_SLOTS_PATH))["slots"][uid - lf._ITEM_UID_BASE][2]


class DroneTypeChange(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved_path = lf.EQUIP_PATH
        lf.EQUIP_PATH = os.path.join(self.tmp.name, "equips.json")
        self.saved_ms = lf.match_settings
        self.saved_owned = lf._owned_uids
        lf.match_settings = lambda: {**self.saved_ms(), "drone_type_resets": True}
        lf._owned_uids = lambda aid: None

    def tearDown(self):
        lf.EQUIP_PATH = self.saved_path
        lf.match_settings = self.saved_ms
        lf._owned_uids = self.saved_owned
        self.tmp.cleanup()

    def change(self, b):
        return lf.equip_item(S(), bytes([0x55, 0x0A, b]))

    def test_offensive_gives_crawler_firefly_escort(self):
        out = self.change(0)
        shown = drones_shown(out)
        self.assertEqual(sorted(shown), [0, 1, 2])
        self.assertEqual([item_of(shown[i]) for i in range(3)], [5577, 5503, 5538])
        self.assertEqual({lf._drone_attack(u) for u in shown.values()}, {1})
        saved = drones_shown(lf.saved_equips(S.account_id))
        self.assertEqual(saved, shown)

    def test_the_game_file_set_gives_blade(self):
        # default_setting.xml <attack_drone_default>: crawler, firefly, blade; the original copy's setting
        lf.match_settings = lambda: {**self.saved_ms(), "drone_type_resets": True, "drone_offense_blade": True}
        shown = drones_shown(self.change(0))
        self.assertEqual([item_of(shown[i]) for i in range(3)], [5577, 5503, 5536])
        self.assertEqual({lf._drone_attack(u) for u in shown.values()}, {1})
        shown = drones_shown(self.change(1))                       # Tactical is the same either way
        self.assertEqual([item_of(shown[i]) for i in range(3)], [5501, 5505, 5539])

    def test_blade_is_on_in_the_original_copy_only(self):
        here = os.path.join(os.path.dirname(__file__), "..", "sightline_dev", "original_settings.json")
        self.assertIs(json.load(open(here)).get("drone_offense_blade"), True)
        self.assertEqual(lf.DRONE_TYPE_DEFAULTS[1], (5577, 5503, 5538))    # unset: Escort, as main

    def test_tactical_gives_spy_jammer_laws(self):
        self.change(0)
        out = self.change(1)
        shown = drones_shown(out)
        self.assertEqual([item_of(shown[i]) for i in range(3)], [5501, 5505, 5539])
        self.assertEqual(drones_shown(lf.saved_equips(S.account_id)), shown)

    def test_a_default_the_player_lacks_gives_another_of_the_kind(self):
        out0 = drones_shown(self.change(0))
        escort = out0[2]
        slots = json.load(open(lf.UNLOCK_SLOTS_PATH))["slots"]
        every = {lf._ITEM_UID_BASE + i for i, s in enumerate(slots) if len(s) == 4 and s[0] == lf.DRONE_TYPE}
        lf._owned_uids = lambda aid: every - {escort}
        shown = drones_shown(self.change(0))
        self.assertNotIn(escort, shown.values())
        self.assertEqual(len({lf._drone_base(u) for u in shown.values()}), 3)
        self.assertEqual({lf._drone_attack(u) for u in shown.values()}, {1})

    def test_off_by_default(self):
        lf.match_settings = self.saved_ms
        if self.saved_ms().get("drone_type_resets", False):
            self.skipTest("the setting is on here")
        self.assertEqual(self.change(0), [])

    def test_other_bytes_do_nothing(self):
        self.assertEqual(self.change(7), [])


if __name__ == "__main__":
    unittest.main()
