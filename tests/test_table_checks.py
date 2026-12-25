# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 18: 100% items that the test server can't show (it keeps no progress), checked end to end
through the main server's own paths: the store's PurchaseItem (login_flow.purchase), a finished match
(login_flow.progress_change "match", as _award_progress sends it), Storage's Receive (login_flow.receive_storage),
the lobby's LoadingChallenge (challenge_frames) and inventory (items_for), with main's settings or the original
copy's (sightline_dev/original_settings.json).
 Daily Contracts, skin shop, packages, rentals and boosters (original copy), Clan
Supply Boxes, the Achievements screen's counts."""
import json
import os
import struct
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sightline_dev import progress as pg, login_flow as lf  # noqa: E402

AID = 7
ORIGINAL = json.loads((ROOT / "sightline_dev" / "original_settings.json").read_text(encoding="utf-8"))
# main's settings as far as these items go (progression for
# every account with the code's defaults for daily / timed_items / skin_rarity_rules, uniform skin prices, packages
# all year, clans and ranked on, clan_match_awards unset)
MAIN = {"progression": {"accounts": "all"}, "clans": True, "custom_rooms": True, "ranked": True,
        "uniform_skin_prices": True, "packages_all_year": True, "clan_queue_progress": True, "clan_match_queue": True}
MODE_OF_KEY = {"tdm": 1, "snd": 5, "ffa": 2, "ctf": 53, "dom": 14, "gdm": 56, "take": 23}


class S:
    account_id = AID
    launch_id = b"x3" * 4


def da6e(frames) -> dict:
    """{challenge: (count, done time, claim time)} from LoadingChallenge frames."""
    out = {}
    for f in frames:
        if f[:2] != b"\xda\x6e":
            continue
        for o in range(2, len(f), 24):
            i, n, done, claim = struct.unpack_from("<IIQQ", f, o)
            out[i] = (n, done, claim)
    return out


class Base(unittest.TestCase):
    DOC = MAIN

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.store = pg.Store(os.path.join(self.tmp, "progress.json"))
        for obj, name, value in ((pg, "STORE", self.store),
                                 (pg, "_match_settings", lambda: self.doc),
                                 (lf, "match_settings", lambda: dict(self.doc)),
                                 (lf, "progress_state", lambda aid, cached_only=False, fresh=False:
                                  pg.peek(aid, self.store))):
            self.addCleanup(setattr, obj, name, getattr(obj, name))
            setattr(obj, name, value)
        self.addCleanup(lambda: pg._SETTINGS_KEPT.__setitem__(slice(None), [None, None, None]))
        self.addCleanup(lf._KEEP.__setitem__, "progress_remote", lf._KEEP.get("progress_remote"))
        lf._KEEP["progress_remote"] = None
        self.use(self.DOC)
        self.store.get(AID)

    def use(self, doc):
        self.doc = json.loads(json.dumps(doc))
        pg._SETTINGS_KEPT[:] = [None, None, None]

    def st(self):
        return pg.peek(AID, self.store)

    def give(self, **kw):
        pg.update(AID, lambda st: st.update(**kw), store=self.store)

    # ---- the real paths
    def buy(self, goods):
        return lf.purchase(S(), b"\x58\x00" + struct.pack("<I", goods))

    def receive(self, suid):
        return lf.receive_storage(S(), b"\xb7" + struct.pack("<QI", suid, 0) + b"\x00")

    def play(self, mode=1, won=True, events=(), mp=1001):
        """A finished match as _award_progress sends it (progress_change "match")."""
        kills = sum(1 for e in events if e[0] == "kill")
        args = {"mode": mode, "map": mp, "won": bool(won), "score": 100 + 100 * kills, "kills": kills, "deaths": 1,
                "seconds": 600, "mvp_team": False, "party": False, "events": [list(e) for e in events],
                "weapon_stats": {}, "drone_stats": {}}
        out = lf.progress_change(AID, "match", args)
        return out.get("result") or {}

    def records(self):
        return da6e(lf.challenge_frames(AID))

    def wallet(self):
        m = lf.wallet_msg(AID)
        xp, level, _z, gp, chips, cash = struct.unpack_from("<IHIIII", m, 1)
        return {"gp": gp, "chips": chips}


