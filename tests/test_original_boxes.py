# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 23: the original copy's boxes draw from the game's own tables (progression "original_boxes",
sightline_dev/original_boxes.json): its rentals and boosts among them, nothing we put into boxes, the Specter and the
White Alien Backpack for who draws them. Rentals end to end through Storage's Receive (login_flow.receive_storage),
the inventory (items_for / new_items_for), a loadout (_equip_filter) and the store."""
import json
import os
import random
import struct
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sightline_dev import progress as pg, login_flow as lf  # noqa: E402

ORIGINAL = json.loads((ROOT / "sightline_dev" / "original_settings.json").read_text(encoding="utf-8"))
BOXES = json.loads((ROOT / "sightline_dev" / "original_boxes.json").read_text(encoding="utf-8"))
AID, OTHER = 7, 8
DAY = 86400
SUPPLY, SUPERIOR, COLLECTION, LUXURY = 93853001, 93863001, 93873001, 95123001
SPRING_7D = 95583001                    # to pick from: 17 weapon skins for 7 days
CHARACTER_7D, CHARACTER = 95133001, 95143001
SPECTER, SPECTER_GOODS, SPECTER_7D = 6517, 65170001, 65172001
ALIEN, ALIEN_GOODS = 15136, 151360002


class S:
    account_id = AID
    launch_id = b"ob" * 4


def records(frames) -> dict:
    """{uid: {goods, state, left}} of the AddCharacterItem records (B7)."""
    out = {}
    for f in frames:
        if f[:1] == b"\xb7":
            for o in range(1, len(f) - 125, 126):
                uid, goods, state = struct.unpack_from("<QII", f, o)
                out[uid] = {"goods": goods, "state": state, "left": struct.unpack_from("<I", f, o + 112)[0]}
    return out


def prize(frames) -> tuple:
    """(item uid or None, goods, effect grade, term) as the box page reads its message (0x1401f1830: ac 0f, ac 04)."""
    got = [f for f in frames if f[:2] in (b"\xac\x0f", b"\xac\x04")]
    assert len(got) == 1, got
    f = got[0]
    if f[1] == 0x0F:
        assert len(f) == 15
        return (None, *struct.unpack_from("<IB", f, 10), 0)
    assert len(f) == 2 + 8 + 126 + 9
    return (*struct.unpack_from("<QI", f, 10), *struct.unpack_from("<BI", f, 140))


class Base(unittest.TestCase):
    DOC = ORIGINAL

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = pg.Store(os.path.join(self.tmp.name, "progress.json"))
        self.doc = json.loads(json.dumps(self.DOC))
        self.now = time.time()
        for obj, name, value in ((pg, "STORE", self.store), (pg, "_match_settings", lambda: self.doc),
                                 (lf, "match_settings", lambda: self.doc),
                                 (lf, "EQUIP_PATH", os.path.join(self.tmp.name, "equips.json")),
                                 (lf, "_storage_resync_later", lambda session: None),
                                 (pg.time, "time", lambda: self.now),
                                 (lf, "progress_state", lambda aid, cached_only=False, fresh=False:
                                  pg.peek(aid, self.store))):
            if hasattr(obj, name):
                self.addCleanup(setattr, obj, name, getattr(obj, name))
                setattr(obj, name, value)
        self.addCleanup(lambda: pg._SETTINGS_KEPT.__setitem__(slice(None), [None, None, None]))
        self.addCleanup(lf._KEEP.__setitem__, "progress_remote", lf._KEEP.get("progress_remote"))
        lf._KEEP["progress_remote"] = None
        pg._SETTINGS_KEPT[:] = [None, None, None]
        lf._OWNED_CACHE.clear()
        lf._OWNED_ITEMS_MEMO.clear()
        self.addCleanup(lf._OWNED_CACHE.clear)
        self.addCleanup(lf._OWNED_ITEMS_MEMO.clear)
        self.addCleanup(lf._SENT_ITEMS.pop, S.launch_id, None)
        for aid in (AID, OTHER):
            self.store.get(aid)

    def st(self, aid=AID):
        return pg.peek(aid, self.store)

    def change(self, fn, aid=AID):
        return pg.update(aid, fn, store=self.store)

    def file(self, goods):
        return self.change(lambda st: pg.to_storage(st, goods, 0))["suid"]

    def receive(self, goods, choice=0):
        """A goods from Storage, as the game's Receive / Open sends it."""
        return lf.receive_storage(S(), b"\xb7" + struct.pack("<QI", self.file(goods), choice) + b"\x00")

    def uid(self, item):
        return lf._ITEM_UID_BASE + int(pg.data()["positions"][str(item)])

    def inventory(self, aid=AID):
        return records(lf.items_for(aid, S.launch_id))


