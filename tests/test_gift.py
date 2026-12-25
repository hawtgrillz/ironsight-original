# SPDX-License-Identifier: AGPL-3.0-only
"""Admin gifts (Oct 29, the owner): chat
"!gift CallSign gp N / chips N / <item> [xN]", into the wallet or Storage."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402
from sightline_dev import progress  # noqa: E402
from tests.test_name_change import S, said  # noqa: E402

ADMIN, TARGET = 0x5201, 0x5202


class Gift(unittest.TestCase):
    def test_wallet_and_storage(self):
        st = {"gp": 100, "chips": 2}
        self.assertEqual(progress.gift(st, "gp", 5000), {"ok": True, "gp": 5000})
        self.assertEqual(progress.gift(st, "chips", 30)["ok"], True)
        self.assertEqual((st["gp"], st["chips"]), (5100, 32))
        for bad in (0, -1, progress.GIFT_GP_MAX + 1, "x"):
            self.assertFalse(progress.gift(st, "gp", bad)["ok"], bad)
        goods = next(int(k) for k, g in progress.data()["goods"].items() if g.get("name") == "M4 ACC-M")
        r = progress.gift(st, "goods", 2, goods)
        self.assertEqual([e["goods"] for e in r["storage"]], [goods, goods])
        self.assertEqual(len(st["storage"]), 2)
        self.assertEqual(progress.gift(st, "goods", 1, 1)["reason"], "goods")
        self.assertEqual(progress.gift(st, "goods", progress.GIFT_GOODS_MAX + 1, goods)["reason"], "amount")


    def test_an_item_with_no_goods(self):
        """Nov 1, the owner: the Veteran Karambit Knife (item 31476) has no
        goods number (no shop, box or reward has it): gifted by item number,
        straight into the inventory, once."""
        st = {"owned": []}
        self.assertEqual(progress.gift(st, "item", 1, 31476), {"ok": True, "item": 31476})
        self.assertIn(31476, st["owned"])
        self.assertEqual(progress.gift(st, "item", 1, 31476)["reason"], "owned")
        self.assertEqual(progress.gift(st, "item", 1, 999999)["reason"], "goods")


class Command(unittest.TestCase):
    def setUp(self):
        self.st = {"gp": 0, "chips": 0}
        self.ms = {"admins": ["Zorv"]}
        self.calls = []
        self.pushed = []

        def change(aid, op, args):
            self.calls.append((aid, op, args))
            items0 = progress.owned_items(self.st)
            r = progress.gift(self.st, args["kind"], args.get("amount", 1), args.get("goods"),
                              unlimited=bool(args.get("unlimited")))
            r["new_items"] = sorted(progress.owned_items(self.st) - items0)
            return {"result": r}
        for name, value in (("progress_state", lambda aid, **kw: self.st),
                            ("progress_change", change),
                            ("match_settings", lambda: self.ms),
                            ("wallet_msg", lambda aid: b"\x29wallet"),
                            ("_account_id_by_handle", lambda n: TARGET if n.lower() == "player-b8f415" else None),
                            ("_push_aid", lambda aid, msgs: self.pushed.append((aid, msgs))),
                            ("_session_of", lambda aid, launch_id=None: object())):
            self.addCleanup(setattr, lf, name, getattr(lf, name))
            setattr(lf, name, value)
        saved = dict(lf._account_handle)
        self.addCleanup(lambda: (lf._account_handle.clear(), lf._account_handle.update(saved)))
        lf._account_handle[TARGET] = "player-b8f415"

    def chat(self, text, who="Zorv"):
        payload = b"\x00\x00" + lf._chat_wstr(text)
        return said(lf.chat_command(S(ADMIN), payload, lambda s: who))

    def test_gp_and_chips(self):
        self.assertIn("Sent 25,000 GP to player-b8f415", self.chat("!gift player-b8f415 gp 25,000"))
        self.assertIn("Sent 500 CHIP to player-b8f415", self.chat("!gift player-b8f415 chips 500"))
        self.assertEqual((self.st["gp"], self.st["chips"]), (25000, 500))
        aid, msgs = self.pushed[-1]
        self.assertEqual(aid, TARGET)
        self.assertIn(b"\x29wallet", msgs)
        self.assertIn("Zorv sent you a gift: 500 CHIP", said(msgs))

    def test_an_item_by_name_or_number(self):
        out = self.chat("!gift player-b8f415 M4 ACC-M x2")
        self.assertIn("Sent 2 x M4 ACC-M to player-b8f415", out)
        self.assertEqual(len(self.st["storage"]), 2)
        aid, msgs = self.pushed[-1]
        self.assertEqual([m[:2] for m in msgs[:2]], [b"\xdd\x03", b"\xdd\x02"])
        self.assertIn("Check your Storage", said(msgs))
        goods = self.st["storage"][0]["goods"]
        self.assertIn("Sent M4 ACC-M to player-b8f415", self.chat(f"!gift player-b8f415 {goods}"))

    def test_an_item_by_its_item_number(self):
        out = self.chat("!gift player-b8f415 item 31476")
        self.assertIn("Sent Veteran Karambit Knife to player-b8f415", out)
        self.assertIn(31476, self.st["owned"])
        aid, msgs = self.pushed[-1]
        self.assertEqual(aid, TARGET)
        self.assertIn("It's in your inventory", said(msgs))
        self.assertTrue(any(m[:1] == b"\xb7" for m in msgs))          # the item, to the game now
        self.assertIn("player-b8f415 already has it", self.chat("!gift player-b8f415 item 31476"))
        self.assertIn("There's no such item", self.chat("!gift player-b8f415 item 999999"))

    def test_refusals(self):
        self.assertIn("Only the admins", self.chat("!gift player-b8f415 gp 5", who="Someone"))
        self.assertIn("There's no player called Nobody", self.chat("!gift Nobody gp 5"))
        self.assertIn("No item called", self.chat("!gift player-b8f415 Golden Banana"))
        self.assertIn("Which one?", self.chat("!gift player-b8f415 M4"))
        self.assertIn("!gift CallSign gp 10000", self.chat("!gift player-b8f415"))
        self.ms["sandbox"] = True
        self.assertIn("North America or Europe", self.chat("!gift player-b8f415 gp 5"))
        self.assertEqual(self.calls, [])

    def test_zorvs_gifts_have_no_cap(self):
        # Nov 29: an admin named in gift_unlimited has no per-gift cap
        self.ms["admins"] = ["Zorv", "Zorv."]
        self.ms["gift_unlimited"] = ["Zorv."]          # (Dec 21: named in our settings, not in the code)
        self.assertIn("can't be gifted", self.chat("!gift player-b8f415 chips 500,000", who="Zorv"))   # another admin: caps
        self.assertIn("Sent 500,000 CHIP to player-b8f415", self.chat("!gift player-b8f415 chips 500,000", who="Zorv."))
        self.assertIn("Sent 50,000,000 GP to player-b8f415", self.chat("!gift player-b8f415 gp 50,000,000", who="Zorv."))
        self.assertEqual((self.st["gp"], self.st["chips"]), (50_000_000, 500_000))
        self.assertIn("more than the game can show", self.chat("!gift player-b8f415 gp 3,999,000,000", who="Zorv."))
        self.assertEqual(self.st["gp"], 50_000_000)
        self.assertIn("Sent 30 x M4 ACC-M to player-b8f415", self.chat("!gift player-b8f415 M4 ACC-M x30", who="Zorv."))
        self.ms["gift_unlimited"] = []
        self.assertIn("can't be gifted", self.chat("!gift player-b8f415 chips 500,000", who="Zorv."))

    def test_regions_may_send_it(self):
        self.assertIn("gift", lf.REGION_PROGRESS_OPS)


if __name__ == "__main__":
    unittest.main()
