# SPDX-License-Identifier: AGPL-3.0-only
"""The progression rules the Oct 25 vote picked (progress.DEFAULTS): skins
earned (Gold as official, Nebula for a quarter of the weapon exp), boxes
without duplicates, chips from challenges for the chip shop, the old battle
passes' rewards per level, and a one-time fresh start. Oct 26 (the owner): guns
are bought with GP again and attachments come with weapon levels, to test
every unlock system after a second fresh start; every gun free from day one
(all_guns) stays a setting."""

from pathlib import Path
import json
import os
import random
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import progress as pg  # noqa: E402

D = pg.data()
AK = 1


def gun_skins(gun, kinds):
    return [s for s in D["weapons"][str(gun)]["skins"] if len(s) > 2 and s[2] in kinds]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self._settings = pg.settings
        pg.settings = lambda ms=None: dict(pg.DEFAULTS, accounts=[1])
        self.addCleanup(setattr, pg, "settings", self._settings)
        self.st = pg.new_state()


class GunsAndSkins(Base):
    def own_ak(self):
        self.st.setdefault("owned", []).append(D["weapons"][str(AK)]["base"])

    def test_guns_are_bought_again(self):
        # Oct 26: the starter guns, the rest bought with GP
        have = pg.owned_items(self.st)
        self.assertIn(D["weapons"]["5"]["base"], have)                    # K2C, a starter gun
        self.assertNotIn(D["weapons"][str(AK)]["base"], have)
        self.assertFalse(pg.owns_gun(self.st, AK))
        self.st["gp"] = 10 ** 6
        ok, why, new = pg.buy(self.st, D["weapons"][str(AK)]["goods"])
        self.assertTrue(ok, why)
        self.assertTrue(pg.owns_gun(self.st, AK))
        self.assertEqual(new, [D["weapons"][str(AK)]["base"]])            # the gun, no skins
        self.assertTrue(set(D["free_items"]) - pg.NOBODYS_ITEMS <= pg.owned_items(self.st))  # gear, characters, emotes

    def test_every_gun_and_attachment_from_day_one_is_a_setting(self):
        pg.settings = lambda ms=None: dict(pg.DEFAULTS, accounts=[1], all_guns=1)
        have = pg.owned_items(self.st)
        self.assertTrue({w["base"] for w in D["weapons"].values()} <= have)
        self.assertTrue({int(i) for i in D["attachments"]["family"]} - pg.NOBODYS_ITEMS <= have)
        self.assertTrue(pg.owns_gun(self.st, AK))
        self.assertTrue(pg.attachment_allowed(self.st, AK, 99999))
        ok, why, _new = pg.buy(self.st, D["weapons"][str(AK)]["goods"])
        self.assertEqual((ok, why), (False, "owned"))

    def test_skins_are_earned(self):
        self.own_ak()
        have = pg.owned_items(self.st)
        plain = gun_skins(AK, (1, 9))
        self.assertTrue(plain)
        self.assertFalse({s[0] for s in plain} & have)            # no free skins
        gold = gun_skins(AK, (pg.SKIN_UNLOCK_CHALLENGE,))[0]
        self.assertNotIn(gold[0], have)
        self.st["challenges"]["done"].append(gold[3])             # Mastery V done
        self.assertIn(gold[0], pg.owned_items(self.st))
        bought = plain[0][0]
        self.st.setdefault("owned", []).append(bought)            # won in a box / bought
        self.assertIn(bought, pg.owned_items(self.st))

    def test_weapon_exp_runs_at_twice_the_official_rate(self):
        """Oct 25 vote: x4 (Nebula in a quarter of the official grind); Oct 26
        evening, the owner: half as fast, x2."""
        self.own_ak()
        nebula = [s for s in gun_skins(AK, (pg.SKIN_UNLOCK_WEAPON_LEVEL,)) if s[3] == 100][0]
        top = max(t for t in D["weapon_levels"][str(AK)]["targets"] if t > 0)
        kills = [["kill", {"gun": AK, "headshot": False}]] * 100
        res = pg.apply_match(self.st, {"mode": 1, "map": 1017, "won": True, "score": 0, "events": kills})
        self.assertEqual(res["weapons"][str(AK)]["gain"], 100 * 100 * 2)
        self.st["weapons"][str(AK)] = top // 4
        self.assertLess(pg.weapon_level(self.st, AK), 100)
        pg.add_weapon_exp(self.st, AK, top)
        self.assertEqual(pg.weapon_level(self.st, AK), 100)
        self.assertIn(nebula[0], pg.owned_items(self.st))
        # about 1,700 kills (100 exp a kill, x4), not the official ~6,800
        self.assertLess(top / (100 * 4), 2000)