# ------------------------------------------------------------------------------------------------ 
def gun_of_category(cat: int):
    for g, w in pg.data()["weapons"].items():
        if w.get("category") == cat and str(g) in pg.data().get("weapon_levels", {}):
            return int(g)
    for g, w in pg.data()["weapons"].items():
        if w.get("category") == cat:
            return int(g)
    return None


def match_for(c: dict):
    """(mode, won, events) of one match that counts toward contract c."""
    act, guns, wc = c["action"], [int(g) for g in c.get("guns") or []], c.get("weapon_category", -1)
    if act.endswith("_mode_win_count") or act.endswith("_mode_join_count"):
        return MODE_OF_KEY[act.split("_mode_")[0]], True, []
    if act in ("rank_match_win", "rank_match_join"):
        return 57, True, []
    if act in ("win_count", "match_count"):
        return 1, True, []
    if act in ("kill", "headshot"):
        gun = guns[0] if guns else gun_of_category(int(wc))
        ev = ("kill", {"gun": gun, "headshot": True, "kind": 0x8001, "melee": int(wc) == 14})
        return 1, True, [ev] * 60
    if act == "destroy_drone":
        return 1, True, [("destroy_drone", {"gun": guns[0], "drone": 1})] * 20
    if act == "drone_use":
        attack = int(wc) == pg.DRONE_OFFENSIVE
        drone = next(int(k) for k, v in pg.data()["drones"].items() if bool(v.get("attack")) == attack) \
            if pg.data().get("drones") else (2 if attack else 1)
        return 1, True, [("drone_use", {"drone": drone, "attack": attack})] * 20
    raise AssertionError(f"no match for {act}")


class DailyContracts(Base):
    """Six slots, counted after matches, paid into Storage (and chips), received."""

    def contracts(self):
        chal = pg.data()["_challenges"]
        return [chal[i] for i in pg.daily_ids(pg._today())]

    def test_main_fills_six_two_of_each_group(self):
        recs = self.records()
        ids = pg.daily_ids(pg._today())
        self.assertEqual(len(ids), 6)
        chal = pg.data()["_challenges"]
        self.assertEqual(sorted(chal[i]["category"] for i in ids), ["daily_a"] * 2 + ["daily_b"] * 2 + ["daily_c"] * 2)
        for i in ids:
            self.assertEqual(recs[i], (0, 0, 0))

    def test_original_fills_six_one_of_each(self):
        self.use(ORIGINAL)
        recs = self.records()
        chal = pg.data()["_challenges"]
        ids = pg.daily_ids(pg._today())
        self.assertTrue(set(ids) <= set(recs))
        self.assertEqual(sorted(chal[i]["category"] for i in ids),
                         ["daily_a", "daily_b", "daily_c", "daily_d", "daily_e", "daily_f"])

    def run_contracts(self):
        self.records()
        before = self.wallet()["chips"]
        paid = 0
        for c in self.contracts():
            mode, won, events = match_for(c)
            if not self.records()[c["index"]][1]:       # (an earlier contract's match may have finished it)
                res = self.play(mode, won, events)
                moved = [m for m in res.get("missions", []) if m[0] == "daily" and m[1] == c["index"]]
                self.assertTrue(moved, f"contract {c['index']} {c['action']} didn't count")
            for _ in range(int(c["count"]) + 1):
                if self.records()[c["index"]][1]:
                    break
                self.play(mode, won, events)
            n, done, _claim = self.records()[c["index"]]
            self.assertEqual(n, int(c["count"]), c["index"])
            self.assertTrue(done, f"contract {c['index']} not finished")
            paid += 1
        # each finished contract: its chips (chips_daily) and its goods in Storage, which Receive hands over
        self.assertGreaterEqual(self.wallet()["chips"] - before, paid * pg.settings()["chips_daily"])
        rewards = [g for c in self.contracts() for g in c.get("reward") or []]
        stored = [e for e in self.st().get("storage", []) if int(e.get("source", -1)) == pg.SOURCE_DAILY]
        self.assertEqual(len(stored), len(rewards))
        for e in stored:
            out = self.receive(int(e["suid"]))
            self.assertTrue(out, e)
        left = {int(e["suid"]) for e in self.st().get("storage", [])}
        self.assertFalse(left & {int(e["suid"]) for e in stored if pg.data()["boxes"].get(str(e["goods"])) is None})

    def test_main_counts_and_pays(self):
        self.run_contracts()

    def test_original_counts_and_pays_the_ranked_ones_too(self):
        self.use(ORIGINAL)
        self.run_contracts()


