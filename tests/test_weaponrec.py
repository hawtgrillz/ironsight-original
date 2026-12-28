# SPDX-License-Identifier: AGPL-3.0-only
"""Weapon records (Records > Weapons, Oct 26, the owner)."""
import os
import struct
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sightline_dev.testpaths import REPLAY_17 as _REPLAY_17  # noqa: E402

from sightline_dev import progress as pg, weaponrec as wr, login_flow as lf  # noqa: E402

AK = 1                 # AK-12 (gun id = baseindex)
AID = 4242


def block_fields(b: bytes) -> dict:
    v = struct.unpack("<21I2fI", b)
    return {"hits": list(v[0:7]), "ads_hits": list(v[7:14]), "shots": v[14], "ads_shots": v[15],
            "kills": v[16], "deaths": v[17], "assists": v[18], "hip_dist": v[21], "seconds": v[23]}


class Match(unittest.TestCase):
    def setUp(self):
        wr.drop(AID)
        self.addCleanup(wr.drop, AID)

    def test_a_match_adds_up_per_gun(self):
        wr.hold(AID, AK, now=100.0)
        for i in range(10):                 # the game sends a hit before its shot
            if i == 0:
                wr.hit(AID, AK, 0, 1500.0)  # head
            if i == 5:
                wr.hit(AID, AK, 2, 2500.0)  # chest
            wr.shot(AID, AK)
        wr.kill(AID, AK, headshot=True)
        wr.assist(AID, AK)
        wr.death(AID, AK, now=130.0)
        out = wr.take(AID, now=200.0)
        row = out[str(AK)]
        self.assertEqual((row["shots"], row["kills"], row["deaths"], row["assists"], row["headshots"]),
                         (10, 1, 1, 1, 1))
        self.assertEqual(row["hits"], [1, 0, 1, 0, 0, 0, 0])
        self.assertEqual(row["seconds"], 30)          # held from 100 to the death at 130
        self.assertEqual(wr.take(AID), {})            # taken: cleared

    def test_hits_never_outnumber_shots(self):
        wr.shot(AID, AK)
        for _ in range(8):                  # a shotgun's pellets
            wr.hit(AID, AK, 2)
        self.assertEqual(sum(wr.take(AID)[str(AK)]["hits"]), 1)

    def test_pellets_do_not_fill_up_misses(self):
        """Dec 26, a tester's report. Ten shots with a shotgun, two of them hit."""
        for i in range(10):
            for _ in range(6 if i in (4, 9) else 0):
                wr.hit(AID, 190, 2)
            wr.shot(AID, 190)
        row = wr.take(AID)["190"]
        self.assertEqual((row["shots"], sum(row["hits"])), (10, 2))

    def test_the_first_shot_s_hit_counts(self):
        for _ in range(3):
            wr.hit(AID, 112, 0)
            wr.shot(AID, 112)
        row = wr.take(AID)["112"]
        self.assertEqual((row["shots"], row["hits"][0]), (3, 3))

    def test_the_last_hit_ends_the_match_before_its_shot(self):
        wr.hit(AID, 112, 0)
        row = wr.take(AID)["112"]
        self.assertEqual((row["shots"], row["hits"][0]), (1, 1))
        wr.hit(AID, 112, 0)                 # the next match starts clean
        self.assertEqual(wr.take(AID)["112"]["hits"][0], 1)

    def test_switching_guns_splits_the_time(self):
        wr.hold(AID, AK, now=0.0)
        wr.hold(AID, 5, now=20.0)
        out = wr.take(AID, now=50.0)
        self.assertEqual((out[str(AK)]["seconds"], out["5"]["seconds"]), (20, 30))

    def test_a_long_stretch_counts_at_most_the_cap(self):
        wr.hold(AID, AK, now=0.0)
        self.assertEqual(wr.take(AID, now=10_000.0)[str(AK)]["seconds"], int(wr.MAX_HOLD_SECONDS))