class Boxes(Base):
    def setUp(self):
        super().setUp()
        self.box = "93853001"
        self.table = D["boxes"][self.box]

    def test_a_box_never_gives_something_the_player_has(self):
        items = [int(r[4]) for r in self.table if r[3] == "item"]
        self.st["owned"] = sorted(set(self.st["owned"]) | set(items[1:]))     # all but one
        res = pg.open_box(self.st, int(self.box), random.Random(7))
        self.assertEqual(res["got"], {"item": items[0]})
        again = pg.open_box(self.st, int(self.box), random.Random(7))         # nothing new left
        self.assertIn("gp", again["got"])
        self.assertNotIn("item", again["got"])

    def test_a_selection_box_pick_is_kept_and_a_repeat_pays_gp(self):
        table = D["boxes"]["92863001"]                       # B Level Primary Box
        pick = table[42]
        first = pg.open_box(self.st, 92863001, random.Random(1), choice=pick[0])
        self.assertEqual(first["got"], {"item": pick[4]})
        gp0 = self.st["gp"]
        again = pg.open_box(self.st, 92863001, random.Random(1), choice=pick[0])
        self.assertIn("gp", again["got"])
        self.assertGreater(self.st["gp"], gp0)

    def test_an_account_that_owns_everything_rolls_the_whole_box(self):
        # Oct 27, the owner's Try Again test: on their unlock-all account every box
        # paid 5,000 GP (no duplicates, and they own everything)
        pg.settings = lambda ms=None: dict(pg.DEFAULTS, accounts=[1], unlock_all_accounts=[1])
        self.st["aid"] = 1
        rng = random.Random(5)
        got = [pg.open_box(self.st, int(self.box), rng)["got"] for _ in range(20)]
        self.assertTrue(any("item" in g for g in got))
        pick = D["boxes"]["92863001"][42]
        self.assertEqual(pg.open_box(self.st, 92863001, rng, choice=pick[0])["got"], {"item": pick[4]})

    def test_a_skin_of_a_gun_counts_as_the_gun(self):
        # Nov 2, (a player): a Supply Box paid the plain VSS to
        # a player with the MultiCam VSS; now it draws something else
        vss = next(w for w in D["weapons"].values() if w["base"] == 120)
        multicam = 30423
        self.assertIn(multicam, [sk[0] for sk in vss["skins"]])
        items = [int(r[4]) for r in self.table if r[3] == "item"]
        self.assertIn(120, items)
        self.st["owned"] = sorted(set(self.st["owned"]) | (set(items) - {120}) | {multicam})
        res = pg.open_box(self.st, int(self.box), random.Random(7))
        self.assertNotIn("item", res["got"])                              # nothing new: GP
        self.assertIn("gp", res["got"])
        pg.settings = lambda ms=None: dict(pg.DEFAULTS, accounts=[1], box_skin_is_gun=0)
        self.assertEqual(pg.open_box(self.st, int(self.box), random.Random(7))["got"], {"item": 120})

    def test_gp_last(self):
        # Nov 29, a player: GP only once the box has no item left the player lacks (box_gp_last, off by default)
        box = "95123001"                                                   # Kalli's Summer Box: items and GP rows
        table = D["boxes"][box]
        self.assertTrue(any(r[3] == "gp" for r in table))
        rng = random.Random(11)
        on = lambda ms=None: dict(pg.DEFAULTS, accounts=[1], box_gp_last=1)
        pg.settings = on
        got = [pg.open_box(self.st, int(box), rng)["got"] for _ in range(60)]
        self.assertTrue(all("item" in g for g in got))                     # items only while some are left
        items = [int(r[4]) for r in table if r[3] == "item"]
        self.st["owned"] = sorted(set(self.st["owned"]) | set(items))
        self.assertIn("gp", pg.open_box(self.st, int(box), rng)["got"])     # then GP
        pg.settings = lambda ms=None: dict(pg.DEFAULTS, accounts=[1])
        self.st["owned"] = []
        rng = random.Random(11)
        got = [pg.open_box(self.st, int(box), rng)["got"] for _ in range(60)]
        self.assertTrue(any("gp" in g for g in got))                       # off: GP rows draw as before
        self.assertEqual(pg.DEFAULTS["box_gp_last"], 0)

    def test_pity_every_fifth_open(self):
        # Nov 29, the owner (box_pity 5)
        box = "95123001"                                                   # Cool Luxury Box: items and GP rows
        pg.settings = lambda ms=None: dict(pg.DEFAULTS, accounts=[1], box_pity=5)
        rng = random.Random(4)
        run = 0
        items = {int(r[4]) for r in D["boxes"][box] if r[3] == "item"}
        for _ in range(400):
            have = pg.owned_items(self.st)
            if not [r for r in pg._lacking_items(box, have | pg.skin_gun_bases(have)) if pg._skin_of(r[4])]:
                break                                                      # all owned: GP, as before
            got = pg.open_box(self.st, int(box), rng)["got"]
            if "item" in got and pg._skin_of(got["item"]):
                run = 0
            else:
                run += 1
                self.assertLess(run, 5)                                    # never 5 opens in a row without a skin
        self.assertEqual(self.st["box_pity"].get(box, 0), run)
        # four misses in a row: the fifth draws an item even with an rng that always lands on the GP row
        self.st["owned"], self.st["box_pity"] = [], {box: 4}
        live = pg.data()["boxes"]                                          # (another test may have reloaded data())
        table = live[box]
        live[box] = sorted(table, key=lambda r: r[3] != "gp")
        self.addCleanup(live.__setitem__, box, table)
        low = type("R", (), {"random": lambda self: 0.0})()
        self.assertIn("item", pg.open_box(self.st, int(box), low)["got"])
        self.assertNotIn(box, self.st["box_pity"])                         # reset
        self.assertIn("gp", pg.open_box(self.st, int(box), low)["got"])     # back to the usual draw
        self.assertEqual(self.st["box_pity"][box], 1)
        pg.settings = lambda ms=None: dict(pg.DEFAULTS, accounts=[1])
        self.assertEqual(pg.DEFAULTS["box_pity"], 0)
        self.st["box_pity"] = {box: 9}
        self.assertIn("gp", pg.open_box(self.st, int(box), low)["got"])     # off: no pity

    def test_pity_best_grade_by_the_11th(self):
        # Dec 2, the owner: ten opens without a gun skin, the 11th is a top-grade skin they lack
        box = "93853001"
        pg.settings = lambda ms=None: dict(pg.DEFAULTS, accounts=[1], box_pity=11, box_pity_best=1)
        have = pg.owned_items(self.st)
        lacking = [r for r in pg._lacking_items(box, have | pg.skin_gun_bases(have)) if pg._skin_of(r[4])]
        top = max(pg._skin_of(r[4])[0] for r in lacking)
        self.assertTrue(any(pg._skin_of(r[4])[0] < top for r in lacking))     # the box has lower grades too
        for seed in range(12):
            self.st["owned"], self.st["box_pity"] = [], {box: 10}
            got = pg.open_box(self.st, int(box), random.Random(seed))["got"]
            self.assertEqual(pg._skin_of(got["item"])[0], top)
            self.assertNotIn(box, self.st["box_pity"])
        self.assertEqual(pg.DEFAULTS["box_pity_best"], 0)

    def test_pity_counts_gun_skins(self):
        # Nov 29, a player: the Supply Box is mostly costumes and attachments
        box = "93853001"
        pg.settings = lambda ms=None: dict(pg.DEFAULTS, accounts=[1], box_pity=5)
        rng = random.Random(9)
        run = 0
        for _ in range(200):
            have = pg.owned_items(self.st)
            if not [r for r in pg._lacking_items(box, have | pg.skin_gun_bases(have)) if pg._skin_of(r[4])]:
                break
            got = pg.open_box(self.st, int(box), rng)["got"]
            if "item" in got and pg._skin_of(got["item"]):
                run = 0
            else:
                run += 1
                self.assertLess(run, 5)                                    # a gun skin at least every 5th open

    def test_a_finished_box_gives_another_box(self):
        # Nov 29, the owner: all skins of a box owned -> a different box with a skin they don't own (box_swap)
        box = "96073001"                                                   # Kalli's Summer Box, 30 chips
        items = {int(r[4]) for r in D["boxes"][box] if r[3] == "item"}
        self.st["owned"] = sorted(set(self.st["owned"]) | items)
        rng = random.Random(2)
        pg.settings = lambda ms=None: dict(pg.DEFAULTS, accounts=[1])
        self.assertIn("gp", pg.open_box(self.st, int(box), rng)["got"])     # off: GP as before
        pg.settings = lambda ms=None: dict(pg.DEFAULTS, accounts=[1], box_swap=1)
        n0 = len(self.st.get("storage") or [])
        res = pg.open_box(self.st, int(box), rng)
        other = res["got"]["box"]
        self.assertNotEqual(str(other), box)
        price, cur = D["box_shop"][str(other)]
        self.assertEqual(cur, "chips")
        self.assertLessEqual(price, 30)                                    # never a dearer box
        have = pg.owned_items(self.st)
        self.assertTrue(pg._lacking_items(other, have | pg.skin_gun_bases(have)))
        self.assertEqual(res["box"]["goods"], other)
        self.assertEqual(len(self.st["storage"]), n0 + 1)
        self.assertEqual(self.st["storage"][-1]["goods"], other)
        self.assertEqual(res["storage"], [self.st["storage"][-1]])
        # nothing cheaper left to give: GP
        for g, (p_, c) in D["box_shop"].items():
            if c == "chips" and p_ <= 30:
                self.st["owned"] = sorted(set(self.st["owned"]) | {int(r[4]) for r in D["boxes"].get(g, []) if r[3] == "item"})
        self.assertIn("gp", pg.open_box(self.st, int(box), rng)["got"])

    def test_a_funding_box_is_never_swapped(self):
        """Nov 29, a player's report"""
        pg.settings = lambda ms=None: dict(pg.DEFAULTS, accounts=[1], box_swap=1)
        rng = random.Random(4)
        for box in ("93053001", "93673001", "93663001"):                 # CHIP / GP Funding Boxes: only currency
            self.assertFalse(any(r[3] == "item" for r in D["boxes"][box]))
            for _ in range(10):
                got = pg.open_box(self.st, int(box), rng)["got"]
                self.assertTrue("gp" in got or "chips" in got, got)

    def test_many_boxes_no_duplicates(self):
        rng = random.Random(3)
        got = []
        for _ in range(40):
            r = pg.open_box(self.st, int(self.box), rng)
            if "item" in r["got"]:
                got.append(r["got"]["item"])
        self.assertEqual(len(got), len(set(got)))


