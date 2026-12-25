# SPDX-License-Identifier: AGPL-3.0-only
"""GunGame (mode 55, gungame.py): points, levels, the next gun, the opening."""

from pathlib import Path
import random
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sightline_dev.testpaths import REPLAY_17 as _REPLAY_17  # noqa: E402

from ironsight_retail.protocol import Frame  # noqa: E402
from sightline_dev import gungame as gg  # noqa: E402
from sightline_dev import login_flow, matchstate  # noqa: E402

REPLAY = Path(_REPLAY_17)
K, V, X = ("pid", 1), ("pid", 2), ("pid", 3)


class Rules(unittest.TestCase):
    def setUp(self):
        gg.start(1)
        self.addCleanup(gg.reset)

    def test_two_points_a_gun(self):
        self.assertEqual(gg.weapon(K)["name"], "AUGA3")              # set 1, level 1
        self.assertEqual(gg.on_kill(K, V, 3), (1, 0, False))
        self.assertEqual(gg.on_kill(K, V, 3), (2, 0, True))
        self.assertEqual(gg.weapon(K)["name"], "G36C")

    def test_every_kill_is_one_without_the_leader_s_bonus(self):
        for _ in range(3):
            gg.on_kill(V, "x", 5)
        self.addCleanup(gg.S.pop, "leader_bonus", None)
        gg.S["leader_bonus"] = False
        self.assertEqual(gg.on_kill(K, V, 5), (1, 3, False))
        gg.S["leader_bonus"] = True
        self.assertEqual(gg.on_kill("y", V, 5), (2, 3, True))

    def test_with_real_lead_a_first_kill_is_one_and_a_tie_has_no_leader(self):
        self.addCleanup(gg.S.pop, "leader_bonus", None)
        for rule, first, tied in ((True, 2, 5), (gg.REAL_LEAD, 1, 4)):
            gg.S["leader_bonus"] = rule
            gg.S["points"].clear()
            self.assertEqual(gg.on_kill(K, V, 3)[0], 1)                  # the match's first kill: one with either
            gg.S["points"].update({V: 6, K: 0, X: 1})
            self.assertEqual(gg.on_kill(K, V, 3)[0], first)              # K's first kill, on the leader
            gg.S["points"].update({V: 6, K: 3, X: 6})
            gg.S["deaths"][X] = 9
            self.assertEqual(gg.on_kill(K, V, 3)[0], tied)               # V and X level at the top
            gg.S["points"].update({V: 6, K: 3, X: 5})
            self.assertEqual(gg.on_kill(K, V, 3)[0], 5)                  # V alone in front: two

    def test_the_setting_reaches_the_rules(self):
        self.addCleanup(gg.S.pop, "leader_bonus", None)
        with mock.patch.object(login_flow, "_rewrite_bot_blocks", lambda fn: None), mock.patch.dict(login_flow.bots._STATE):
            for value, want in (({}, True), ({"gungame_leader_bonus": False}, False), ({"gungame_leader_bonus": "real_lead"}, "real_lead")):
                with mock.patch.object(login_flow, "match_settings", lambda v=value: dict(v, gungame=True)):
                    login_flow._gungame_setup(55, False)
                self.assertEqual(gg.S["leader_bonus"], want)

    def test_killing_the_leader_from_below_is_worth_a_level(self):
        gg.S["points"].update({V: 6, K: 2, X: 1})
        self.assertEqual(gg.on_kill(K, V, 3)[0], 4)                  # +2: V leads, higher level
        gg.S["points"].update({V: 6, K: 6})
        self.assertEqual(gg.on_kill(K, V, 3)[0], 7)                  # same level: +1
        gg.S["points"].update({V: 3, K: 1, X: 5})
        self.assertEqual(gg.on_kill(K, V, 3)[0], 2)                  # V doesn't lead: +1

    def test_a_knife_takes_a_level_off(self):
        gg.S["points"].update({V: 5, K: 0})
        self.assertEqual(gg.on_kill(K, V, 197)[:2], (2, 3))                # leader bonus too
        gg.S["points"][V] = 1
        self.assertEqual(gg.on_kill(K, V, 238)[:2], (3, 0))           # not below 0

    def test_only_a_knife_takes_points_and_the_setting_stops_it(self):
        """Dec 24, a tester's report. The original's knife kills did (31 of 31)."""
        from unittest import mock
        from sightline_dev import login_flow as lf
        keys = {0x2047: V, 0x2048: K}
        with mock.patch.object(lf.gungame, "active", lambda: True), \
                mock.patch.object(lf.bots, "_stat_key", lambda e: keys[e]):
            for settings, weapon, left in (({}, 3, 6), ({}, 197, 4), ({"gungame_knife_loss": 0}, 197, 6),
                                           ({"gungame_knife_loss": 1}, 197, 5), ({"gungame_knife_loss": "x"}, 197, 4)):
                gg.S["points"].update({V: 6, K: 0})
                with mock.patch.object(lf, "match_settings", lambda: settings):
                    pk, pv, _msgs = lf._gg_kill(0x2047, 0x2048, weapon)
                self.assertEqual((pk > 0, pv, gg.points(V)), (True, left, left), (settings, weapon))

    def test_36_wins_and_no_level_past_the_last(self):
        gg.S["points"][K] = 35
        self.assertEqual(gg.on_kill(K, V, 3), (36, 0, False))
        self.assertEqual(gg.winner(), K)
        self.assertEqual(gg.level(K), 17)

    def test_a_suicide_costs_the_set_loss(self):
        """Board d137 (the owner, from a player's Nov 10 ask): a suicide or fall
        costs a gun (2 points); official (loss 0) kept the points."""
        gg.S["points"][V] = 5
        self.assertEqual(gg.on_kill(V, V, 3), (5, 5, False))                      # default 0: official
        self.assertEqual(gg.on_kill(V, V, 3, self_loss=2), (3, 3, False))
        self.assertEqual(gg.points(V), 3)
        gg.S["points"][V] = 1
        self.assertEqual(gg.on_kill(V, V, 3, self_loss=2)[:2], (0, 0))           # not below 0
        gg.S["points"][V] = gg.WIN_POINTS
        self.assertEqual(gg.on_kill(V, V, 3, self_loss=2)[:2], (gg.WIN_POINTS, gg.WIN_POINTS))  # won stays won

    def test_the_kill_hook_takes_the_setting(self):
        from unittest import mock
        from sightline_dev import login_flow as lf
        keys = {0x2047: V}
        with mock.patch.object(lf.gungame, "active", lambda: True), \
                mock.patch.object(lf.bots, "_stat_key", lambda e: keys[e]):
            gg.S["points"][V] = 6
            with mock.patch.object(lf, "match_settings", lambda: {}):
                pk, pv, msgs = lf._gg_kill(0x2047, 0x2047, 3)
            self.assertEqual((pk, pv), (4, 4))                                    # a gun off by default
            self.assertTrue(msgs and msgs[0][:1] == b"\x3e")                     # the leader's level again
            with mock.patch.object(lf, "match_settings", lambda: {"gungame_suicide_loss": 0}):
                self.assertEqual(lf._gg_kill(0x2047, 0x2047, 3), (4, 4, []))     # official: no loss

    def test_world_deaths_score_nothing(self):
        self.assertIsNone(gg.on_kill(None, V, 0, world=True))
        self.assertEqual(gg.points(V), 0)

    def test_a_fall_in_gun_game_stays_the_players_own_death(self):
        """Nov 10, a player: no death on Oceanfront's canal floor in Gun Game: the
        world death from nobody (0xff points) never reached their game's death."""
        from unittest import mock
        from sightline_dev import login_flow as lf
        msg = (b"\xae\x00" + struct.pack("<IIH", 0x2047, 0x2047, 0xFFFF) + struct.pack("<HIH", 0, 8, 1)
               + bytes(4) + bytes(9) + b"\x00" + b"\x09\x09\x00")
        with mock.patch.object(lf.gungame, "active", lambda: True), \
                mock.patch.object(lf, "match_settings", lambda: {}):
            out = lf.world_death(msg, 0x2047)
            # the same death (killer, points), the world's flags, not the
            # explosion's burn icon (Nov 11, a player's Oceanfront clip)
            self.assertEqual(out[:14] + out[18:], msg[:14] + msg[18:])
            self.assertEqual(struct.unpack_from("<I", out, 14)[0], 0x40)
        with mock.patch.object(lf.gungame, "active", lambda: True), \
                mock.patch.object(lf, "match_settings", lambda: {"gungame_world_flag": False}):
            self.assertEqual(lf.world_death(msg, 0x2047), msg)
        with mock.patch.object(lf.gungame, "active", lambda: False):
            out = lf.world_death(msg, 0x2047)
        self.assertEqual(struct.unpack_from("<I", out, 2)[0], 0)          # elsewhere: from nobody

    def test_set_message_and_random_set(self):
        self.assertEqual(gg.set_msg(), b"\xf9\x06\x01\x00\x00\x00")
        gg.start(rng=random.Random(4))
        self.assertIn(gg.S["set"], range(6))

    def test_shield_level_brings_its_handgun(self):
        gg.start(0)
        gg.S["points"][K] = 32                                       # set 0 level 17: the shield
        w = gg.weapon(K)
        self.assertEqual(w["base"], 209)
        msgs = gg.give_msgs(0x401, w)
        self.assertEqual([m[:6] for m in msgs[:2]], [b"\xb5\x01\x04\x00\x00\x0c", b"\xb5\x01\x04\x00\x00\x00"])
        d = gg.apply_block({"weapons": [None] * 13}, K)
        self.assertEqual(d["weapons"][12], [(210, 2017, 0), 0, []])

    def test_blocks_carry_the_role(self):
        # official: every GunGame block has "gungame_player" (a player: no gun
        # in hand after respawning on the M1014 level)
        gg.start(3)
        gg.S["points"][K] = 30                                       # set 3 level 15: M1014, slot 1
        tail = bytes(33) + b"\x00" + b"\x00"
        d = gg.apply_block({"weapons": [None] * 13, "tail": tail}, K)
        # Oct 29 (a player again): the last byte is the slot held at the
        # spawn, 1 for the M1014 (official 8d / bd: 0, 1, or 4 on the knife)
        self.assertEqual(d["tail"], bytes(33) + b"\x0egungame_player\x01")
        self.assertEqual(d["weapons"][1][0][0], 189)
        self.assertEqual(gg.with_role(d["tail"]), d["tail"])          # once only
        self.assertEqual(gg.with_role(b"short"), b"short")
        gg.S["points"][K] = 0                                        # level 0: a slot-0 rifle
        self.assertEqual(gg.apply_block({"weapons": [None] * 13, "tail": tail}, K)["tail"][-1], 0)
        gg.start(0)
        gg.S["points"][K] = 34                                       # set 0 level 17: the Mace, slot 4
        self.assertEqual(gg.weapon(K)["name"], "MACE")
        self.assertEqual(gg.apply_block({"weapons": [None] * 13, "tail": tail}, K)["tail"][-1], 4)

    def test_respawn_by_itself_after_a_second(self):
        saved = (login_flow.bots.PLAYER_RESPAWN_SECONDS, login_flow.bots.BOT_RESPAWN_SECONDS)
        self.addCleanup(lambda: (setattr(login_flow.bots, "PLAYER_RESPAWN_SECONDS", saved[0]),
                                 setattr(login_flow.bots, "BOT_RESPAWN_SECONDS", saved[1])))
        login_flow.bots.apply_rules(login_flow.mode_rule(55))
        self.assertEqual(login_flow.bots.PLAYER_RESPAWN_SECONDS, 1.0)
        login_flow.bots.apply_rules(login_flow.mode_rule(2))
        self.assertEqual(login_flow.bots.PLAYER_RESPAWN_SECONDS, 5.0)    # Free For All: still 5 s without a request

    def test_mace_level_goes_in_slot_4(self):
        gg.start(0)
        gg.S["points"][K] = 34
        old = [None] * 13
        old[4] = [(197, 2014, 9), 0, []]
        d = gg.apply_block({"weapons": old}, K)
        self.assertEqual(d["weapons"][4][0][0], 214)
        self.assertIsNone(d["weapons"][0])
        self.assertEqual(gg.slot_msg(0x401, K), b"\xf9\x03" + struct.pack("<IB", 0x401, 4))


