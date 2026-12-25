# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 23: what the game asks or sells and got no answer, or not the game's. The Ranked board's Friends
button and search box (4e 01, 4e 02), a room master's "Replace all" and "who may join" (39 01, 39 03), the room page's list
request (3d), the Clan Match panel's count (70 00), the Battle Pass challenges' claim time; the store's rentals and a new
account's own gear. Patches only inside each test."""
import json
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
from sightline_dev import clans, custom_rooms as cr, login_flow as lf, progress as pr, ratings  # noqa: E402
from test_ranking_board import parse  # noqa: E402
from test_room_join import A, B, C, Base, enter  # noqa: E402

ORIGINAL = json.loads((ROOT / "sightline_dev" / "original_settings.json").read_text(encoding="utf-8"))
W = cr.wstr8


class Ranking(unittest.TestCase):
    def setUp(self):
        d = tempfile.mkdtemp()
        ratings.use_path(os.path.join(d, "ratings.json"))
        self.addCleanup(ratings.use_path, None)
        clans.use_path(os.path.join(d, "clans.json"))
        self.addCleanup(clans.use_path, None)
        self.settings = {"ranked": True, "friends": True, "ranking_search": True}
        for name, value in (("match_settings", lambda: dict(self.settings)), ("is_banned", lambda a, wait=True: False)):
            p = mock.patch.object(lf, name, value)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(lf.friends, "friends_of", lambda a: [43])
        p.start()
        self.addCleanup(p.stop)
        ratings.rate_match("m1", {1: [41], 0: [42]}, 1, {41: "Alpha", 42: "Bravo"})
        ratings.rate_match("m2", {1: [41], 0: [43]}, 1, {41: "Alpha", 43: "Alpha Two"})
        self.s = type("S", (), {"account_id": 42})()

    def rows(self, frame):
        kind, _key, rows = parse(lf.ranking_msg(self.s, frame)[0])
        self.assertEqual(kind, 0)
        return [(r["place"], r["name"]) for r in rows]

    def test_friends_and_me_with_their_real_places(self):
        self.assertEqual(sorted(n for _p, n in self.rows(b"\x4e\x01")), ["Alpha Two", "Bravo"])
        self.assertEqual({p for p, _n in self.rows(b"\x4e\x01")}, {2, 3})

    def test_search_by_part_of_a_name(self):
        ask = lambda t, n=10: b"\x4e\x02" + W(t, 16) + struct.pack("<I", n)
        self.assertEqual([n for _p, n in self.rows(ask("ALPHA"))], ["Alpha", "Alpha Two"])
        self.assertEqual(self.rows(ask("ALPHA", 1)), [(1, "Alpha")])
        self.assertEqual(self.rows(ask("nobody")), [])           # an empty list: "no data", and the screen goes on
        self.assertEqual(self.rows(ask("")), [])

    def test_duel_friends_and_off(self):
        self.assertEqual(self.rows(b"\x4e\x05" + struct.pack("<I", 50)), [])
        self.settings.pop("ranking_search")
        self.assertEqual(lf.ranking_msg(self.s, b"\x4e\x01"), [])


class Room(Base):
    settings = dict(Base.settings, room_master_buttons=True, room_list_on_request=True)

    def open(self):
        self.make()
        rid = cr.room_of(A)["id"]
        for a in (B, C):
            cr.join(a, rid)
            self.s[a].got.clear()
        self.s[A].got.clear()
        return rid

    def test_replace_all(self):
        self.open()
        before = cr.room_of(A)["teams"]
        out = lf.room_command(self.s[A], b"\x39\x01")
        self.assertEqual(cr.room_of(A)["teams"], {a: 1 - t for a, t in before.items()})
        self.assertEqual(out[0][:1], b"\x3d")
        self.assertEqual(self.s[B].got, out)
        self.assertEqual(lf.room_command(self.s[B], b"\x39\x01"), [])       # the master's button only

    def test_who_may_join(self):
        rid = self.open()
        out = lf.room_command(self.s[A], b"\x39\x03" + struct.pack("<I", 2))
        self.assertEqual(cr.room_of(A)["sub_type"], cr.SUB_INVITED)
        self.assertEqual(out[0][:2], b"\x39\x00")
        self.assertEqual(self.s[C].got[-1][:2], b"\x39\x00")
        self.assertEqual(cr.join(99, rid)[1], "closed")
        lf.room_command(self.s[A], b"\x39\x03" + struct.pack("<I", 3))
        self.assertEqual(cr.join(99, rid)[1], "")
        self.assertEqual(lf.room_command(self.s[A], b"\x39\x03" + struct.pack("<I", 7)), [])

    def test_the_page_asks_for_its_list(self):
        self.assertEqual(lf.room_list_asked(self.s[A]), [])
        self.open()
        self.assertEqual([m[:1] for m in lf.room_list_asked(self.s[B])], [b"\x3d", b"\x38"])

    def test_off(self):
        self.open()
        self.settings = {k: v for k, v in self.settings.items() if k not in ("room_master_buttons", "room_list_on_request")}
        self.assertEqual(lf.room_command(self.s[A], b"\x39\x01"), [])
        self.assertEqual(lf.room_list_asked(self.s[A]), [])