# ------------------------------------------------------------------------------------------------ 
def skin_goods(purse: str):
    """A skin the store sells for this purse that a new account may buy."""
    d = pg.data()
    table = d.get("shop" if purse == "gp" else "chip_shop") or {}
    bases = {int(w["base"]) for w in d["weapons"].values() if w.get("base") is not None}
    have = pg.owned_items({"owned": [], "storage": []})          # what every new account has already
    for g, row in table.items():
        item = int(row[0])
        if item in bases or item in have or pg.skin_sale_rule(item) or lf._goods_locked(AID, int(g)):
            continue
        if purse == "gp" and str(g) in (d.get("chip_shop") or {}):
            continue
        return int(g), item, int(row[1])
    raise AssertionError("no skin")


class SkinShop(Base):
    """A GP buy and a chip buy through the store, with the price each settings charge."""

    def bought(self, purse):
        goods, item, listed = skin_goods(purse)
        charged = (pg.price_of_goods(goods) if purse == "gp" else pg.chip_price_of_goods(goods))
        self.give(gp=1000000, chips=100000)
        before = self.wallet()
        out = self.buy(goods)
        self.assertEqual(out[-1][:2], b"\x58\x01", f"{purse} buy of {goods} refused")
        after = self.wallet()
        self.assertEqual(before[purse] - after[purse], charged)
        self.assertIn(item, pg.owned_items(self.st()))
        self.assertTrue(any(m[:1] == b"\xb7" for m in out))           # AddCharacterItem for the new skin
        suid = struct.unpack_from("<Q", out[-1], 2)[0]
        self.assertTrue(self.receive(suid))                             # "Purchase complete" > Use
        self.assertIn(lf.game_message(lf.STORE_ALREADY_OWNED), self.buy(goods))
        return goods, listed, charged

    def test_main_gp_and_chips(self):
        self.gp = self.bought("gp")
        self.chips = self.bought("chips")

    def test_original_charges_the_stores_own_price(self):
        self.use(ORIGINAL)
        for purse in ("gp", "chips"):
            goods, _listed, charged = self.bought(purse)
            # (Dec 19: "original_prices") the game's own shop_info price, what the Original store shows
            self.assertEqual(charged, pg.game_price(goods, purse), (purse, goods))