class OwnSkins(unittest.TestCase):
    """Nov 21, a player: a report (gungame_own_skins)"""

    def setUp(self):
        gg.start(1)
        self.addCleanup(gg.reset)
        self.w = gg.weapon(K)
        self.skin = (int(self.w["base"]), int(self.w["item"]) + 7, 123456)
        self.block = {"weapons": [[self.skin, 0, []]] + [None] * 12}

    def test_off_by_default(self):
        d = gg.apply_block(dict(self.block), K)
        self.assertEqual(d["weapons"][int(self.w["slot"])][0], (int(self.w["base"]), int(self.w["item"]), 0))

    def test_own_skin_on_the_level_gun(self):
        gg.S["own_skins"] = True
        d = gg.apply_block(dict(self.block), K)
        self.assertEqual(d["weapons"][int(self.w["slot"])][0], self.skin)
        # a rewritten block sent back (uid 0) keeps it; the level-up's AddPlayerWeapon carries it too
        gg.apply_block({"weapons": [[(int(self.w["base"]), int(self.w["item"]), 0), 0, []]] + [None] * 12}, K)
        msg = [m for m in gg.give_msgs(0x401, self.w, K) if m[:1] == b"\xb5"][-1]
        self.assertIn(struct.pack("<HHQ", *self.skin), msg)
        self.assertEqual(gg._skin_ref(self.w, K), self.skin)
        self.assertIsNone(gg._skin_ref(self.w, V))                  # someone else: the ladder's own
        gg.reset()
        self.assertFalse(gg.S.get("skins"))