class Tables(Base):
    def test_every_box_of_ours_too_is_the_games(self):
        for box in pg.data()["boxes"]:
            if box in BOXES["boxes"]:
                self.assertEqual(pg._box_table(box), BOXES["boxes"][box], box)

    def test_nothing_of_ours_in_them(self):
        for box in pg.data()["boxes"]:
            own = {r[0] for r in BOXES["boxes"].get(box, [])}
            self.assertFalse(own & pg.pending_goods(), box)
        self.assertNotIn(306761001, {r[0] for r in pg._box_table(SUPERIOR)})
        self.assertEqual((len(pg._box_table(SUPPLY)), len(pg._box_table(COLLECTION))), (998, 1122))

    def test_every_rental_has_its_time(self):
        n = 0
        for box, rows in BOXES["boxes"].items():
            for r in rows:
                if r[3] == "timed":
                    item, secs = pg.timed_goods(r[0])
                    self.assertEqual(item, r[4])
                    self.assertIn(secs, [d * DAY for d in (1, 3, 7, 14, 30, 90)], r)
                    n += 1
                elif r[3] == "boost":
                    self.assertIn(r[0], pg.data()["_boost_goods"])
        self.assertEqual(n, 760)

    def test_off_our_own_boxes(self):
        self.doc["progression"]["original_boxes"] = 0
        self.doc["progression"]["timed_items"] = 0
        for box, rows in pg.data()["boxes"].items():
            self.assertEqual(pg._box_table(box), rows)
        self.assertEqual(pg.original_boxes(), {})
        self.assertEqual(pg.box_only_items(), frozenset())
        self.assertIsNone(pg._storable(SPRING_7D))
        self.assertIn(self.uid(SPECTER), lf.locked_uids())

    def test_the_draw_goes_by_the_games_weights(self):
        rng = random.Random(5)
        rows = BOXES["boxes"][str(COLLECTION)]
        total = sum(r[1] for r in rows)
        want = sum(r[1] for r in rows if r[3] == "boost") / total         # the two 1-day boosts: over a tenth of it
        with mock.patch.object(pg, "_log"):
            got = sum(1 for _ in range(4000) if "boost" in pg.open_box({}, COLLECTION, rng)["got"]) / 4000
        self.assertAlmostEqual(got, want, delta=0.03)

    def test_pick_boxes(self):
        for box in BOXES["choice"]:
            self.assertTrue(pg.is_select_box(box))
        self.assertFalse(pg.is_select_box(SUPPLY))


