# SPDX-License-Identifier: AGPL-3.0-only
"""Profile card and View Info (Oct 26, the owner).

- Every real player's AddPlayer carried the recorded player's emblem, title
  and dog tag (the loadout block's x2 refs) and level (the u16 after the
  block): the scoreboard showed someone else's level, banner and icon.
- Emblems, titles and dog tags (item type 7) were left out of the item list
  (trimmed list, progression) unless already equipped.
- View Info (UserInfo 6c 60 <name>) was answered with EnterLobby.
"""
import json
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import clans, login_flow as lf, progress  # noqa: E402
from sightline_dev.testpaths import REPLAY_17 as _REPLAY_17  # noqa: E402

REPLAY = Path(_REPLAY_17)


class S:
    account_id = 93
    launch_id = b"c" * 8


def slots():
    return json.load(open(lf.UNLOCK_SLOTS_PATH))["slots"]


def custom_uid(slot, n=0):
    """The n-th emblem / title / dog tag the game can show (one with an icon)."""
    hidden = progress.data()["_custom_hidden"]
    found = [(lf._ITEM_UID_BASE + i, x) for i, x in enumerate(slots())
             if len(x) == 4 and x[0] == lf.CUSTOM_TYPE and x[1] == slot and x[2] not in hidden]
    return found[n]


def equip(uid, lo, slot=0xFF):
    return b"\x55\x00" + struct.pack("<QBBQ", uid, lo, slot, 0)