class WithSettings(unittest.TestCase):
    def setUp(self):
        self.doc = json.loads(json.dumps(ORIGINAL))
        for mod, name in ((pr, "_match_settings"), (lf, "match_settings")):
            p = mock.patch.object(mod, name, lambda: self.doc)
            p.start()
            self.addCleanup(p.stop)
        self.st = pr.new_state()
        self.st.update(gp=100000, chips=1000)

    def set(self, **prog):
        self.doc = json.loads(json.dumps(self.doc))
        self.doc["progression"].update(prog)


class ClanPanelAndPass(WithSettings):
    def test_the_clan_match_count(self):
        with mock.patch.object(lf, "progress_state", lambda a, **k: self.st), mock.patch.object(lf, "clans_on", lambda: True):
            self.assertEqual(lf.clan_match_count_frames(7), [b"\x70\x00" + struct.pack("<I", 0)])
            pr.clan_match(self.st, True, lf._clan_match_period())
            pr.clan_match(self.st, False, lf._clan_match_period())
            self.assertEqual(lf.clan_match_count_frames(7), [b"\x70\x00" + struct.pack("<I", 2)])
            self.assertEqual(pr.clan_match_count(self.st, "another day"), 0)
            self.doc = dict(self.doc, clan_match_awards=False)
            self.assertEqual(lf.clan_match_count_frames(7), [])

    def test_a_paid_pass_challenge_says_so(self):
        chal = pr.data()["_challenges"]
        op = next(i for i, c in chal.items() if c["category"] == "operation_pass")
        other = next(i for i, c in chal.items() if c["category"] == "weapons")
        self.st["challenges"].update(done=[op, other], done_at={str(op): 1000, str(other): 1000})
        recs = {r[0]: r for r in pr.challenge_records(self.st)}
        self.assertEqual(recs[op][2:], (1000, 1000))
        self.assertEqual(recs[other][2:], (1000, 0))


