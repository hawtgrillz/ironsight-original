# SPDX-License-Identifier: AGPL-3.0-only
"""Bots carry the classes official players carried (Oct 25, the owner; a player), and fight with that gun."""
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402
from sightline_dev.testpaths import REPLAY_17 as _REPLAY_17  # noqa: E402

bots = lf.bots


class Kinds(unittest.TestCase):
    def test_kinds_come_from_gun_info(self):
        self.assertEqual(bots.gun_kind(1), "rifle")        # AK12
        self.assertEqual(bots.gun_kind(61), "rifle")       # MP7A1
        self.assertEqual(bots.gun_kind(124), "sniper")     # CheyTac
        self.assertEqual(bots.gun_kind(23), "dmr")         # M39 EMR
        self.assertEqual(bots.gun_kind(191), "shotgun")    # SPAS12
        self.assertEqual(bots.gun_kind(180), "pistol")     # M1911

    def test_a_bot_fights_with_its_own_gun(self):
        saved = bots._STATE.get("weapon_profile")
        self.addCleanup(bots._STATE.__setitem__, "weapon_profile", saved)
        bots.set_weapon_profile(None)
        wp = bots.bot_profile({"gun": 62})                 # P90
        self.assertEqual(wp["weapon"], 62)
        self.assertAlmostEqual(wp["interval"], 0.067, places=3)
        sn = bots.bot_profile({"gun": 112})                # DSR-1
        self.assertEqual((sn["weapon"], sn["burst"]), (112, (1, 1)))
        self.assertNotIn("damage_set", sn)                 # the gun's own damage
        self.assertIs(bots.bot_profile({}), bots._profile())

    def test_a_forced_mode_keeps_its_kind(self):
        saved = bots._STATE.get("weapon_profile")
        self.addCleanup(bots._STATE.__setitem__, "weapon_profile", saved)
        bots.set_weapon_profile("sniper")
        self.assertEqual(bots.bot_profile({"gun": 112})["weapon"], 112)       # a sniper of its own
        self.assertIs(bots.bot_profile({"gun": 5}), bots._profile())          # a rifle: the mode's


class Pool(unittest.TestCase):
    def test_the_pool_has_many_guns(self):
        pool = lf._class_pool(None)
        self.assertGreater(len({r["gun"] for r in pool}), 30)
        self.assertTrue(all(r["item"] != 0xFFFF for r in pool))

    def test_sniper_modes_pick_snipers_only(self):
        pool = lf._class_pool("sniper")
        self.assertTrue(pool)
        self.assertTrue(all(bots.gun_kind(r["gun"]) == "sniper" for r in pool))
        # only the bolt-action rifles a player can take in (Nov 4):
        # no CF-X50 (110), PSG1 (114) or SVD (116)
        self.assertTrue({r["gun"] for r in pool} <= lf.SNIPER_BOLT_GUNS)
        self.assertGreater(len({r["gun"] for r in pool}), 3)

    def test_pistol_mode_has_no_classes(self):
        self.assertEqual(lf._class_pool("pistol"), [])

    def test_picks_vary(self):
        pool = lf._class_pool(None)
        rng = random.Random(7)
        guns = {lf._pick_class(pool, rng)["gun"] for _ in range(60)}
        self.assertGreater(len(guns), 10)

    @unittest.skipUnless(os.path.exists(_REPLAY_17), "needs the recorded replay")
    def test_the_block_carries_the_class(self):
        saved = lf.REPLAY_PATH
        self.addCleanup(setattr, lf, "REPLAY_PATH", saved)
        lf.REPLAY_PATH = _REPLAY_17
        d = lf._recorded_block()
        import copy
        d = copy.deepcopy(d)
        cls = {"gun": 62, "item": 1234, "parts": [[11, 3005], None, [102, 3100], None, None]}
        d = lf._class_block(d, cls)
        b = lf.build_loadout_block(d)
        back, _end = lf.parse_loadout_block(b, 0)
        self.assertEqual(back["weapons"][0][0], (62, 1234, 0))
        self.assertEqual(back["weapons"][0][2][0], (11, 3005, 0))
        self.assertIsNone(back["weapons"][0][2][1])

    @unittest.skipUnless(os.path.exists(_REPLAY_17), "needs the recorded replay")
    def test_the_vz61_goes_without_its_backwards_sight(self):
        # Nov 20, a player: the Fire Monkey Clear Sight sat backwards on a bot's Vz61 (BOT_PART_SKIP)
        saved = lf.REPLAY_PATH
        self.addCleanup(setattr, lf, "REPLAY_PATH", saved)
        lf.REPLAY_PATH = _REPLAY_17
        import copy
        cls = {"gun": 67, "item": 30601, "parts": [[11, 30033], [31, 3025], [103, 3103], None, [120, 31261]]}
        back, _end = lf.parse_loadout_block(lf.build_loadout_block(lf._class_block(copy.deepcopy(lf._recorded_block()),
                                                                                     cls)), 0)
        self.assertEqual(back["weapons"][0][0], (67, 30601, 0))
        self.assertIsNone(back["weapons"][0][2][0])                 # the sight left off
        self.assertEqual(back["weapons"][0][2][1], (31, 3025, 0))   # the rest kept
        # the same sight on another gun stays
        back, _end = lf.parse_loadout_block(lf.build_loadout_block(lf._class_block(copy.deepcopy(lf._recorded_block()),
                                                                                     dict(cls, gun=62))), 0)
        self.assertEqual(back["weapons"][0][2][0], (11, 30033, 0))