class Equip(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = lf.EQUIP_PATH
        lf.EQUIP_PATH = os.path.join(self.tmp.name, "equips.json")

    def tearDown(self):
        lf.EQUIP_PATH = self.saved
        self.tmp.cleanup()

    def test_defaults_without_equips(self):
        uids = lf.custom_equips(S.account_id)
        items = [lf._item_info(u)[2] for u in uids]
        self.assertEqual(items, list(lf.CUSTOM_DEFAULT_ITEMS))
        self.assertEqual([lf._item_info(u)[1] for u in uids], list(lf.CUSTOM_SLOTS))

    def own_all(self):
        """The player has earned every emblem, title and dog tag."""
        st = progress.new_state()
        st["challenges"]["done"] = sorted({c for cs in progress.data()["_custom_earn"].values() for c in cs})
        st["owned"] = sorted(set(st["owned"]) | {x[2] for x in slots() if len(x) == 4 and x[0] == lf.CUSTOM_TYPE})
        saved = lf.progress_state
        lf.progress_state = lambda aid, cached_only=False: st
        self.addCleanup(setattr, lf, "progress_state", saved)
        lf._OWNED_CACHE.clear()
        self.addCleanup(lf._OWNED_CACHE.clear)
        return st

    def test_equip_belongs_to_the_account(self):
        self.own_all()
        with open(lf.EQUIP_PATH, "w") as fh:
            json.dump({"_active": {str(S.account_id): 2}}, fh)
        before = 2
        uid, row = custom_uid(16, 5)
        reply = lf.equip_item(S(), equip(uid, 7, 0))
        self.assertTrue(reply and reply[0][:2] == b"\x55\x00")
        saved = json.load(open(lf.EQUIP_PATH))
        self.assertIn("cust:16", saved[str(S.account_id)])
        self.assertEqual(saved.get("_active", {}).get(str(S.account_id)), before)   # loadout unchanged
        self.assertEqual(lf.custom_equips(S.account_id)[1], uid)
        self.assertEqual(lf.custom_item_indexes(S.account_id)[1], row[2])

    def test_equip_with_any_loadout_byte(self):
        self.own_all()
        uid, _row = custom_uid(15, 3)
        reply = lf.equip_item(S(), equip(uid, 0xFF, 0))
        self.assertTrue(reply)
        self.assertEqual(lf.custom_equips(S.account_id)[0], uid)

    def test_free_customization_in_the_item_lists(self):
        self.assertFalse(lf.free_customization())     # Oct 27, the owner: all earned
        saved = lf.free_customization
        lf.free_customization = lambda: True
        self.addCleanup(setattr, lf, "free_customization", saved)
        lf._trim_cache.clear()
        self.addCleanup(lf._trim_cache.clear)
        n = len(json.load(open(lf.UNLOCK_GOODS_PATH))["goods"])
        skipped = lf._trimmed_unlocks(n)
        cust = {i for i, x in enumerate(slots()) if len(x) == 4 and x[0] == lf.CUSTOM_TYPE}
        self.assertFalse(cust & skipped)

    def test_only_earned_ones(self):
        """Oct 27, the owner's report"""
        st = progress.new_state()
        have = progress.owned_items(st)
        self.assertTrue({8501, 12001, 14001} <= have)          # the basic ones
        self.assertNotIn(12015, have)            # Tiger: [K2C Mastery III], in the game's starter list
        st["challenges"]["done"].extend(progress.data()["_custom_earn"][12015])
        self.assertIn(12015, progress.owned_items(st))
        self.assertNotIn(12224, have)            # Ultramarine Emblem: battle pass 4
        hidden = progress.data()["_custom_hidden"]
        self.assertTrue({14355, 14356} <= hidden)               # Partner, Moderator
        self.assertIn(14002, hidden)             # the old M4 ACC-M title: no icon, shown blank
        locked = lf.locked_uids()
        self.assertIn(lf._uid_of_item(14356), locked)
        self.assertNotIn(lf._uid_of_item(14001), locked)

    def test_one_put_on_while_free_falls_back_to_the_default(self):
        st = progress.new_state()
        saved = lf.progress_state
        lf.progress_state = lambda aid, cached_only=False: st
        self.addCleanup(setattr, lf, "progress_state", saved)
        tiger = lf._uid_of_item(12015)
        with open(lf.EQUIP_PATH, "w") as fh:
            json.dump({str(S.account_id): {"cust:15": (b"\x55\x00\x00\x00" + struct.pack("<Q", tiger)).hex()}}, fh)
        self.assertEqual(lf.custom_item_indexes(S.account_id)[0], 12001)
        st["challenges"]["done"].extend(progress.data()["_custom_earn"][12015])
        self.assertEqual(lf.custom_item_indexes(S.account_id)[0], 12015)

    def test_passes_1_to_3_have_their_emblem_and_title(self):
        d = progress.data()
        for op, (emblem, title) in {1: (12171, 14241), 2: (12183, 14249), 3: (12200, 14268)}.items():
            steps = progress.pass_steps(op)
            self.assertEqual(d["goods"][str(steps[33][1])]["item"], emblem)     # step 34, as pass 4
            self.assertEqual(d["goods"][str(steps[79][1])]["item"], title)      # step 80
            self.assertIn(str(emblem), d["positions"])
        st = progress.new_state()
        st["bp"] = {"ops": {"2": {"points": 120000, "got": list(range(1, 61))}}}
        due = progress.pass_cosmetics_due(st)
        self.assertEqual([e["goods"] for e in due], [121830001])               # step 34 only: 80 not reached
        self.assertEqual(progress.pass_cosmetics_due(st), [])                  # once


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class Card(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = lf.EQUIP_PATH, lf.REPLAY_PATH
        lf.EQUIP_PATH = os.path.join(self.tmp.name, "equips.json")
        lf.REPLAY_PATH = str(REPLAY)

    def tearDown(self):
        lf.EQUIP_PATH, lf.REPLAY_PATH = self.saved
        self.tmp.cleanup()

    def test_block_carries_the_profile_card(self):
        uid, row = custom_uid(15, 9)
        lf.equip_item(S(), equip(uid, 1, 0))
        d, _ = lf.parse_loadout_block(lf.loadout_block(S.account_id), 0)
        self.assertEqual(d["x2"][0], (row[3], None, uid))
        self.assertEqual([r[0] for r in d["x2"][1:]],
                         [lf._item_info(u)[3] for u in lf.custom_equips(S.account_id)[1:]])

    def test_add_player_level_and_stats(self):
        class P:
            account_id = S.account_id
            handle = "Tester"
            entity = 0x5000
            slot = 0
            team = 1
        saved = lf._level_of
        lf._level_of = lambda aid: 321
        try:
            af = lf.add_player_for(P())[0]
        finally:
            lf._level_of = saved
        block_at = lf._parse_add_player(af) + 4
        d, end = lf.parse_loadout_block(af, block_at)
        self.assertEqual(struct.unpack_from("<H", af, end)[0], 321)
        self.assertEqual(af[end + 2:end + 2 + lf.AF_STATS_SIZE], bytes(lf.AF_STATS_SIZE))
        self.assertEqual(d["x2"][2][0], lf._item_info(lf.custom_equips(S.account_id)[2])[3])

    def test_titles_drawn_with_their_own_playertag(self):
        # Oct 27, a player: Snowpiercer (Station V) showed as Supporters,
        # Running Jocky as Over the Top
        slots = lf._load_json_cached(lf.UNLOCK_SLOTS_PATH, {})["slots"]
        uid = {r[2]: lf._ITEM_UID_BASE + i for i, r in enumerate(slots) if len(r) == 4}
        self.assertEqual(lf._item_info(uid[14261])[3], 10262)
        self.assertEqual(lf._item_info(uid[14260])[3], 10261)
        self.assertEqual(lf._item_info(uid[12215])[3], 215)
        self.assertEqual(lf._item_info(uid[14259])[3], 10260)      # Supporters itself unchanged

    def test_add_player_names_the_clan(self):
        # Oct 27, a player: other players' clans didn't show over their heads
        class P:
            account_id = S.account_id
            handle = "Tester"
            entity = 0x5000
            slot = 0
            team = 1
            clan = "TestClanNames"
        af = lf.add_player_for(P())[0]
        name, o = clans.read_wstr8(af, 5)
        clan, o = clans.read_wstr8(af, o)
        self.assertEqual((name, clan), ("Tester", "TestClanNames"))
        self.assertEqual(lf._parse_add_player(af), o + 1)


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class LateJoinPositions(unittest.TestCase):
    """Oct 30 (a player): after joining a running match everyone glided
    from their spawn to where they were. The AddPlayer carries where they are."""
    setUp = Card.setUp
    tearDown = Card.tearDown
    class P:
        account_id = S.account_id
        handle = "Tester"
        entity = 0x5000
        slot = 0
        team = 1

    def pos_in(self, af):
        at = lf._parse_add_player(af) + 4
        _d, end = lf.parse_loadout_block(af, at)
        return struct.unpack_from("<3f", af, end - lf.bots.tail_len(af, end) + 8)

    def test_a_moving_player_is_announced_where_they_are(self):
        import time
        self.addCleanup(lf.bots._PLAYERS.pop, 0x5000, None)
        lf.bots._PLAYERS[0x5000] = {"pos": [1234.0, 56.0, -789.0], "t": time.monotonic(), "spawned_at": 0.0}
        self.assertEqual(self.pos_in(lf.add_player_for(self.P())[0]), (1234.0, 56.0, -789.0))
        lf.bots._PLAYERS[0x5000]["t"] = time.monotonic() - 10.0           # not heard from: the spawn
        self.assertNotEqual(self.pos_in(lf.add_player_for(self.P())[0]), (1234.0, 56.0, -789.0))

    def test_a_bot_is_announced_where_it_is_with_its_current_block(self):
        af = lf.add_player_for(self.P())[0]
        at = lf._parse_add_player(af)
        _d, end = lf.parse_loadout_block(af, at + 4)
        block = af[at + 4:end]
        bot = {"block": block, "pos": [300.0, -20.0, 4000.0]}
        now = lf.bots._af_now(af, at, bot)
        self.assertEqual(len(now), len(af))
        self.assertEqual(self.pos_in(now), (300.0, -20.0, 4000.0))
        self.assertEqual(now[end:], af[end:])                              # level, stats... kept

    def hp_in(self, af):
        at = lf._parse_add_player(af) + 4
        _d, end = lf.parse_loadout_block(af, at)
        return struct.unpack_from("<2f", af, end - lf.bots.tail_len(af, end))

    def test_dead_characters_are_announced_dead(self):
        # Nov 1, a player: joining S&D under way, players already dead
        # that round stood there with their markers. Official: hp 0 in the tail.
        self.addCleanup(lf.bots._PLAYERS.pop, 0x5000, None)
        lf.bots._PLAYERS[0x5000] = {"pos": [10.0, 20.0, 30.0], "t": 0.0, "dead": True, "hp": 0}
        af = lf.add_player_for(self.P())[0]
        self.assertEqual(self.hp_in(af), (0.0, 0.0))
        self.assertEqual(self.pos_in(af), (10.0, 20.0, 30.0))              # where they fell
        lf.bots._PLAYERS[0x5000] = {"dead": False, "hp": 100.0}
        alive = lf.add_player_for(self.P())[0]
        self.assertGreater(self.hp_in(alive)[0], 0)
        at = lf._parse_add_player(alive)
        _d, end = lf.parse_loadout_block(alive, at + 4)
        bot = {"block": alive[at + 4:end], "pos": [1.0, 2.0, 3.0], "hp": 0}
        self.assertEqual(self.hp_in(lf.bots._af_now(alive, at, bot)), (0.0, 0.0))
        bot["hp"] = 100.0
        self.assertEqual(self.hp_in(lf.bots._af_now(alive, at, bot)), self.hp_in(alive))
        # its health as it is: the Metal Reaper's 3,000 (Nov 15: its
        # bar came up nearly empty), a hurt bot's 37
        for hp in (3000.0, 37.0):
            bot["hp"] = hp
            self.assertEqual(self.hp_in(lf.bots._af_now(alive, at, bot))[0], hp)


class ViewInfo(unittest.TestCase):
    def test_reply_layout(self):
        msg = lf.view_info_msg(S.account_id, "Viewer")
        self.assertEqual(msg[:2], b"\x6c\x60")
        o = 2
        self.assertEqual(struct.unpack_from("<I", msg, o)[0], S.account_id); o += 4
        name, o = clans.read_wstr8(msg, o)
        self.assertEqual(name, "Viewer")
        level, exp = struct.unpack_from("<HI", msg, o); o += 6
        self.assertGreaterEqual(level, 1)
        _clan, o = clans.read_wstr8(msg, o)
        o += 4 * 7                              # kdr, kda, most kills, best kdr, play time, matches, win rate
        title, emblem, dogtag = struct.unpack_from("<HHH", msg, o); o += 6
        self.assertEqual((emblem, title, dogtag), tuple(lf.CUSTOM_DEFAULT_ITEMS))
        o += 12 + 4 + 2 + 4 + 1                 # private rank (3), clan mark, members, points, condition
        n = msg[o]; o += 1 + n
        o += 2                                  # emblem rank
        self.assertEqual(o, len(msg))

    def test_win_rate_is_a_fraction(self):
        """The card shows the f32 x 100 (0x1401fbe90): ours sent the
        percent and a player's card said 2000% (Nov 4)."""
        saved = lf.progress_state
        lf.progress_state = lambda aid, **kw: {"record": {"modes": {"1": {"matches": 10, "wins": 2}}}}
        try:
            msg = lf.view_info_msg(S.account_id, "Viewer")
        finally:
            lf.progress_state = saved
        o = 2 + 4
        _n, o = clans.read_wstr8(msg, o)
        o += 6
        _c, o = clans.read_wstr8(msg, o)
        matches, rate = struct.unpack_from("<If", msg, o + 4 * 5)
        self.assertEqual(matches, 10)
        self.assertAlmostEqual(rate, 0.2)

    def test_request_routes_to_view_info(self):
        req = b"\x6c\x60" + clans.wstr8("nobody-at-all")
        self.assertEqual(lf.view_info(S(), req), [])


if __name__ == "__main__":
    unittest.main()