class Store(WithSettings):
    GUN_DAY, GUN, EMOTE_WEEK, EMOTE, CAMO, CHARACTER = 1012001, 1011001, 105032001, 105030001, 328550001, 65020001

    def test_a_gun_for_a_day(self):
        ok, why, new = pr.buy(self.st, self.GUN_DAY)
        self.assertEqual((ok, why, new, self.st["gp"]), (True, "", [101], 95800))
        self.assertIn(101, pr.owned_items(self.st))
        goods, left = pr.timed_records(self.st)[101]
        self.assertEqual(goods, self.GUN_DAY)
        self.assertAlmostEqual(left, 86400, delta=5)
        pr.buy(self.st, self.GUN_DAY)                                         # again: a day longer
        self.assertAlmostEqual(pr.timed_records(self.st)[101][1], 2 * 86400, delta=5)
        ok, _why, new = pr.buy(self.st, self.GUN)                             # and then for good
        self.assertEqual((ok, new), (True, [101]))
        self.assertNotIn(101, pr.timed_records(self.st))
        self.assertEqual(pr.buy(self.st, self.GUN_DAY)[:2], (False, "owned"))

    def test_the_games_answer_to_buy(self):
        """58 00 <goods> -> the gun's record as a rental with its time (b7), the wallet, 58 01."""
        def change(aid, op, args):
            ok, why, new = pr.buy(self.st, args["goods"])
            return {"result": {"ok": ok, "reason": why, "new": new}}
        s = type("S", (), {"account_id": 990078, "launch_id": b"x" * 16})()
        for name, value in (("progress_state", lambda a, **k: self.st), ("_progress_view", lambda a, *k, **w: self.st),
                            ("progress_change", change), ("wallet_msg", lambda a: b"\x29w")):
            p = mock.patch.object(lf, name, value)
            p.start()
            self.addCleanup(p.stop)
        out = lf.purchase(s, b"\x58\x00" + struct.pack("<I", self.GUN_DAY))
        self.assertEqual([m[:1] for m in out], [b"\xb7", b"\x29", b"\xdd", b"\x58"])
        goods, state = struct.unpack_from("<II", out[0], 9)
        seconds = struct.unpack_from("<I", out[0], 1 + 16 + 96)[0]
        self.assertEqual((goods, state), (self.GUN_DAY, 3))
        self.assertAlmostEqual(seconds, 86400, delta=5)
        out = lf.purchase(s, b"\x58\x00" + struct.pack("<I", self.GUN))      # for good: the permanent record at once
        self.assertEqual(struct.unpack_from("<I", out[0], 9)[0] % 10000, 1001)

    def test_an_emote_for_a_week_then_for_good(self):
        self.assertEqual(pr.buy(self.st, self.EMOTE_WEEK)[:2], (True, ""))
        self.assertEqual(self.st["chips"], 950)
        self.assertEqual(pr.buy(self.st, self.EMOTE)[:2], (True, ""))
        self.assertEqual(pr.buy(self.st, self.EMOTE)[:2], (False, "owned"))

    def test_too_little_and_off(self):
        self.st["gp"] = 4199
        self.assertEqual(pr.buy(self.st, self.GUN_DAY)[:2], (False, "gp"))
        self.set(rentals_sold=0)
        self.assertEqual(pr.buy(self.st, self.GUN_DAY)[:2], (False, "not for sale"))
        self.assertEqual(pr.buy(self.st, self.CAMO)[:2], (False, "not for sale"))
        self.set(rentals_sold=1, timed_items=0)
        self.assertEqual(pr.buy(self.st, self.GUN_DAY)[:2], (False, "not for sale"))

    def test_every_listing_sells_at_the_games_price(self):
        doc = pr.original_goods()
        for g in list(doc["rentals"]) + list(doc["sold"]):
            self.assertIsNotNone(pr.original_listing(g), g)
            self.assertTrue(pr.game_price(g, "gp") or pr.game_price(g, "chips"), g)
            self.assertTrue(pr.sold_here(int(g)), g)

    def test_a_new_account_has_the_games_start(self):
        own = pr.owned_items(self.st)
        self.assertTrue({6500, 6501, 6510, 6512, 10505, 10510, 10529, 15003, 5501, 6001} <= own)
        self.assertFalse({6502, 10503, 15002} & own)
        ok, _why, new = pr.buy(self.st, self.CHARACTER)
        self.assertEqual((ok, new, self.st["chips"]), (True, [6502], 730))
        self.set(gear_free=1)
        self.assertTrue({6502, 10503, 15002} <= pr.owned_items(pr.new_state()))

    def test_charms_and_camos_of_sights_are_bought(self):
        """the K2C's level 1 gives the plain Holographic Scope, not its 20,000 GP camo; no charm but the first ones"""
        sold = set(pr.original_goods()["bought_parts"])
        self.assertFalse(sold & pr.owned_items(self.st))
        plain = pr.attachment_items(self.st)
        self.assertTrue(plain)
        goods, item = 310120001, 31012                                        # a charm
        self.assertEqual(pr.buy(self.st, goods)[2], [item])
        self.assertEqual(pr.buy(self.st, goods)[:2], (False, "owned"))
        self.set(gear_free=1)
        self.assertTrue(plain < pr.attachment_items(self.st))

    def test_the_inventory_and_the_default_loadouts(self):
        with mock.patch.object(lf, "_progress_view", lambda a, *k, **w: self.st):
            own = lf._owned_uids_own(990077)
            kinds = [lf._item_info(u)[0] for u in own]
            self.assertEqual((kinds.count(lf.CHARACTER_ITEM_TYPE), kinds.count(lf.EMOTE_TYPE)), (4, 3))
            for f in lf.default_equips(990077):
                self.assertIn(struct.unpack_from("<Q", f, 4)[0], own)
            basics = json.loads(Path(lf.CUSTOM_GEAR_PATH).read_text(encoding="utf-8"))["defaults"]
            for parts in basics.values():
                self.assertTrue(set(parts.values()) <= pr.free_gear())

    def test_a_pass_pays_its_outfit(self):
        self.assertEqual(pr._pass_game_goods(5, 3, 0), 96053001)
        e = pr.to_storage(self.st, 96053001, pr.SOURCE_GIFT)
        pr.receive(self.st, e["suid"])
        self.assertTrue({16139, 16140, 16141} <= pr.owned_items(self.st))
        self.set(gear_free=1)
        self.assertEqual(pr._pass_game_goods(5, 3, 0), 0)


if __name__ == "__main__":
    unittest.main()