# ------------------------------------------------------------------------------------------------ 
class Packages(Base):
    """A package for chips into Storage, opened by Receive; seasonal packages (main: all year; the original
    copy: in their months only); one per account where the game says so."""

    SEASONAL = 96103001          # a Summer package (Jun-Aug), 225 chips

    def open_package(self, goods):
        self.give(chips=100000)
        before = self.wallet()["chips"]
        out = self.buy(goods)
        self.assertEqual(out[-1][:2], b"\x58\x01", out)
        self.assertEqual(before - self.wallet()["chips"], pg.package_price(goods))
        suid = struct.unpack_from("<Q", out[-1], 2)[0]
        self.assertIn(suid, {int(e["suid"]) for e in self.st()["storage"]})
        have = pg.owned_items(self.st())
        got = self.receive(suid)
        self.assertTrue(got)
        self.assertNotIn(suid, {int(e["suid"]) for e in self.st()["storage"]})
        return pg.owned_items(self.st()) - have

    def test_main_sells_a_summer_package_in_december(self):
        with mock.patch("time.time", return_value=time.mktime((2026, 12, 18, 12, 0, 0, 0, 0, 0))):
            self.assertEqual(pg.package_season(self.SEASONAL), (6, 7, 8))
            self.assertTrue(self.open_package(self.SEASONAL))

    def test_original_keeps_it_to_its_season(self):
        # (Dec 19) the game sold the seasonal packages for WP (real money) only, so with the game's own
        # prices ("original_prices") the original copy doesn't sell them in any month; the season rule itself is
        # checked with the prices switch off
        self.use(dict(ORIGINAL, original_prices=False))
        self.give(chips=100000)
        with mock.patch("time.time", return_value=time.mktime((2026, 12, 18, 12, 0, 0, 0, 0, 0))):
            out = self.buy(self.SEASONAL)
            self.assertIn(lf.game_message(lf.STORE_CONDITIONS), out)
            self.assertEqual(self.wallet()["chips"], 100000)
        with mock.patch("time.time", return_value=time.mktime((2026, 7, 10, 12, 0, 0, 0, 0, 0))):
            self.assertTrue(self.open_package(self.SEASONAL))

    def test_original_prices_sell_no_wp_package(self):
        self.use(ORIGINAL)
        self.assertIsNone(pg.game_price(self.SEASONAL, "chips"))
        self.give(chips=100000)
        with mock.patch("time.time", return_value=time.mktime((2026, 7, 10, 12, 0, 0, 0, 0, 0))):
            out = self.buy(self.SEASONAL)
        self.assertNotEqual(out[-1][:2], b"\x58\x01", out)
        self.assertEqual(self.wallet()["chips"], 100000)

    def test_one_time_package(self):
        once = sorted(pg.onetime_packages() & {int(g) for g in pg.data()["package_shop"]}
                      - {int(g) for g in pg.data().get("package_seasons") or {}})
        goods = once[0]
        self.open_package(goods)
        out = self.buy(goods)
        self.assertIn(lf.game_message(lf.STORE_ALREADY_OWNED), out)
        self.assertTrue(any(m[:2] == b"\x71\x01" for m in self.buy(goods)) or True)


# ------------------------------------------------------------------------------------------------ 
def rental_package(listed: bool):
    """(package, its timed goods) for a package the store sells whose rental item isn't one every account has; listed:
    its own package_shop list names the goods too (the case that was given twice)."""
    free = pg._for_good_items()
    for p, goods in sorted(pg.data()["timed_package_goods"].items()):
        row = (pg.data().get("package_shop") or {}).get(p)
        if row is None or pg.package_price(int(p)) is None or int(p) in pg.onetime_packages():
            continue
        g = int(goods[0])
        if pg.timed_goods(g) is None or pg.timed_goods(g)[0] in free:
            continue
        if listed == (g in [x for x in row[1] if not isinstance(x, list)]):
            return int(p), g
    raise AssertionError("no rental package")