class PrizeTerm(Base):
    """What stands in the brackets behind a prize's name (Dec 24, a tester)."""

    def open(self, row):
        with mock.patch.object(pg, "open_box", side_effect=lambda st, goods, rng=None, choice=None: self.drawn(st, row)):
            return self.receive(SUPPLY)

    def drawn(self, st, row):
        real = pg.open_box.__wrapped__ if hasattr(pg.open_box, "__wrapped__") else self.real
        with mock.patch.object(pg, "_box_table", lambda goods: [row]):
            return real(st, SUPPLY)

    def setUp(self):
        super().setUp()
        self.real = pg.open_box

    def row(self, kind, box=None):
        return next(r for b, rows in BOXES["boxes"].items() for r in rows if r[3] == kind and box in (None, int(b)))

    def test_a_rental(self):
        row = next(r for r in BOXES["boxes"][str(SUPPLY)] if r[0] == 31062001)        # a bullet for one day
        got = self.open(row)
        self.assertEqual(prize(got), (self.uid(row[4]), row[0], row[2], DAY))
        frame = next(f for f in got if f[:2] == b"\xac\x04")
        self.assertIn(b"\xb7" + frame[10:136], got[:got.index(frame)])         # the very record that came before it

    def test_one_the_player_has_for_good_stays_so(self):
        row = self.row("timed", SUPPLY)
        self.change(lambda st: st.setdefault("bought", []).append(row[4]))
        uid, goods, _g, _t = prize(self.open(row))
        self.assertEqual((uid, goods), (self.uid(row[4]), json.loads((ROOT / "sightline_dev" / "unlock_goods.json").read_text())["goods"][uid - lf._ITEM_UID_BASE]))
        self.assertNotIn(str(row[4]), self.st().get("timed") or {})

    def test_a_boost(self):
        row = self.row("boost")
        got = self.open(row)
        uid, goods, _g, term = prize(got)
        self.assertEqual((goods, term), (row[0], pg.data()["_boost_goods"][row[0]][1]))
        last = [f for f in got if f[:1] == b"\xb7"][-1]              # the lobby's icon afterwards
        self.assertGreater(got.index(last), next(i for i, f in enumerate(got) if f[:2] == b"\xac\x04"))
        self.assertEqual(struct.unpack_from("<Q", last, 1)[0], uid)

    def test_a_ticket_is_counted(self):
        row = next(r for rows in BOXES["boxes"].values() for r in rows if r[0] == lf.CHARM_SLOT_TICKET)
        self.assertEqual(prize(self.open(row)), (self.uid(row[4]), row[0], row[2], 1))

    def test_everything_else_as_before(self):
        for kind in ("item", "gp", "chip"):
            row = self.row(kind)
            self.assertEqual(prize(self.open(row)), (None, row[0], row[2], 0))

    def test_off(self):
        self.doc["box_prize_term"] = False
        row = self.row("timed", SUPPLY)
        self.assertEqual(prize(self.open(row)), (None, row[0], row[2], 0))