if __name__ == "__main__":
    unittest.main()


REPLAY = _REPLAY_17


@unittest.skipUnless(os.path.exists(REPLAY), "needs the recorded replay")
class InAMatch(unittest.TestCase):
    def setUp(self):
        from unittest import mock
        from ironsight_retail.protocol import Frame  # noqa: F401
        from sightline_dev import matchstate
        self.ms = matchstate
        # a match another test left "started" (test_room's, mode 5) made join() keep it instead of opening this one
        saved_info = dict(lf._MATCH_INFO)
        self.addCleanup(lambda: (lf._MATCH_INFO.clear(), lf._MATCH_INFO.update(saved_info)))
        lf._MATCH_INFO.clear()
        self.saved_replay = lf.REPLAY_PATH
        lf.REPLAY_PATH = REPLAY
        matchstate.MATCH.players.clear()
        bots._PLAYERS.clear()
        bots._STATE["bots"] = {}
        bots._STATE["finished"] = False
        bots._STATE["score"] = {0: 0, 1: 0}
        self.settings = dict(lf.match_settings(), bots_per_team=4)
        self.patches = [mock.patch.object(lf, "match_settings", lambda: self.settings),
                        mock.patch.object(bots, "BOTS_ENABLED", True)]
        for p in self.patches:
            p.start()
        self.handler = lf.make_login_handler(None)

    def tearDown(self):
        for p in self.patches:
            p.stop()
        lf.REPLAY_PATH = self.saved_replay
        bots.set_weapon_profile(None)
        self.ms.MATCH.players.clear()
        bots._STATE["bots"] = {}

    def join(self, mode, lid=b"K" * 16):
        from ironsight_retail.protocol import Frame

        class Sess:
            def __init__(self):
                self.launch_id, self.account_id, self.pushed = lid, 7, []
                self.push = self.pushed.append
        s = Sess()
        lf._match_mode[s.launch_id] = mode
        return list(self.handler(s, Frame(0, bytes.fromhex("770000000000000000010000000000"))))

    def primaries(self):
        out = {}
        for ent, b in bots._STATE["bots"].items():
            d, _end = lf.parse_loadout_block(b["block"], 0)
            af_d, _e = lf.parse_loadout_block(b["af"], b["ent_at"] + 4)
            self.assertEqual(d["weapons"][0][0][0], af_d["weapons"][0][0][0])   # AddPlayer and respawns agree
            out[ent] = d["weapons"][0][0][0]
        return out

    def test_bots_carry_their_class_and_fight_with_it(self):
        self.join(1)
        guns = self.primaries()
        self.assertGreaterEqual(len(guns), 4)
        for ent, gun in guns.items():
            self.assertEqual(bots._STATE["bots"][ent]["gun"], gun)
            self.assertEqual(bots.bot_weapon(ent), gun)

    def test_classes_vary_across_matches(self):
        seen = set()
        for i in range(4):
            self.ms.MATCH.players.clear()
            bots._STATE["bots"] = {}
            self.join(1, bytes([65 + i]) * 16)
            seen |= set(self.primaries().values())
        self.assertGreater(len(seen), 5)

    def test_bots_set_up_again_get_a_class_too(self):
        """Oct 30 (a player): bots killing with stock AK-12s.
        Bots set up again (a new match on the same server, or a second
        player joining before the round is live) keep their entity ids, and
        only the bots whose ids were new got a class: the others kept the
        recording's loadout and fought as AK-12s."""
        self.join(1, b"A" * 16)
        self.ms.MATCH.players.clear()             # that match is over; the bots stay
        self.join(1, b"B" * 16)                   # the next match on this server
        guns = self.primaries()
        self.assertGreaterEqual(len(guns), 4)
        for ent, gun in guns.items():
            self.assertTrue(bots._STATE["bots"][ent].get("gun"), ent)
            self.assertEqual(bots._STATE["bots"][ent]["gun"], gun)
            self.assertEqual(bots.bot_weapon(ent), gun)

    def test_team_sniper_bots_carry_snipers(self):
        self.join(61)
        for gun in self.primaries().values():
            self.assertEqual(bots.gun_kind(gun), "sniper")

    def test_switched_off(self):
        self.settings["bot_classes"] = False
        self.join(1)
        self.assertFalse(any(b.get("gun") for b in bots._STATE["bots"].values()))