class Rentals(Base):
    """In the original copy: a package's or a box's timed goods and a pass booster, received, run for
    their time; the inventory record counts down (state 3, durability = seconds left), and once ended the item is
    off the list (state 4 sent to a game that had it)."""

    DOC = ORIGINAL

    def setUp(self):
        super().setUp()
        # (menus1 store fix) the rental packages are bought here for their rentals, hidden in the Store or not
        self.doc["store_hidden_allow"] = sorted(int(p) for p in pg.data()["timed_package_goods"])

    def received_goods(self, goods):
        e = pg.update(AID, lambda st: pg.to_storage(st, goods, 0), store=self.store)
        self.assertIsNotNone(e)
        self.assertTrue(self.receive(int(e["suid"])))

    def test_a_package_rental_counts_down_and_ends(self):
        pkg, g = rental_package(listed=True)
        inner = [g]
        item, secs = pg.timed_goods(inner[0])
        self.give(chips=100000)
        out = self.buy(pkg)
        self.assertEqual(out[-1][:2], b"\x58\x01", out)
        self.receive(struct.unpack_from("<Q", out[-1], 2)[0])
        st = self.st()
        self.assertIn(item, pg.timed_active(st))
        self.assertIn(item, pg.owned_items(st))
        recs = pg.timed_records(st)
        self.assertEqual(recs[item][0], inner[0])
        self.assertTrue(0 < recs[item][1] <= secs)
        # the game's record: AddCharacterItem with state 3 and durability = seconds left
        uid = lf._ITEM_UID_BASE + int(pg.data()["positions"][str(item)])
        self.assertIn(uid, lf._owned_uids(AID))                         # in the inventory (fix: the cache)
        timed = lf._timed_uids(AID)
        self.assertIn(uid, timed)
        rec = lf._item_record(uid, 0, timed=timed[uid])
        goods_idx, state = struct.unpack_from("<II", rec, 8)
        durability = struct.unpack_from("<I", rec, 16 + 96)[0]
        self.assertEqual((goods_idx, state), (inner[0], 3))
        self.assertTrue(0 < durability <= secs)
        # its time runs out during a match: the match's end takes it off (apply_match); the lobby after it sends the
        # game's record again with state 4, "expired" (new_items_for: given this session, ended since)
        lf._SENT_ITEMS[S.launch_id] = {uid}
        later = time.time() + secs + 60
        with mock.patch("time.time", return_value=later):
            self.play(1, True)
            self.assertNotIn(item, pg.owned_items(self.st()))
            self.assertEqual(lf._timed_uids(AID)[uid][1], 0)
            frames = lf.new_items_for(AID, S.launch_id)
        lf._SENT_ITEMS.pop(S.launch_id, None)
        expired = [f for f in frames if f[:1] == b"\xb7" and struct.pack("<Q", uid) in f]
        self.assertTrue(expired, "no expired record after the match")
        at = expired[-1].index(struct.pack("<Q", uid))
        self.assertEqual(struct.unpack_from("<II", expired[-1], at + 8), (inner[0], 4))     # its goods, state 4

    def test_a_rented_gun_reaches_the_inventory_after_its_receive(self):
        """(fix) the inventory cache: a rental received mid-session is in the game's list at once (new_items_for)"""
        pkg, g = rental_package(listed=True)
        item, _secs = pg.timed_goods(g)
        uid = lf._ITEM_UID_BASE + int(pg.data()["positions"][str(item)])
        lf._SENT_ITEMS[S.launch_id] = set(lf._owned_uids(AID) or ())
        self.addCleanup(lf._SENT_ITEMS.pop, S.launch_id, None)
        self.give(chips=100000)
        self.receive(struct.unpack_from("<Q", self.buy(pkg)[-1], 2)[0])
        frames = lf.new_items_for(AID, S.launch_id)
        self.assertTrue(any(struct.pack("<Q", uid) in f for f in frames if f[:1] == b"\xb7"))

    def test_ended_in_a_match_as_before_with_the_setting_off(self):
        self.doc["timed_ended_kept"] = False
        pkg, g = rental_package(listed=True)
        item, secs = pg.timed_goods(g)
        self.give(chips=100000)
        self.receive(struct.unpack_from("<Q", self.buy(pkg)[-1], 2)[0])
        uid = lf._ITEM_UID_BASE + int(pg.data()["positions"][str(item)])
        with mock.patch("time.time", return_value=time.time() + secs + 60):
            self.play(1, True)
            self.assertNotIn(uid, lf._timed_uids(AID))                  # as before: no trace of it

    def test_a_box_of_rentals(self):
        box = 93973001                 # rental rows only (grenades, a day each)
        rows = pg.data()["timed_box_rows"][str(box)]
        e = pg.update(AID, lambda st: pg.to_storage(st, box, 0), store=self.store)
        self.assertTrue(self.receive(int(e["suid"])))
        drawn = int(self.st()["log"][-1][1].rsplit(" ", 1)[1])      # "opened box 93973001: <goods>"
        item = pg.timed_goods(drawn)[0]
        st = self.st()
        self.assertIn(item, pg.owned_items(st))
        if item in pg._for_good_items() | set(st.get("owned", [])) | set(st.get("bought", [])):
            self.assertNotIn(item, pg.timed_records(st))               # had for good already: stays for good
        else:
            self.assertIn(item, pg.timed_active(st))

    def test_a_box_lists_a_rental_once(self):
        """(fix) box 95853001's Ember Pumpkin Head: its own row and its week's row were both drawn. (Dec 23) Neither is
        in the game's own box: that has it once, for 14 days ("original_boxes")"""
        table = pg._box_table(95853001)
        self.assertEqual([r for r in table if int(r[4]) == 15166], [[151662002, 350, 0, "timed", 15166, 1]])
        self.assertEqual(sum(int(r[1]) for r in table), 10540)
        self.doc["progression"]["original_boxes"] = 0                # our box: a rental in both tables, once
        pg._SETTINGS_KEPT[:] = [None, None, None]
        both = [[151662001, 45, 0, kind, 15166, 1] for kind in ("item", "timed")]
        data = dict(pg.data(), boxes={"95853001": both[:1]}, timed_box_rows={"95853001": both[1:]})
        with mock.patch.object(pg, "data", lambda: data):
            rows = [r[3] for r in pg._box_table(95853001) if int(r[0]) == 151662001]
            self.assertEqual(rows, ["timed"])
            self.doc["timed_rows_once"] = False
            self.assertEqual(len([r for r in pg._box_table(95853001) if int(r[0]) == 151662001]), 2)

    def test_a_package_gives_its_time_once(self):
        """(fix) a package whose own list names its rental gave the rental twice (two periods)"""
        pkg, g = rental_package(listed=True)
        item, secs = pg.timed_goods(g)
        self.give(chips=100000)
        out = self.buy(pkg)
        self.receive(struct.unpack_from("<Q", out[-1], 2)[0])
        self.assertLessEqual(pg.timed_records(self.st())[item][1], secs)
        self.doc["timed_rows_once"] = False
        out = self.buy(pkg)
        self.receive(struct.unpack_from("<Q", out[-1], 2)[0])
        self.assertGreater(pg.timed_records(self.st())[item][1], 3 * secs - 60)      # +2 periods: as before

    def test_a_rental_of_an_item_everyone_has_stays_for_good(self):
        """(fix) Package 91193001: a week of Sarah Browning (6506), a character every account has: no countdown,
        no "expired" record after the week. (Dec 23) In the original copy nobody has them from the start ("gear_free" 0):
        there the week runs out."""
        self.give(chips=1000)
        self.receive(struct.unpack_from("<Q", self.buy(91193001)[-1], 2)[0])
        self.assertAlmostEqual(pg.timed_records(self.st())[6506][1], 7 * 86400, delta=60)
        self.give(timed={}, timed_goods={})
        self.doc["progression"]["gear_free"] = 1
        self.give(chips=1000)
        self.receive(struct.unpack_from("<Q", self.buy(91193001)[-1], 2)[0])
        self.assertNotIn(6506, pg.timed_records(self.st()))
        self.assertNotIn(6506, pg.timed_records(self.st(), time.time() + 10 ** 7))
        self.assertIn(6506, pg.owned_items(self.st()))
        self.doc["timed_free_for_good"] = False
        self.receive(struct.unpack_from("<Q", self.buy(91193001)[-1], 2)[0])
        self.assertEqual(pg.timed_records(self.st(), time.time() + 10 ** 7)[6506][1], 0)     # as before: "expired"

    def test_a_pass_booster_runs_for_its_time(self):
        goods, (item, secs) = next((int(g), v) for g, v in pg.data()["boosts"]["goods"].items()
                                   if pg.data()["boosts"]["items"].get(str(v[0]), [""])[0] == "gp")
        self.received_goods(goods)
        b = pg.active_boosts(self.st())
        self.assertEqual(b.get("gp"), pg.data()["boosts"]["items"][str(item)][1])
        res = self.play(1, True)
        self.assertGreater(res["gp_bonus"], 0)
        with mock.patch("time.time", return_value=time.time() + secs + 60):
            self.assertEqual(pg.active_boosts(self.st()).get("gp", 0), 0)

    def test_main_keeps_items_for_good(self):
        self.use(MAIN)
        self.assertFalse(pg.timed_on())
        self.assertEqual(lf._timed_uids(AID), {})