class AllLoadouts(unittest.TestCase):
    """Nov 25, a player: ladder guns in their other loadouts came without their skins (gungame_skins_all_loadouts)."""

    def setUp(self):
        gg.start(1)
        self.addCleanup(gg.reset)
        self.addCleanup(gg.S.pop, "skins_hook", None)
        self.addCleanup(gg.S.pop, "own_skins", None)
        gg.S["own_skins"] = True
        self.w = gg.weapon(K)
        self.skin = (int(self.w["base"]), int(self.w["item"]) + 9, 654321)
        self.asked = []

    def hook(self, key, base):
        self.asked.append((key, base))
        return self.skin if key == K and base == int(self.w["base"]) else None

    def test_a_skin_from_another_loadout(self):
        gg.S["skins_hook"] = self.hook
        d = gg.apply_block({"weapons": [None] * 13}, K)              # the starting loadout hasn't this gun
        self.assertEqual(d["weapons"][int(self.w["slot"])][0], self.skin)
        self.assertEqual(gg._skin_ref(self.w, K), self.skin)
        self.assertEqual(len(self.asked), 1)                            # remembered after the first look
        self.assertIsNone(gg._skin_ref(self.w, V))

    def test_a_broken_lookup_gives_the_plain_gun(self):
        gg.S["skins_hook"] = lambda key, base: 1 / 0
        self.assertIsNone(gg._skin_ref(self.w, K))

    def test_the_own_loadout_wins(self):
        gg.S["skins_hook"] = self.hook
        mine = (int(self.w["base"]), int(self.w["item"]) + 3, 111)
        gg.apply_block({"weapons": [[mine, 0, []]] + [None] * 12}, K)
        self.assertEqual(gg._skin_ref(self.w, K), mine)
        self.assertEqual(self.asked, [])