class Record(unittest.TestCase):
    def test_merge_and_block(self):
        st = {}
        m1 = {str(AK): {"hits": [2, 0, 3, 0, 0, 1, 0], "shots": 20, "kills": 2, "deaths": 1, "assists": 0,
                        "headshots": 1, "dist": 6000.0, "dist_n": 3, "seconds": 90}}
        self.assertEqual(wr.merge(st, m1), [AK])
        self.assertEqual(wr.merge(st, m1), [AK])
        b = wr.block(st["weapon_rec"][str(AK)])
        self.assertEqual(len(b), 96)
        f = block_fields(b)
        self.assertEqual(f["hits"], [4, 0, 6, 0, 0, 2, 0])
        self.assertEqual(f["ads_hits"], [0] * 7)
        self.assertEqual((f["shots"], f["ads_shots"], f["kills"], f["deaths"], f["assists"], f["seconds"]),
                         (40, 0, 4, 2, 0, 180))
        self.assertAlmostEqual(f["hip_dist"], 2000.0)

    def test_bad_rows_are_skipped(self):
        st = {}
        self.assertEqual(wr.merge(st, {"x": {}, "7": "no", "9": {"shots": -5, "kills": "a"}}), [9])
        self.assertEqual(st["weapon_rec"]["9"]["shots"], 0)
        self.assertEqual(wr.block(None), bytes(96))


class ApplyMatch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = pg.Store(os.path.join(self.tmp.name, "progress.json"))

    def test_the_award_keeps_the_record(self):
        st = self.store.get(7)
        stats = {str(AK): {"hits": [1, 0, 0, 0, 0, 0, 0], "shots": 4, "kills": 1, "deaths": 0, "assists": 0,
                           "headshots": 1, "dist": 0.0, "dist_n": 0, "seconds": 12}}
        out = pg.apply_match(st, {"mode": 1, "score": 100, "kills": 1, "weapon_stats": stats})
        self.assertEqual(out["weapon_rec_guns"], [AK])
        self.assertEqual(st["weapon_rec"][str(AK)]["shots"], 4)
        out = pg.apply_match(st, {"mode": 1, "score": 100})
        self.assertEqual(out["weapon_rec_guns"], [])


class Items(unittest.TestCase):
    def setUp(self):
        self.saved = lf.progress_state
        rec = {str(AK): {"hits": [3, 0, 0, 0, 0, 0, 0], "shots": 9, "kills": 3, "deaths": 1, "assists": 2,
                         "headshots": 3, "dist": 0.0, "dist_n": 0, "seconds": 60}}
        lf.progress_state = lambda aid, cached_only=False: {"weapon_rec": rec}

    def tearDown(self):
        lf.progress_state = self.saved

    def test_the_gun_s_own_item_carries_the_record(self):
        base = pg.data()["weapons"][str(AK)]["base"]
        own = lf._uid_of_item(base)
        skins = [lf._ITEM_UID_BASE + i for i, s in enumerate(lf._load_json_cached(lf.UNLOCK_SLOTS_PATH, {})["slots"])
                 if len(s) == 4 and s[0] == lf.WEAPON_TYPE and s[3] == AK and s[2] != base][:3]
        blocks = lf._record_blocks(AID, skins + [own])
        self.assertEqual(list(blocks), [own])
        self.assertEqual(block_fields(blocks[own])["kills"], 3)
        only_skins = lf._record_blocks(AID, skins)
        self.assertEqual(list(only_skins), [min(skins)])

    def test_item_record_layout(self):
        stats = wr.block({"shots": 9, "kills": 3})
        rec = lf._item_record(lf._ITEM_UID_BASE + 1, 5, stats)
        self.assertEqual(len(rec), 126)
        self.assertEqual(rec[16:112], stats)
        self.assertEqual(lf._item_record(lf._ITEM_UID_BASE + 1, 5)[16:112], bytes(96))


REPLAY = Path(_REPLAY_17)
HEAD = next(k for k, v in lf.bots.HITBOX_PARTS.items() if v == 0)


class Sess:
    account_id = 9393
    launch_id = b"w" * 8


def fire(entity, slot):
    return b"\xf1" + struct.pack("<I3h3hIHI", entity, 0, 0, 0, 100, 0, 100, 0, 0, slot)