class Chips(Base):
    def test_challenges_pay_chips_by_step(self):
        chal = {c["name"]: c for c in D["challenges"]}
        self.assertEqual(pg.challenge_chips(chal["M4A1 mastery I"]), 5)
        self.assertEqual(pg.challenge_chips(chal["M4A1 mastery V"]), 50)
        daily = next(c for c in D["challenges"] if c["category"].startswith("daily"))
        self.assertEqual(pg.challenge_chips(daily), 10)
        got = pg._pay_challenge(self.st, chal["M4A1 mastery V"])
        self.assertEqual((got["chips"], self.st["chips"]), (50, 50))

    def test_the_chip_shop(self):
        goods, (item, price) = next((g, r) for g, r in D["chip_shop"].items()
                                    if r[0] not in pg.owned_items(self.st)
                                    and not pg.skin_sale_rule(r[0]))      # Oct 26: by rarity
        ok, why, _ = pg.buy(self.st, int(goods))
        self.assertEqual((ok, why), (False, "chips"))
        self.st["chips"] = price + 3
        ok, why, new = pg.buy(self.st, int(goods))
        self.assertTrue(ok, why)
        self.assertEqual(self.st["chips"], 3)
        self.assertIn(item, pg.owned_items(self.st))
        self.assertEqual(pg.buy(self.st, int(goods))[1], "owned")


