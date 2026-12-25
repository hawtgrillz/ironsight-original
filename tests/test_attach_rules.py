# SPDX-License-Identifier: AGPL-3.0-only
"""Attachments a gun can't take (Oct 26: Extended Mags gave an
SA58 OSW +10 rounds; the game gives it Extended Mags +5)."""
import struct
import unittest

from sightline_dev import login_flow as lf

SA58, AK12 = 0x10000007, 0x10000001        # gun 20, gun 1
MAG10, MAG5 = 0x10000062, 0x10000050       # attachment 2 (+10), 24 (+5)


class MountRules(unittest.TestCase):
    def test_the_items(self):
        self.assertEqual(lf._item_info(SA58)[3], 20)
        self.assertEqual(lf._item_info(MAG10)[3], 2)
        self.assertEqual(lf._item_info(MAG5)[3], 24)

    def test_sa58_cant_take_the_plus_ten(self):
        self.assertTrue(lf._mount_denied(SA58, MAG10))
        self.assertFalse(lf._mount_denied(SA58, MAG5))
        self.assertFalse(lf._mount_denied(AK12, MAG10))


    def test_unknown_items_pass(self):
        self.assertFalse(lf._mount_denied(0x7FFFFFFF, MAG10))
        self.assertFalse(lf._mount_denied(SA58, 0x7FFFFFFF))

    def test_capacity(self):
        # 20 rounds; with +5: 25 (the +10 never reaches the block)
        self.assertEqual(lf.gun_capacity(20, [(24, 0, 0)])[0], 25)
        self.assertEqual(lf.gun_capacity(20)[0], 20)

    def test_equip_request_is_refused(self):
        sess = type("S", (), {"account_id": 999991})()
        p = b"\x55\x00" + struct.pack("<Q", MAG10) + b"\x00\x02" + struct.pack("<Q", SA58)
        # 55 <lo 0> <u64 attachment> 00 <slot> <u64 weapon>: the handler reads the
        # loadout from byte 10; whatever it is, a denied pair gets no answer
        self.assertEqual(lf._attach_reply(SA58, 2, MAG10)[:1], b"\x56")
        if hasattr(lf, "equip_item"):
            self.assertEqual(lf.equip_item(sess, p), [])


if __name__ == "__main__":
    unittest.main()