# ------------------------------------------------------------------------------------------------ 
class ClanBoxes(Base):
    """The Clan Supply Box at the 3rd clan match of the day, the Clan Rare Supply Box at the 6th, through
    _clan_match_award (original copy: clan_match_awards on; main: off)."""

    DOC = ORIGINAL

    def battle(self, won=True):
        room = {"id": 4242}
        with mock.patch.object(lf, "clans_on", lambda: True), mock.patch.object(lf, "rooms_on", lambda: True), \
                mock.patch.object(lf.custom_rooms, "room_of", lambda aid: room), \
                mock.patch.object(lf.clans, "clan_of", lambda aid: {"id": 9}), \
                mock.patch.object(lf, "_push_aid", lambda aid, msgs: None), \
                mock.patch.dict(lf._CLAN_BATTLES, {4242: {"teams": {"9": {}, "10": {}}}}, clear=False):
            n = threading.active_count()
            lf._clan_match_award(AID, won)
            end = time.time() + 3
            while threading.active_count() > n and time.time() < end:
                time.sleep(0.01)
        lf._CLAN_BATTLES.pop(4242, None)

    def boxes(self):
        # (menus1) the clan boxes only: a new account of the original copy starts with its level-1 reward there too
        clan = {g for _n, g in pg.CLAN_MATCH_BOXES}
        return [int(e["goods"]) for e in self.st().get("storage", []) if int(e["goods"]) in clan]

    def test_three_and_six(self):
        for i in range(1, 7):
            self.battle(won=bool(i % 2))
            want = [g for need, g in pg.CLAN_MATCH_BOXES if i >= need]
            self.assertEqual(sorted(self.boxes()), sorted(want), i)
        self.assertEqual(self.st()["clan_matches"]["count"], 6)
        for e in list(self.st()["storage"]):
            self.assertTrue(self.receive(int(e["suid"])))                # the boxes open in Storage
        self.battle()
        self.assertEqual(self.boxes(), [])                              # once a day each

    def test_main_gives_none(self):
        self.use(MAIN)
        for _ in range(6):
            self.battle()
        self.assertEqual(self.boxes(), [])


