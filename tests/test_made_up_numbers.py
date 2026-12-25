# SPDX-License-Identifier: AGPL-3.0-only
"""Account and gun numbers that aren't there leave nothing in the save files (Dec 24, security audit)."""
import os
import struct
import sys
import tempfile
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf, progress as pg  # noqa: E402
from sightline_dev.store import AccountError  # noqa: E402

BASE = lf._ITEM_UID_BASE


class Accounts(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = pg.Store(os.path.join(tmp.name, "progress.json"))

    def test_looking_makes_none(self):
        st = pg.peek(4000000, self.store)
        self.assertEqual((st["aid"], st["gp"]), (4000000, pg.new_state()["gp"]))
        self.assertIsNone(self.store.get(4000000, create=False))
        pg.update(4000000, lambda s: s.update(gp=5), self.store)                 # the first change does
        self.assertEqual(pg.peek(4000000, self.store)["gp"], 5)

    def test_a_gift_to_nobody(self):
        def get_account(aid):
            if aid != 2:
                raise AccountError("account is unavailable")
        changed, log = [], []
        with mock.patch.dict(lf._KEEP, {"store": types.SimpleNamespace(get_account=get_account), "progress_remote": None}), \
                mock.patch.object(lf, "progress_state", lambda aid, **kw: {"gp": 0}), mock.patch.object(lf, "wallet_msg", lambda aid: None), \
                mock.patch.object(lf, "progress_change", lambda *a: changed.append(a) or {}), mock.patch.object(lf, "is_banned", lambda a: False), \
                mock.patch.object(lf, "match_settings", lambda: {}), mock.patch.object(lf, "_log_event", lambda ev, **kw: log.append(kw.get("reason"))):
            lf.gift_purchase(types.SimpleNamespace(account_id=1), b"\x58\x00" + struct.pack("<IIHB", 1, 77777, 1, 0))
            self.assertEqual((changed, log), ([], ["nobody"]))
            self.assertTrue(lf._account_exists(2))
            self.assertEqual(lf.progress_apply(77777, "gift_deliver", {})["result"], {"ok": False, "reason": "nobody"})
            with mock.patch.dict(lf._KEEP, {"progress_remote": object()}):
                self.assertTrue(lf._account_exists(77777))                      # a regional server: the main one looks


class Equips(unittest.TestCase):
    def test_guns_and_places_that_arent_there(self):
        slots = lf._load_json_trusted(lf.UNLOCK_SLOTS_PATH, {})["slots"]
        self.assertLessEqual(max(s[1] for s in slots), lf.EQUIP_SLOT_MOST)
        gun = BASE + next(i for i, s in enumerate(slots) if s[0] == lf.WEAPON_TYPE)
        part = BASE + next(i for i, s in enumerate(slots) if s[0] == lf.ATTACHMENT_TYPE)
        saved = []
        with mock.patch.object(lf, "_mount_denied", lambda *a: saved.append(a) or True), mock.patch.object(lf, "match_settings", lambda: {}):
            for weapon, slot, known in ((gun, 1, True), (gun, 255, True), (gun, 200, False), (gun + (1 << 40), 1, False), (part, 1, False)):
                saved.clear()
                lf.equip_item(types.SimpleNamespace(account_id=1, launch_id=b"x" * 16),
                              b"\x55\x00" + struct.pack("<QBBQ", part, 0, slot, weapon))
                self.assertEqual(bool(saved), known, (weapon - BASE, slot))


if __name__ == "__main__":
    unittest.main()