class OwnGunRef(unittest.TestCase):
    def test_active_loadout_first_then_the_lowest(self):
        def equip(lo, uid):
            return b"\x55\x00" + bytes([lo, 0]) + struct.pack("<Q", uid)
        refs = {11: (17, 500, 11), 12: (17, 501, 12), 13: (17, 502, 13), 14: (9, 600, 14)}
        with mock.patch.object(login_flow, "saved_equips", lambda aid: [equip(5, 11), equip(2, 12), equip(7, 13), equip(3, 14)]), \
                mock.patch.object(login_flow, "_ref_for", lambda uid: refs.get(uid)), \
                mock.patch.object(login_flow, "_load_json_cached", lambda path, default: {"_active": {"7": 7}}):
            self.assertEqual(login_flow._own_gun_ref(7, 17), (17, 502, 13))     # loadout 8 is the active one
            self.assertEqual(login_flow._own_gun_ref(8, 17), (17, 501, 12))     # else the first loadout holding it
            self.assertIsNone(login_flow._own_gun_ref(7, 30))
            self.assertEqual(login_flow._gungame_skin_ref(("pid", 7), 9), (9, 600, 14))
            self.assertIsNone(login_flow._gungame_skin_ref(("bot", 7), 9))


class FakeSession:
    def __init__(self, launch_id, account_id):
        self.launch_id, self.account_id = launch_id, account_id
        self.pushed = []
        self.push = self.pushed.append


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class InTheMatch(unittest.TestCase):
    def setUp(self):
        login_flow.REPLAY_PATH = str(REPLAY)
        settings = login_flow.match_settings
        self.addCleanup(setattr, login_flow, "match_settings", settings)
        login_flow.match_settings = lambda: dict(settings(), gungame=True)
        matchstate.MATCH.players.clear()
        self.addCleanup(matchstate.MATCH.players.clear)
        self.addCleanup(gg.reset)
        login_flow.bots._PLAYERS.clear()
        login_flow.bots._STATE["finished"] = False
        for t in (login_flow._round_clock, login_flow._round_started):
            t.clear()
        self.handler = login_flow.make_login_handler(None)
        self.a = FakeSession(b"G" * 16, 11)
        self.b = FakeSession(b"H" * 16, 12)
        for s in (self.a, self.b):
            login_flow._match_mode[s.launch_id] = 55
            self.addCleanup(login_flow._match_mode.pop, s.launch_id, None)
        self.out_a = list(self.handler(self.a, Frame(0, bytes.fromhex("770000000000000000370000000000"))))
        self.out_b = list(self.handler(self.b, Frame(0, bytes.fromhex("770000000000000000370000000000"))))
        self.pa = matchstate.MATCH.by_launch(self.a.launch_id)
        self.pb = matchstate.MATCH.by_launch(self.b.launch_id)

    def test_opening_tells_the_set_and_starts_on_the_first_gun(self):
        self.assertTrue(gg.active())
        i = next(i for i, m in enumerate(self.out_a) if m[:2] == b"\xf9\x0a")
        self.assertEqual(self.out_a[i + 1], gg.set_msg())
        self.assertFalse(any(m[:1] == b"\x3e" for m in self.out_a))
        enter = next(m for m in self.out_a if m[:1] == b"\x77")
        d, _ = login_flow.parse_loadout_block(enter, 23)
        first = gg.sets()[gg.S["set"]][0]
        held = d["weapons"][first["slot"]][0]
        self.assertEqual((held[0], held[1], held[2]), (first["base"], first["item"], 0))
        self.assertEqual(sum(1 for w in d["weapons"][:4] if w), 1)        # nothing else to shoot with
        self.assertIn(b"\x0egungame_player", enter)                     # the role, as official

    def kill(self, killer, victim):
        out = []
        with login_flow.bots._STATE["lock"]:
            login_flow.bots._PLAYERS[victim.entity].update(protected_until=0, dead=False, hp=100.0)
            out = login_flow.damage_real_player(victim, killer.entity, login_flow.player_team(killer),
                                                gg.sets()[gg.S["set"]][0]["base"], 1000.0, lambda shown: b"\xbf")
        return out

    def test_two_kills_bring_the_next_gun_before_the_kill(self):
        out = self.kill(self.pa, self.pb)
        ae = [m for m in out if m[:1] == b"\xae"]
        self.assertTrue(any(m[:1] == b"\x3e" for m in out))
        self.assertFalse(any(m[:1] == b"\xb5" for m in out))
        self.assertEqual(ae[0][-3], 1)                                     # killer kills = points
        login_flow.bots._PLAYERS[self.pb.entity]["dead"] = False
        out = self.kill(self.pa, self.pb)
        ops = [m[:1] for m in out]
        self.assertLess(ops.index(b"\x3e"), ops.index(b"\xb5"))
        self.assertLess(ops.index(b"\xb5"), ops.index(b"\xae"))
        b5 = next(m for m in out if m[:1] == b"\xb5")
        second = gg.sets()[gg.S["set"]][1]
        self.assertEqual(struct.unpack_from("<IBHH", b5, 1), (self.pa.entity, second["slot"], second["base"], second["item"]))
        f9 = next(m for m in out if m[:2] == b"\xf9\x03")
        self.assertEqual(f9, b"\xf9\x03" + struct.pack("<IB", self.pa.entity, second["slot"]))
        ae = next(m for m in out if m[:1] == b"\xae")
        self.assertEqual(ae[-3], 2)
        # A's next life starts with the second gun, and f9 03 follows the respawn
        self.a.pushed.clear()
        login_flow._respawn_everywhere(self.pa.entity)
        own = self.a.pushed[0]
        d, _ = login_flow.parse_loadout_block(own, 6)
        self.assertEqual(d["weapons"][second["slot"]][0][0], second["base"])
        self.assertTrue(any(m[:2] == b"\xf9\x03" for m in self.a.pushed))

    def test_bots_follow_their_own_level(self):
        bots = login_flow.bots
        ents = sorted(bots._STATE["bots"])
        if not ents:
            self.skipTest("no bots in this setup")
        ent = ents[0]
        key = bots._stat_key(ent)
        gg.S["points"][key] = 4                                           # level 3
        gun = gg.weapon(key)
        self.assertEqual(bots.bot_weapon(ent), gun["base"])
        bots._STATE["bots"][ent]["hp"] = 0
        out = bots.resurrect(ent)
        bd = out[0]
        d, _ = login_flow.parse_loadout_block(bd, 10)
        self.assertEqual(d["weapons"][gun["slot"]][0][0], gun["base"])
        self.assertTrue(any(m[:2] == b"\xf9\x03" for m in out))

    def test_off_by_default_plays_free_for_all(self):
        login_flow.match_settings = lambda: {}
        self.assertEqual(login_flow.pick_quick_mode([55]), 2)
        self.assertEqual(login_flow.custom_room_mode({"c": 55}), 2)

    def test_unbuilt_modes_get_their_stand_in_in_custom_rooms(self):
        # Oct 29, a player: Resource Takeover / Frontline rooms were empty maps
        login_flow.match_settings = lambda: {}
        self.assertEqual(login_flow.custom_room_mode({"c": 23}), 1)       # Resource Takeover
        self.assertEqual(login_flow.custom_room_mode({"c": 53}), 53)      # Capture the Flag runs as itself
        self.assertEqual(login_flow.custom_room_mode({"c": 5}), 5)


if __name__ == "__main__":
    unittest.main()
