# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 21 (the owner: no W Coin purchase anywhere in the public release): the store's Showcase (ShopInfo 71 00) comes from
the recording, 29 of its 44 goods for real money, and the game lists a goods that is on it whatever its own files say.
match_settings "showcase_sold_only" (on in the original settings) keeps only what the server sells for GP or CHIP."""
import json
import os
import struct
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from sightline_dev import login_flow as lf, progress as pr  # noqa: E402

TEMPLATE = os.path.join(ROOT, "sightline_dev", "match_template.bin")


def goods(msg):
    return [struct.unpack_from("<I", msg, i)[0] for i in range(2, len(msg), 29)]


class Showcase(unittest.TestCase):
    def setUp(self):
        self.settings = json.loads((ROOT / "sightline_dev" / "original_settings.json").read_text(encoding="utf-8"))
        for target in (lf, pr):
            name = "match_settings" if target is lf else "_match_settings"
            p = mock.patch.object(target, name, lambda: self.settings)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(pr, "settings", lambda: {**pr.DEFAULTS, **self.settings["progression"]})
        p.start()
        self.addCleanup(p.stop)
        self.recorded = next(p for k, _dt, p in lf._replay_records(TEMPLATE) if k == 0 and p[:2] == b"\x71\x00")

    def test_only_what_is_sold_stays(self):
        self.assertIs(self.settings["showcase_sold_only"], True)
        out = lf.shop_showcase_msg(self.recorded)
        kept = goods(out)
        self.assertEqual(len(goods(self.recorded)), 44)
        self.assertGreaterEqual(len(kept), 6)                       # the front page has six places
        chips = json.loads(Path(pr.ORIGINAL_PRICES_PATH).read_text(encoding="utf-8"))["chips"]
        for g in kept:
            self.assertIn(str(g), chips)
        for g in (96673001, 95233001, 93943001):                    # Neon Pink 19,000 W, Orange Starter 9,900 W, Platinum
            self.assertNotIn(g, kept)
        rows = {goods(b"71" + r)[0]: r for r in (self.recorded[i:i + 29] for i in range(2, len(self.recorded), 29))}
        self.assertEqual(sorted(r[20] for r in rows.values()), list(range(1, 45)))      # the recording's own places
        self.assertEqual(kept, sorted(kept, key=lambda g: rows[g][20]))
        for n, g in enumerate(kept):                                # the front page shows places 1 to 6
            row = out[2 + 29 * n:31 + 29 * n]
            self.assertEqual(row[20], n + 1)
            self.assertEqual(row[:20] + row[21:], rows[g][:20] + rows[g][21:])          # nothing else changes
            self.assertEqual(struct.unpack_from("<I", row, 16)[0], 0, g)                # no discount we don't give

    def test_every_goods_left_can_be_bought(self):
        for g in goods(lf.shop_showcase_msg(self.recorded)):
            st = {"gp": 10 ** 7, "chips": 10 ** 5}
            before = st["chips"]
            ok, why = (pr.buy_package(st, g)[:2] if pr.package_price(g) is not None else
                       pr.buy_box(st, g)[:2] if pr.box_price(g) is not None else pr.buy(st, g)[:2])
            self.assertTrue(ok, (g, why))
            self.assertLess(st["chips"], before, g)

    def test_off_is_the_recordings_list(self):
        self.settings = {k: v for k, v in self.settings.items() if k != "showcase_sold_only"}
        self.assertEqual(lf.shop_showcase_msg(self.recorded), self.recorded)

    def test_the_lobby_sends_it(self):
        with mock.patch.object(lf, "REPLAY_PATH", TEMPLATE):
            sent = [p for p in lf.lobby_data(1) if p[:2] == b"\x71\x00"]
        self.assertEqual(sent, [lf.shop_showcase_msg(self.recorded)])


if __name__ == "__main__":
    unittest.main()