def hitinfo(target, attacker, gun, part_bytes=HEAD, dist=1234.0):
    b = bytearray(62)
    b[0] = 0x90
    struct.pack_into("<IIH", b, 1, target, attacker, gun)
    struct.pack_into("<f", b, 49, dist)
    b[54:61] = part_bytes
    return bytes(b)


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class Wiring(unittest.TestCase):
    """The game's own messages reach the record."""
    BOT = 0x7F001

    def setUp(self):
        from sightline_dev import matchstate
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = lf.EQUIP_PATH, lf.REPLAY_PATH, lf.match_settings
        lf.EQUIP_PATH = os.path.join(self.tmp.name, "equips.json")
        lf.REPLAY_PATH = str(REPLAY)
        lf.match_settings = lambda: {}
        matchstate.MATCH.players.clear()
        lf.bots._PLAYERS.clear()
        self.player, _ = matchstate.MATCH.join(Sess.launch_id, Sess.account_id, "w", None)
        self.ent = self.player.entity
        self.addCleanup(matchstate.MATCH.players.clear)
        self.addCleanup(lf.bots._PLAYERS.clear)
        lf.bots.reset_player(self.ent)
        lf.bots._PLAYERS[self.ent].update(pos=[0.0, 0.0, 0.0], team=1)
        lf.bots._STATE["bots"][self.BOT] = {"hp": 100.0, "team": 2}
        self.addCleanup(lf.bots._STATE["bots"].pop, self.BOT, None)
        wr.drop(Sess.account_id)
        self.addCleanup(wr.drop, Sess.account_id)
        lf.ammo_weapon_change(self.ent, 0)
        self.gun = lf._ammo_state(self.ent)[0][0]

    def tearDown(self):
        lf.EQUIP_PATH, lf.REPLAY_PATH, lf.match_settings = self.saved
        self.tmp.cleanup()

    def test_shots_hits_and_kills(self):
        for _ in range(5):
            lf.ammo_fired(self.ent, fire(self.ent, 0))
        lf.ammo_fired(self.ent, fire(self.ent, 1))            # not the gun in hand
        lf._record_hit(self.player, hitinfo(self.BOT, self.ent, self.gun))
        lf._record_hit(self.player, hitinfo(self.BOT, self.ent + 5, self.gun))   # someone else's
        self.assertIs(lf.bots._STATE["record_hook"], lf._record_kill)
        lf._record_kill(self.BOT, self.ent, self.gun, True, [])
        lf._record_kill(self.ent, self.BOT, 999, False, [])         # killed by the bot
        row = wr.take(Sess.account_id)[str(self.gun)]
        self.assertEqual((row["shots"], row["hits"][0], row["kills"], row["headshots"], row["deaths"]),
                         (5, 1, 1, 1, 1))

    def test_a_hit_on_a_dead_bot_or_a_teammate_is_not_counted(self):
        lf.ammo_fired(self.ent, fire(self.ent, 0))
        lf.bots._STATE["bots"][self.BOT]["hp"] = 0
        lf._record_hit(self.player, hitinfo(self.BOT, self.ent, self.gun))
        self.assertEqual(sum(wr.take(Sess.account_id)[str(self.gun)]["hits"]), 0)


    def test_the_shield_s_handgun_counts_for_the_shield(self):
        """Nov 4, a player: the Ballistic Shield's deaths, time and
        accuracy stayed at 0. Its shots, hits and the gun in hand name its
        handgun (210, slot 12); Records > Weapons lists the shield (209)."""
        with lf.bots._STATE["lock"]:
            st = lf._ammo_state(self.ent)
            st[0] = [lf.SHIELD_GUN, 0, 0, 0, 0, 0]
            lf._shield_pistol_ammo(st)
        lf.ammo_weapon_change(self.ent, 0)
        lf.ammo_fired(self.ent, fire(self.ent, lf.SHIELD_PISTOL_SLOT))
        lf._record_hit(self.player, hitinfo(self.BOT, self.ent, lf.SHIELD_PISTOL))
        lf._record_kill(self.ent, self.BOT, 999, False, [])         # killed with the shield up
        rows = wr.take(Sess.account_id)
        self.assertNotIn(str(lf.SHIELD_PISTOL), rows)
        row = rows[str(lf.SHIELD_GUN)]
        self.assertEqual((row["shots"], row["hits"][0], row["deaths"]), (1, 1, 1))

    def test_unlimited_ammo_still_counts_shots_and_hits(self):
        """Nov 9, a player (Gun Game results: 0% and no body part): with no
        magazines kept no shot counted, so every hit was dropped."""
        lf.bots._STATE["unlimited_ammo"] = True
        self.addCleanup(lf.bots._STATE.pop, "unlimited_ammo", None)
        lf.bots.reset_ammo(self.ent)
        for _ in range(3):
            lf.ammo_fired(self.ent, fire(self.ent, 0))
        lf._record_hit(self.player, hitinfo(self.BOT, self.ent, self.gun))
        row = wr.take(Sess.account_id)[str(self.gun)]
        self.assertEqual((row["shots"], row["hits"][0]), (3, 1))

    def test_gun_game_counts_the_level_gun(self):
        from sightline_dev import gungame
        gungame.start(0, rng=__import__("random").Random(1))
        self.addCleanup(gungame.reset)
        gun = int(gungame.weapon(lf.bots._stat_key(self.ent))["base"])
        lf.ammo_fired(self.ent, fire(self.ent, 0))
        lf.ammo_fired(self.ent, fire(self.ent, 0))
        lf._record_hit(self.player, hitinfo(self.BOT, self.ent, gun, dist=500.0))
        row = wr.take(Sess.account_id)[str(gun)]
        self.assertEqual((row["shots"], sum(row["hits"])), (2, 1))

    def test_the_favourite_gun_breaks_ties_by_kills(self):
        lf._LAST_WEAPON_STATS[Sess.account_id] = {
            "9": {"kills": 3, "hits": [1, 2, 0, 0, 0, 0, 0], "shots": 9},
            "29": {"kills": 1, "hits": [0, 1, 0, 0, 0, 0, 0], "shots": 4}}
        self.addCleanup(lf._LAST_WEAPON_STATS.pop, Sess.account_id, None)
        self.addCleanup(setattr, lf, "_panel_guns", lf._panel_guns)
        lf._panel_guns = lambda aid: {g: lf.progress.data()["weapons"][str(g)]["base"] for g in (9, 29)}
        saved = lf.match_result_for
        lf.match_result_for = lambda aid, wait=0: {"weapons": {9: {"gain": 60}, 29: {"gain": 60}}}
        self.addCleanup(setattr, lf, "match_result_for", saved)
        out = lf.view_stats(Sess.account_id, b"rec")
        self.assertNotEqual(out, b"rec")
        self.assertEqual(struct.unpack_from("<HH", out, 3), (9, 3))      # gun 9's shots and hits

    def test_never_the_recorded_dsr1(self):
        """Nov 10, a player: the first match of the day earned no weapon exp, and
        the results showed the lobby's d9 - the replay's DSR-1 with a camo,
        0% - which the lobby sent because they had no match yet. With no gun
        used, the panel names the loadout's primary with nothing earned; a gun
        fired without a kill counts as used."""
        saved = lf.match_result_for
        self.addCleanup(setattr, lf, "match_result_for", saved)
        lf.match_result_for = lambda aid, wait=0: {}
        lf._LAST_WEAPON_STATS.pop(Sess.account_id, None)
        out = lf.view_stats(Sess.account_id, b"\xd9recorded")
        self.assertNotEqual(out, b"\xd9recorded")
        d, _e = lf.parse_loadout_block(lf.loadout_block(Sess.account_id), 0)
        self.assertEqual(struct.unpack_from("<H", out, 1)[0], d["weapons"][0][0][1])
        self.assertEqual(struct.unpack_from("<5HI", out, 3), (0, 0, 0, 0, 0, 0))
        lf._LAST_WEAPON_STATS[Sess.account_id] = {"20": {"kills": 0, "hits": [0, 2, 1, 0, 0, 0, 0], "shots": 30}}
        self.addCleanup(lf._LAST_WEAPON_STATS.pop, Sess.account_id, None)
        lf.match_result_for = lambda aid, wait=0: {"weapons": {}}
        self.addCleanup(setattr, lf, "_panel_guns", lf._panel_guns)
        lf._panel_guns = lambda aid: {20: lf.progress.data()["weapons"]["20"]["base"]}        # in one of the loadouts
        out = lf.view_stats(Sess.account_id, b"rec")
        base = lf.progress.data()["weapons"]["20"]["base"]
        self.assertEqual(struct.unpack_from("<HHH", out, 1), (base, 30, 3))      # the SA58 OSW, 3 / 30

    def test_the_panel_of_a_match_played_in_a_worker(self):
        """The worker knows the guns, the main process is asked: it sends what the worker made (Dec 23: 0 kills, 0 % before)."""
        from sightline_dev import workers
        aid = Sess.account_id
        d9 = b"\xd9" + struct.pack("<HHHHHHI", 102, 30, 12, 3, 1, 0, 90) + bytes(14) + b"\x01" + struct.pack("<H", 102)
        self.addCleanup(lf._WORKER_E1.pop, aid, None)
        self.addCleanup(lf._finished.discard, bytes(16))
        lf.worker_router_message(1, workers.K_E1, {"a": aid, "l": "00" * 16, "d9": d9.hex()}, b"\xe1rest")
        self.assertEqual(lf.view_stats(aid, b"rec"), d9)
        with unittest.mock.patch.object(lf.progress, "enabled", return_value=True):
            self.assertEqual(lf._with_weapon_panel(aid, b"\xe1rest"), [d9, b"\xe1rest"])
        lf.worker_router_message(1, workers.K_E1, {"a": aid, "l": "00" * 16}, b"\xe1rest")          # an older worker: as before
        self.assertNotEqual(lf.view_stats(aid, b"rec"), d9)

    def test_the_results_weapon_panel_comes_before_the_results(self):
        """Nov 9, a player: the results' Weapon EXP panel showed the gun of the
        match before; the panel reads the last d9, which only went out with
        the lobby, after the results."""
        saved = (lf.match_result_for, lf.progress_state, lf.match_settings)
        self.addCleanup(lambda: (setattr(lf, "match_result_for", saved[0]),
                                 setattr(lf, "progress_state", saved[1]), setattr(lf, "match_settings", saved[2])))
        lf.match_result_for = lambda aid, wait=0: {"weapons": {29: {"gain": 90}}}
        lf.progress_state = lambda aid, cached_only=False, fresh=False: {}
        lf.match_settings = lambda: {}
        saved_en = lf.progress.enabled
        self.addCleanup(setattr, lf.progress, "enabled", saved_en)
        lf.progress.enabled = lambda aid, settings=None: True
        out = lf._with_weapon_panel(Sess.account_id, b"\xe1rest")
        self.assertEqual(len(out), 2)
        self.assertEqual(out[0][:1], b"\xd9")
        self.assertEqual(out[1], b"\xe1rest")
        lf.match_result_for = lambda aid, wait=0: {}                     # no gun used: a plain panel
        out = lf._with_weapon_panel(Sess.account_id, b"\xe1")
        self.assertEqual((len(out), out[0][:1], out[1]), (2, b"\xd9", b"\xe1"))
        lf.match_result_for = lambda aid, wait=0: {"weapons": {29: {"gain": 90}}}
        lf.match_settings = lambda: {"results_weapon_panel": False}
        self.assertEqual(lf._with_weapon_panel(Sess.account_id, b"\xe1"), [b"\xe1"])
        lf.match_settings = lambda: {}
        # Nov 24: no progress copy on this (regional) server at the match's end: the panel still goes out
        lf.progress_state = lambda aid, cached_only=False, fresh=False: None
        out = lf._with_weapon_panel(Sess.account_id, b"\xe1")
        self.assertEqual((len(out), out[0][:1]), (2, b"\xd9"))
        lf.progress.enabled = lambda aid, settings=None: False                 # no progression
        self.assertEqual(lf._with_weapon_panel(Sess.account_id, b"\xe1"), [b"\xe1"])


if __name__ == "__main__":
    unittest.main()