class Looks(InAMatch):
    """Nov 6, a player: bots wear the game's characters, as
    official players did ("bot_looks")."""

    def looks(self):
        out = {}
        for ent, b in bots._STATE["bots"].items():
            d, _end = lf.parse_loadout_block(b["block"], 0)
            af_d, _e = lf.parse_loadout_block(b["af"], b["ent_at"] + 4)
            self.assertEqual((d["char"], d["gear"]), (af_d["char"], af_d["gear"]))   # AddPlayer and respawns agree
            out[ent] = (d["char"][:2], tuple(g[:2] if g else None for g in d["gear"]))
        return out

    def test_the_table(self):
        rows = lf._load_json_cached(lf.BOT_LOOKS_PATH, {}).get("looks", [])
        self.assertGreater(len(rows), 1000)
        chars = {tuple(r[0]) for r in rows}
        self.assertIn((1001, 6500), chars)          # the customizable male
        self.assertGreater(len(chars), 15)

    def test_bots_wear_official_looks(self):
        self.settings["bot_looks"] = True
        self.join(1)
        looks = self.looks()
        self.assertGreaterEqual(len(looks), 4)
        table = {}
        for r in lf._load_json_cached(lf.BOT_LOOKS_PATH, {}).get("looks", []):
            table.setdefault(tuple(r[0]), []).append([tuple(g) if g else None for g in r[1]])
        defaults = lf._load_json_cached(lf.CUSTOM_GEAR_PATH, {}).get("defaults", {})
        for ent, (char, gear) in looks.items():
            self.assertIn(char, table, ent)
            filled = {int(s) for s in defaults.get(str(char[0]), {})}
            # an official look, but for the basic parts filled into slots it left empty
            self.assertTrue(any(all(g == w or (w is None and s in filled) for s, (g, w) in enumerate(zip(gear, row)))
                                for row in table[char]), (ent, char, gear))
        # a bot's respawn block keeps its look (a class switch changes the gun only)
        ent, b = next(iter(bots._STATE["bots"].items()))
        lf._bot_class_life(ent, b["block"])
        d, _end = lf.parse_loadout_block(bots._STATE["bots"][ent]["block"], 0)
        self.assertEqual(d["char"][:2], looks[ent][0])

    def test_a_bot_dressed_as_a_woman_has_a_womans_name(self):
        """Nov 20, a player ("weird bot"): "[BOT] Owen" on a woman. A bot whose look is a woman's
        character takes a woman's name (bot_name_fits_look), in its AddPlayer too; the others keep theirs."""
        self.settings["bot_looks"] = True
        pool = lf._look_pool()
        women = [r for r in pool if r[0][0] in lf.FEMALE_CHARACTERS] if pool and isinstance(pool[0], (list, tuple)) else None
        orig_pick = lf._pick_look
        flip = {"n": 0}

        def pick(looks):
            # every other bot a woman's look, the rest as drawn
            flip["n"] += 1
            if women and flip["n"] % 2:
                return women[flip["n"] % len(women)]
            return orig_pick(looks)
        from unittest import mock
        with mock.patch.object(lf, "_pick_look", pick):
            self.join(1)
        n_women = 0
        for ent, b in bots._STATE["bots"].items():
            d, _end = lf.parse_loadout_block(b["block"], 0)
            af_d, _e = lf.parse_loadout_block(b["af"], b["ent_at"] + 4)
            self.assertEqual(d["char"], af_d["char"])
            name = b["name"]
            self.assertIn(("[BOT] " + name).encode("utf-16-le"), b["af"])
            if d["char"][0] in lf.FEMALE_CHARACTERS:
                n_women += 1
                self.assertIn(name, lf.BOT_FEMALE_NAMES, ent)
            else:
                self.assertNotIn(name, lf.BOT_FEMALE_NAMES, ent)
        names = [b["name"] for b in bots._STATE["bots"].values()]
        self.assertEqual(len(names), len(set(names)))           # no two bots of the match share a name (room lists)
        if women:
            self.assertGreater(n_women, 0)

    def test_parts_carry_their_item_uid(self):
        """Nov 8, a player's report. Every part went out with uid 0; official players' parts
        never did, and the game left some off (no shirt, arms or face). A
        bot's parts carry their items' uids, as a player's own do."""
        self.settings["bot_looks"] = True
        self.join(1)
        pos = lf.progress.data()["positions"]
        n = 0
        for b in bots._STATE["bots"].values():
            d, _end = lf.parse_loadout_block(b["block"], 0)
            for g in d["gear"]:
                if g:
                    self.assertEqual(g[2], lf._ITEM_UID_BASE + pos[str(g[1])], g)
                    n += 1
            self.assertEqual(d["char"][2], lf._ITEM_UID_BASE + pos[str(d["char"][1])])
        self.assertGreater(n, 0)

    def test_custom_characters_keep_their_basic_parts(self):
        """A customizable character's look is fitted like a player's: the
        slots it never left empty (face, top, gloves, legs...) are filled."""
        self.settings["bot_looks"] = True
        bare = [[1001, 6500], [None] * 10, 116]
        d = lf._look_block({"char": None, "gear": [None] * 10}, bare)
        defaults = lf._load_json_cached(lf.CUSTOM_GEAR_PATH, {})["defaults"]["1001"]
        for slot, item in defaults.items():
            self.assertEqual(d["gear"][int(slot)][1], item, slot)
            self.assertNotEqual(d["gear"][int(slot)][2], 0)

    def test_fixed_characters_as_often_as_officially_played(self):
        """The 23 fixed characters were 23% of official players but 2.6% of
        bots: each look was weighed alone, and the customizable characters
        have thousands. The character is picked first, by players."""
        import random
        self.settings["bot_looks"] = True
        pool = lf._look_pool()
        rng = random.Random(3)
        custom = (6500, 6501, 6531)
        picks = [lf._pick_look(pool, rng) for _ in range(4000)]
        fixed = sum(1 for r in picks if r[0][1] not in custom) / len(picks)
        robot = sum(1 for r in picks if r[0][1] == 6531) / len(picks)
        self.assertGreater(fixed, 0.17)
        self.assertLess(fixed, 0.30)
        self.assertGreater(robot, 0.03)
        # outfits stay varied: the male basic set isn't most of the males
        male = [r for r in picks if r[0][1] == 6500]
        basic = sum(1 for r in male if r[2] == max(x[2] for x in pool if x[0][1] == 6500))
        self.assertLess(basic / len(male), 0.1)

    def test_misread_looks_left_out(self):
        self.settings["bot_looks"] = True
        pos = lf.progress.data()["positions"]
        for r in lf._look_pool():
            self.assertIn(str(r[0][1]), pos)
            for g in r[1]:
                if g:
                    self.assertIn(str(g[1]), pos)

    def test_no_hidden_characters_or_gear(self):
        """Nov 14, a player: a bot on Specter (6517) had no body."""
        self.settings["bot_looks"] = True
        for r in lf._look_pool():
            self.assertNotIn(int(r[0][1]), lf.LOCKED_ITEMS)
            self.assertFalse([g for g in r[1] if g and int(g[1]) in lf.LOCKED_ITEMS])
        self.assertNotIn(6517, {int(r[0][1]) for r in lf._look_pool()})

    def test_varied(self):
        self.settings["bot_looks"] = True
        seen = set()
        for i in range(4):
            self.ms.MATCH.players.clear()
            bots._STATE["bots"] = {}
            self.join(1, bytes([75 + i]) * 16)
            seen |= {v[0] for v in self.looks().values()}
        self.assertGreater(len(seen), 1)

    def test_off_by_default(self):
        self.settings.pop("bot_looks", None)
        self.join(1)
        recorded = {v[0] for v in self.looks().values()}
        self.assertEqual(recorded, {(1001, 6500)} | (recorded - {(1001, 6500)}))   # whatever the recording had
        self.assertFalse(lf._look_pool())