class BattlePass(Base):
    def test_levels_file_the_old_battle_pass_rewards_in_order(self):
        # the Oct 25 stand-in, off since the battle pass screen works (Oct 26)
        self.assertEqual(pg.DEFAULTS["battle_pass_per_level"], 0)
        pg.settings = lambda ms=None: dict(pg.DEFAULTS, accounts=[1], battle_pass_per_level=1)
        ops = D["operation_rewards"]
        first_item = next(g for g in ops if D["goods"][str(g)]["kind"] == "item")
        self.st["owned"].append(D["goods"][str(first_item)]["item"])    # already has the first one
        given = pg.add_xp(self.st, pg.level_floor(3))                   # level 1 -> 3
        stored = [e["goods"] for e in self.st["storage"]]
        have = pg.owned_items(self.st)
        expect = [g for g in ops if D["goods"][str(g)]["kind"] != "item"
                  or D["goods"][str(g)]["item"] not in have][:2]          # owned ones are skipped
        for g in expect:
            self.assertIn(pg._storable(g)[0], stored)
        self.assertEqual(len([x for x in given if x["level"] in (2, 3)]), len(stored))
        self.assertGreater(self.st["bp_next"], 2)


class FreshStart(unittest.TestCase):
    def test_once_with_a_backup(self):
        tmp = tempfile.mkdtemp()
        path = os.path.join(tmp, "progress.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"v": 1, "accounts": {"5": {"gp": 7, "xp": 99999, "rev": 41, "owned": [101]}}}, fh)
        saved = pg.STATE_PATH
        pg.STATE_PATH = path
        self.addCleanup(setattr, pg, "STATE_PATH", saved)
        store = pg.Store(path)
        st = store.get(5)
        self.assertEqual((st["xp"], st["gp"], st["rev"]), (0, pg.settings()["start_gp"], 42))
        backup = os.path.join(tmp, f"progress-before-{pg.FRESH_START}.json")
        with open(backup, encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["accounts"]["5"]["xp"], 99999)
        pg.update(5, lambda s: s.update(gp=123), store=store)
        again = pg.Store(path)                                    # the next start: no second reset
        self.assertEqual(again.get(5)["gp"], 123)

    def test_other_stores_are_left_alone(self):
        tmp = tempfile.mkdtemp()
        path = os.path.join(tmp, "progress.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"v": 1, "accounts": {"5": {"gp": 7, "rev": 1}}}, fh)
        self.assertEqual(pg.Store(path).get(5)["gp"], 7)


if __name__ == "__main__":
    unittest.main()