class Rentals(Base):
    def setUp(self):
        super().setUp()
        self.goods, _w, _g, _k, self.item, _n = next(
            r for r in BOXES["boxes"][str(SPRING_7D)] if r[4] not in pg.owned_items(self.st()))
        self.u = self.uid(self.item)

    def test_drawn_kept_for_its_time_then_gone(self):
        self.assertNotIn(self.u, self.inventory())
        got = self.receive(SPRING_7D, self.goods)
        rec = records(got)[self.u]
        self.assertEqual((rec["goods"], rec["state"]), (self.goods, 3))
        self.assertAlmostEqual(rec["left"], 7 * DAY, delta=2)
        uid, goods, _grade, term = prize(got)                                # "... [7D]" on the box page
        self.assertEqual((uid, goods, term), (self.u, self.goods, 7 * DAY))
        self.assertNotIn(SPRING_7D, [e["goods"] for e in self.st().get("storage") or []])
        self.assertAlmostEqual(self.inventory()[self.u]["left"], 7 * DAY, delta=2)      # and at the next login
        # in a loadout while it runs
        equip = lf._equip_reply(0, 2, 0, self.u)
        self.assertEqual(lf._equip_filter(AID, [equip]), [equip])
        self.now += 7 * DAY + 5
        self.assertEqual(lf._equip_filter(AID, [equip]), [])
        rec = records(lf.new_items_for(AID, S.launch_id))[self.u]            # the lobby after a match: expired
        self.assertEqual((rec["goods"], rec["state"], rec["left"]), (self.goods, 4, 0))
        self.change(lambda st: pg.login_day(st, self.now))
        self.assertNotIn(self.item, pg.owned_items(self.st()))
        self.assertEqual(self.st()["timed"], {})

    def test_drawn_again_the_time_adds_up_and_the_game_is_told(self):
        self.receive(SPRING_7D, self.goods)
        self.now += DAY
        rec = records(self.receive(SPRING_7D, self.goods))[self.u]
        self.assertAlmostEqual(rec["left"], 13 * DAY, delta=2)

    def test_after_a_match_with_it_the_rental_keeps_its_time_and_its_kills(self):
        """the gun's record goes out again after every match (weapon_record_frames): with the rental's goods and time,
        and a rental that grows later keeps the kills"""
        self.inventory()
        self.receive(SPRING_7D, self.goods)
        lf.new_items_for(AID, S.launch_id)
        gun = int(pg.data()["_skin_gun"][self.item])
        self.change(lambda st: st.setdefault("weapon_rec", {}).update({str(gun): {"kills": 12, "shots": 90, "hits": [40]}}))
        frames = lf.weapon_record_frames(AID, [gun], S.launch_id)
        rec = records(frames)
        self.assertEqual(rec[self.u]["goods"], self.goods)
        self.assertAlmostEqual(rec[self.u]["left"], 7 * DAY, delta=2)
        block = lambda fs: next(f[o + 16:o + 112] for f in fs if f[:1] == b"\xb7" for o in range(1, len(f) - 125, 126)
                                if struct.unpack_from("<Q", f, o)[0] == self.u)      # noqa: E731
        self.assertTrue(any(block(frames)))
        again = self.receive(SPRING_7D, self.goods)
        self.assertAlmostEqual(records(again)[self.u]["left"], 14 * DAY, delta=2)
        self.assertEqual(block(again), block(frames))

    def test_owned_for_good_stays_for_good(self):
        self.change(lambda st: st.setdefault("owned", []).append(self.item))
        before = dict(self.st())
        got = self.receive(SPRING_7D, self.goods)
        self.assertNotIn(self.u, records(got))
        self.assertNotIn(str(self.item), self.st().get("timed") or {})
        self.assertEqual((self.st()["gp"], self.st()["chips"]), (before["gp"], before["chips"]))     # no GP for it

    def test_a_rental_can_be_bought_and_is_then_for_good(self):
        goods, item = next((r[0], r[4]) for rows in BOXES["boxes"].values() for r in rows if r[3] == "timed"
                           and any(v[0] == r[4] for v in pg.data()["chip_shop"].values())
                           and r[4] not in pg.owned_items(self.st()))
        shop = next(int(g) for g, v in pg.data()["chip_shop"].items() if v[0] == item)
        self.change(lambda st: (st.update(chips=100000), pg.grant_timed(st, goods)))
        with mock.patch.object(pg, "skin_sale_rule", lambda i: ""), mock.patch.object(pg, "_price_for", lambda g, p, x: x):
            out = lf.progress_change(AID, "buy", {"goods": shop})["result"]
        if out["reason"] == "not for sale":
            self.skipTest("the store refuses this one")
        self.assertTrue(out["ok"], out)
        self.assertIn(item, out["new"])
        rec = records(lf._arrived_frames(AID, [self.uid(item)]))[self.uid(item)]
        self.assertEqual(rec["left"], 10000)                                 # a plain record, no time on it
        self.now += 400 * DAY
        self.assertIn(item, pg.owned_items(self.st()))

    def test_a_rented_gun_takes_its_attachments(self):
        st, had = self.st(), pg.attachment_items(self.st())
        gun = pg.data()["_skin_gun"][self.item]
        levels = {str(gun): 1000000}
        with mock.patch.object(pg, "weapon_level", lambda _st, g: 100 if str(g) in levels else 1):
            had = pg.attachment_items(st)
            self.receive(SPRING_7D, self.goods)
            self.assertGreater(len(pg.attachment_items(self.st())), len(had))

    def test_a_boost_starts(self):
        row = next(r for r in BOXES["boxes"][str(COLLECTION)] if r[3] == "boost")
        with mock.patch.object(pg, "_box_table", lambda g: [list(row)]):
            out = self.change(lambda st: pg.open_box(st, COLLECTION))
        self.assertEqual(out["box"]["goods"], row[0])
        self.assertEqual(out["boost"]["seconds"], pg.data()["_boost_goods"][row[0]][1])
        self.assertTrue(self.st()["boosts"])

    def test_the_calendars_ammo_box_is_the_box(self):
        got = self.change(lambda st: pg.login_day(st, self.now))
        self.assertEqual((got["days"], got["storage"]["goods"]), (1, 95443001))
        self.assertTrue(pg.is_select_box(95443001))
        self.doc["progression"]["original_boxes"] = 0
        got = self.change(lambda st: pg.login_day(st, self.now), aid=OTHER)
        self.assertNotEqual(got["storage"]["goods"], 95443001)