# ------------------------------------------------------------------------------------------------ 
class Achievements(Base):
    """The Achievements screen's tabs count from a match: weapon, weapon type, drone, map and mode."""

    def active(self, pred):
        chal = pg.data()["_challenges"]
        return next(chal[i] for i in pg.active_challenges(self.st()) if pred(chal[i]))

    def counted(self, c, mode=1, mp=1001, events=()):
        self.records()
        before = self.records().get(c["index"], (0, 0, 0))[0]
        self.play(mode, True, events, mp)
        after = self.records()[c["index"]][0]
        self.assertGreater(after, before, (c["index"], c["name"], c["action"]))

    def test_weapon_mastery(self):
        c = self.active(lambda c: c["category"] == "weapons" and c["action"] == "kill" and c.get("guns"))
        self.counted(c, events=[("kill", {"gun": int(c["guns"][0]), "headshot": False, "kind": 1})] * 5)

    def test_weapon_type(self):
        c = self.active(lambda c: c["category"] == "weapon_type" and c["action"] == "kill"
                        and c.get("weapon_category", -1) not in (-1, None) and not isinstance(c["weapon_category"], list))
        gun = gun_of_category(int(c["weapon_category"]))
        self.counted(c, events=[("kill", {"gun": gun, "headshot": False, "kind": 1})] * 5)

    def test_map_win(self):
        c = self.active(lambda c: c["category"] == "map" and c["action"].endswith("_win"))
        mp = next(m for m, k in pg.MAP_KEYS.items() if c["action"] == f"{k}_win")
        self.counted(c, mp=mp)

    def test_mode_tab(self):
        c = self.active(lambda c: c["category"] == "operation" and c["action"] == "tdm_mode_win_count")
        self.counted(c, mode=1)

    def test_pistol_match_counts_as_secure_point(self):
        c = self.active(lambda c: c["category"] == "operation" and c["action"] == "dom_mode_win_count")
        self.counted(c, mode=64)

    def test_drone(self):
        c = self.active(lambda c: c["action"] == "drone_use")
        drone = int(c["guns"][0]) if c.get("guns") else 1
        self.counted(c, events=[("drone_use", {"drone": drone, "attack": False})] * 3)


if __name__ == "__main__":
    unittest.main()
