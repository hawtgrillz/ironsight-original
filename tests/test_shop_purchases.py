# SPDX-License-Identifier: AGPL-3.0-only
"""ShopInfo 71 01, the one-time goods an account has bought (Nov 2, two players: every account saw Kawaii Killer, Silver
Edition, Orange Starter, Kyan AR and Eagle Eye CheyTac "In possession",
because the recording's own list went to everyone)."""
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sightline_dev.testpaths import REPLAY_17 as _REPLAY_17  # noqa: E402

from sightline_dev import progress as pg, login_flow as lf  # noqa: E402

REPLAY = _REPLAY_17
KAWAII = 93323001
SILVER = 93923001
ORANGE = 95233001
KYAN = 95393001
EAGLE = 95423001
ALL_NIGHT_PARTY = 93333001
RED_BULLET = 95813001
TALY = 96443001


def entries(msg):
    assert msg[:2] == b"\x71\x01", msg[:2]
    body = msg[2:]
    return [struct.unpack_from("<IBB", body, o) for o in range(0, len(body), 6)]


class OneTime(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.store = pg.Store(os.path.join(self.tmp, "progress.json"))
        self.st = self.store.get(7)
        self.st["chips"] = 100000

    def test_the_reported_packages_are_one_time(self):
        once = pg.onetime_packages()
        for g in (KAWAII, SILVER, ORANGE, KYAN, EAGLE, ALL_NIGHT_PARTY, RED_BULLET, TALY):
            self.assertIn(g, once)
        self.assertNotIn(91063001, once)            # a package the game sells again and again

    def test_a_new_account_has_bought_nothing(self):
        self.assertEqual(pg.bought_once(self.st), [])

    def test_a_package_goes_once(self):
        ok, why, _e = pg.buy_package(self.st, KAWAII)
        self.assertTrue(ok, why)
        self.assertEqual(pg.bought_once(self.st), [KAWAII])
        chips = self.st["chips"]
        self.assertEqual(pg.buy_package(self.st, KAWAII)[:2], (False, "bought once"))
        self.assertEqual(self.st["chips"], chips)

    def test_a_package_sold_again_and_again_stays_on_sale(self):
        g = next(int(k) for k in pg.data()["package_shop"] if int(k) not in pg.onetime_packages())
        self.assertTrue(pg.buy_package(self.st, g)[0])
        self.assertTrue(pg.buy_package(self.st, g)[0])
        self.assertEqual(pg.bought_once(self.st), [])

    def test_older_purchases_come_from_the_log(self):
        # bought before Nov 2: only the log line says so
        self.st["log"] = [[1, f"bought package {ALL_NIGHT_PARTY} for 37 chips"],
                          [2, f"bought package {RED_BULLET} for 492 chips"], [3, "bought box 1 for 2 GP"]]
        self.assertEqual(pg.bought_once(self.st), [ALL_NIGHT_PARTY, RED_BULLET])
        self.assertEqual(pg.buy_package(self.st, RED_BULLET)[:2], (False, "bought once"))


class Messages(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.store = pg.Store(os.path.join(self.tmp, "progress.json"))
        saved = pg.STORE
        pg.STORE = self.store
        self.addCleanup(setattr, pg, "STORE", saved)
        saved_state = lf.progress_state
        lf.progress_state = lambda aid, cached_only=False, fresh=False: pg.peek(7, self.store)
        self.addCleanup(setattr, lf, "progress_state", saved_state)
        pg.update(7, lambda st: st.update(chips=100000), store=self.store)

    def test_the_list_is_the_accounts_own(self):
        self.assertEqual(entries(lf.shop_purchases_msg(7)), [])
        pg.update(7, lambda st: pg.buy_package(st, TALY), store=self.store)
        self.assertEqual(entries(lf.shop_purchases_msg(7)), [(TALY, 0, 1)])

    @unittest.skipUnless(os.path.isfile(REPLAY), "17.rep not here")
    def test_the_lobby_no_longer_sends_the_recorded_list(self):
        saved = lf.REPLAY_PATH
        lf.REPLAY_PATH = REPLAY
        self.addCleanup(setattr, lf, "REPLAY_PATH", saved)
        out = lf.lobby_data(7)
        lists = [m for m in out if m[:2] == b"\x71\x01"]
        self.assertEqual(len(lists), 1)
        self.assertEqual(entries(lists[0]), [])             # the recording had 75, KAWAII among them
        self.assertTrue(any(m[:2] == b"\x71\x00" for m in out))     # its other shop list stays

    def test_the_store_marks_a_package_at_once(self):
        class S:
            account_id = 7
            launch_id = b"w" * 8
        out = lf.purchase(S(), b"\x58\x00" + struct.pack("<I", KYAN))
        lists = [m for m in out if m[:2] == b"\x71\x01"]
        self.assertEqual([entries(m) for m in lists], [[(KYAN, 0, 1)]])
        self.assertEqual(out[-1][:2], b"\x58\x01")
        again = lf.purchase(S(), b"\x58\x00" + struct.pack("<I", KYAN))
        self.assertFalse(any(m[:2] == b"\x58\x01" for m in again))
        self.assertIn(lf.game_message(lf.STORE_ALREADY_OWNED), again)