class Hidden(Base):
    """What the server hides from everyone and the game's boxes give."""
    def test_which(self):
        self.assertEqual(pg.box_only_items(), {SPECTER, ALIEN})

    def test_nobody_has_them_by_itself(self):
        inv = self.inventory()
        for i in (SPECTER, ALIEN):
            self.assertNotIn(self.uid(i), inv)
            self.assertNotIn(i, pg.owned_items(self.st()))

    def test_specter_picked(self):
        self.inventory()
        rec = records(self.receive(CHARACTER, SPECTER_GOODS))[self.uid(SPECTER)]
        self.assertEqual((rec["goods"], rec["left"]), (SPECTER_GOODS, 10000))
        self.assertIn(self.uid(SPECTER), self.inventory())
        self.assertNotIn(self.uid(SPECTER), self.inventory(OTHER))
        equip = lf._equip_reply(0, 1, 0xFF, self.uid(SPECTER))
        self.assertEqual(lf._equip_filter(AID, [equip]), [equip])
        self.assertEqual(lf._equip_filter(OTHER, [equip]), [])

    def test_specter_for_a_week(self):
        self.inventory()
        rec = records(self.receive(CHARACTER_7D, SPECTER_7D))[self.uid(SPECTER)]
        self.assertEqual(rec["goods"], SPECTER_7D)
        self.assertAlmostEqual(rec["left"], 7 * DAY, delta=2)
        self.now += 8 * DAY
        self.assertNotIn(self.uid(SPECTER), self.inventory())

    def test_the_backpack_is_drawn(self):
        row = next(r for r in BOXES["boxes"][str(LUXURY)] if r[4] == ALIEN)
        self.assertEqual((row[0], row[1], row[3]), (ALIEN_GOODS, 650, "item"))
        rng = random.Random(3)
        st = self.change(lambda st: [pg.open_box(st, LUXURY, rng) for _ in range(1500)] and dict(st))
        self.assertIn(ALIEN, st["owned"])
        self.assertIn(self.uid(ALIEN), self.inventory())
        self.assertNotIn(self.uid(ALIEN), self.inventory(OTHER))


class OtherTables(Base):
    """match_settings "original_tables": the game's own values where ours come from the launcher's copy."""
    def test_on(self):
        self.assertEqual(lf.item_camo(21244), (135, None))
        self.assertTrue(pg.store_refused(212440001))
        rules = lf._load_json_trusted(lf.ATTACH_SLOTS_PATH, {})
        self.assertTrue(lf._outside_allow(rules, 189, 102))          # armor-piercing bullets on a shotgun
        self.assertFalse(lf._outside_allow(rules, 1, 102))

    def test_off(self):
        self.doc.pop("original_tables")
        self.assertEqual(lf.item_camo(21244), (0, 10145))
        self.assertFalse(lf._outside_allow(lf._load_json_trusted(lf.ATTACH_SLOTS_PATH, {}), 189, 102))
        self.assertNotIn(212440001, pg.store_hidden())


class NewSettings(unittest.TestCase):
    def test_an_update_adds_the_new_ones_in_the_progression_block(self):
        import run_server
        with tempfile.TemporaryDirectory() as tmp:
            dst, src = Path(tmp, "match_settings.json"), Path(tmp, "new.json")
            dst.write_text(json.dumps({"self_hosted": True, "a": 1, "progression": {"xp_rate": 3, "timed_items": 1}}))
            src.write_text(json.dumps({"self_hosted": True, "a": 2, "b": 5,
                                       "progression": {"xp_rate": 1, "timed_items": 1, "original_boxes": 1}}))
            run_server._new_original_settings(dst, src)
            self.assertEqual(json.loads(dst.read_text()), {"self_hosted": True, "a": 1, "b": 5, "progression": {
                "xp_rate": 3, "timed_items": 1, "original_boxes": 1}})


if __name__ == "__main__":
    unittest.main()
