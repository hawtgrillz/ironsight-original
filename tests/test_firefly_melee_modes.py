# SPDX-License-Identifier: AGPL-3.0-only
"""Firefly War (47) and Melee (25) as a tester asked for them (Dec 23).

Drones that flash as ready and can't be called: the game puts the drones of the mode's role (player_role.lua) over the
block's own (ironsight.exe 0x1400daba0) and lights a slot at THAT drone's cost; ours counted for the loadout's. "role_drones".
Firefly War: "firefly_ready" (the drone needs no charging) and "firefly_python_only" (no knife, no Decoy Grenade).
Melee's bots swinging a knife they hold already: official f3 15 00 / 01 and the idle 48, no weapon switch. "bot_melee_in_hand".
"""
import json
import os
import struct
import sys
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from sightline_dev import bots, drones, login_flow as lf  # noqa: E402
from test_bot_ai import BotCase, make_bot  # noqa: E402
from test_same_loadout_every_life import TEMPLATE  # noqa: E402

AID, ENT, LAUNCH = 0x5A01, 0x4B1, b"L" * 16
OWN = [(20, 5577, 7), (17, 5503, 8), (13, 5538, 9)]             # Crawler 800, Firefly 1,200, Escort 2,000
W = [[(101, 5, 77), 1, [None] * 5], [(180, 6, 78), 1, [None] * 5], [(224, 7, 79), 0, []], [(229, 8, 80), 0, []],
     [(197, 9, 81), 0, []]] + [None] * 4 + [[(0, 0xFFFF, 0), 0, []]] + [None] * 3
TAIL = bytes(lf.gungame.ROLE_AT) + b"\x00\x00"


class Case(unittest.TestCase):
    def setUp(self):
        self.ms = {}
        self.addCleanup(drones.MS_MODE.clear)
        self.addCleanup(drones.ALWAYS.clear)
        self.addCleanup(drones._P.pop, ENT, None)
        self.addCleanup(lambda: [drones._OBJ.pop(o) for o in [o for o, d in drones._OBJ.items() if d.get("owner") == ENT]])
        p = mock.patch.object(lf, "match_settings", lambda: self.ms)
        p.start()
        self.addCleanup(p.stop)

    def block(self, mode):
        d = {"weapons": list(W), "drones": list(OWN), "tail": TAIL}
        return lf._role_block(lf._role_drones_block(d, mode), mode)


class RoleDrones(Case):
    def test_off_the_loadouts_own(self):
        for mode in (25, 47, 62, 7, 52):
            self.assertEqual(self.block(mode)["drones"] if mode != 7 else
                             lf._role_drones_block({"drones": OWN}, mode)["drones"], OWN)
            lf._drone_mode_rates(mode)
            self.assertEqual((drones.MS_MODE, drones.ALWAYS), ({}, set()))

    def test_on_the_roles(self):
        self.ms = {"role_drones": True}
        self.assertEqual(self.block(25)["drones"], [(24, 0xFFFF, 0), (1, 0xFFFF, 0), (3, 0xFFFF, 0)])
        self.assertEqual(self.block(47)["drones"], [(17, 0xFFFF, 0), None, None])
        self.assertEqual(self.block(62)["drones"], [(8, 0xFFFF, 0), None, None])
        self.assertEqual(lf._role_drones_block({"drones": OWN}, 1)["drones"], OWN)            # no role: untouched
        self.ms = {"role_drones": [25]}
        self.assertEqual(self.block(47)["drones"], OWN)
        self.assertEqual(self.block(25)["drones"][0][0], 24)

    def test_the_scripts_rates(self):
        self.ms = {"role_drones": True}
        lf._drone_mode_rates(25)
        self.assertEqual(drones.MS_MODE, {1: 200.0, 0: 200.0})
        lf._drone_mode_rates(47)
        self.assertEqual(drones.MS_MODE, {1: 18.0, 0: 60.0})
        lf._drone_mode_rates(62)                                                              # its script names none
        self.assertEqual(drones.MS_MODE, {})
        self.ms["drone_mode_rates"] = False
        lf._drone_mode_rates(25)
        self.assertEqual(drones.MS_MODE, {})

    def test_the_report_lit_but_turned_down(self):
        """The game lights slot 3 at the UAV's 1,400 points; the server wanted the Escort's 2,000."""
        shown = drones.DRONES[lf.ROLE_DRONES[25][2]][1]
        self.assertEqual(shown, 1400)
        for refs, called in ((OWN, False), (lf.ROLE_DRONES[25], True)):
            drones.join(ENT, refs if refs is OWN else [(x, 0xFFFF, 0) for x in refs], now=0.0)
            at = next(t for t in range(3000) if drones.points(ENT, 0, now=float(t))[2] >= shown)
            _all, mine = drones.reserve(ENT, 2, 0, now=float(at))
            self.assertEqual(bool(mine), called)

    def test_no_drone_perks_under_a_role_with_its_own(self):
        """The role's perks replace the player's in the game: at 90 % of the points it wouldn't light the drone."""
        with mock.patch.object(lf, "_perks_of", lambda a: [86]):
            for mode, ms, has in ((25, {}, True), (25, {"role_drones": True}, False), (62, {"role_drones": True}, True),
                                  (1, {"role_drones": True}, True), (47, {"firefly_ready": True}, False),
                                  (47, {"firefly_python_only": True}, True)):
                self.ms = ms
                with self.subTest(mode=mode, ms=ms), mock.patch.object(lf, "_account_mode", lambda a, m=mode: m):
                    self.assertEqual("callpoint" in lf._drone_perk_rates(AID), has)


class Firefly(Case):
    def test_only_python_and_firefly(self):
        self.ms = {"firefly_python_only": True}
        d = self.block(47)
        self.assertEqual([i for i, w in enumerate(d["weapons"]) if w], [1, 9])
        self.assertEqual(d["weapons"][1][0][0], lf.PYTHON_GUN)
        self.assertEqual(d["drones"], [(17, 0xFFFF, 0), None, None])
        self.assertEqual(d["tail"][lf.gungame.ROLE_AT:], b"\x00\x01")        # no role (its knife would come back), slot 1 held
        d = lf._bot_role_block({"weapons": list(W), "drones": list(OWN), "tail": TAIL}, 47)
        self.assertEqual([i for i, w in enumerate(d["weapons"]) if w], [1, 9])
        self.assertEqual(d["drones"], [(17, 0xFFFF, 0), None, None])

    def test_off_the_games_own_kit(self):
        d = self.block(47)
        self.assertEqual([i for i, w in enumerate(d["weapons"]) if w], [1, 3, 4, 9])
        self.assertIn(b"fire_fly_war_player", d["tail"])

    def test_only_in_firefly_war(self):
        self.ms = {"firefly_python_only": True, "firefly_ready": True}
        self.assertTrue(self.block(25)["weapons"][4])
        self.assertEqual(self.block(25)["drones"], OWN)
        lf._drone_mode_rates(25)
        self.assertEqual(drones.ALWAYS, set())

    def test_ready_from_the_start_and_again_once_it_is_gone(self):
        self.ms = {"firefly_ready": True}
        lf._drone_mode_rates(47)
        drones.join(ENT, [(17, 0xFFFF, 0), None, None], now=100.0)
        self.assertEqual(drones.ready(ENT, 0, now=100.0), [1, 0, 0])
        for t in (100.0, 110.0, 120.0):                                       # three in a row
            _all, mine = drones.reserve(ENT, 0, 0, now=t)
            self.assertTrue(mine)
            obj = struct.unpack_from("<I", mine[0], 6)[0]
            to_all, _o = drones.call(ENT, b"\xa2" + struct.pack("<I", obj) + bytes(36) + b"\x00", 0, now=t, player_id=AID)
            self.assertTrue(any(m[:1] == b"\xa1" and struct.unpack_from("<H", m, 1)[0] == 17 for m in to_all))
            self.assertEqual(drones.ready(ENT, 0, now=t + 0.5), [0, 0, 0])    # one at a time
            self.assertEqual(drones.reserve(ENT, 0, 0, now=t + 0.5), ([], []))
            drones._OBJ.pop(obj)                                              # it went off
            self.assertEqual(drones.ready(ENT, 0, now=t + 1.0), [1, 0, 0])
        d2 = drones.ready_update(ENT, AID, 0, now=121.5)
        self.assertEqual(d2[-3:], b"\x01\x00\x00")

    def test_one_nobody_ended_doesnt_block_it(self):
        drones.ALWAYS.add(17)
        drones.join(ENT, [(17, 0xFFFF, 0), None, None], now=100.0)
        drones._OBJ[0x7A11] = {"owner": ENT, "slot": 0, "drone": 17, "called": True, "called_at": 100.0}
        self.assertEqual(drones.ready(ENT, 0, now=103.0), [0, 0, 0])
        self.assertEqual(drones.ready(ENT, 0, now=108.0), [1, 0, 0])

    def test_a_players_knife_hits_nobody(self):
        hits = []
        lf.matchstate.MATCH.join(LAUNCH, AID, "P", None)               # (only a player of the match is listened to)
        self.addCleanup(lf.matchstate.MATCH.leave, LAUNCH)
        with mock.patch.object(bots, "melee_as_hit", lambda m: b"h" * 20), mock.patch.dict(lf._match_mode, {LAUNCH: 47}), \
                mock.patch.object(lf, "drone_body_hit", lambda *a: False), mock.patch.object(lf, "pvp_hit", lambda *a: hits.append(1) or True), \
                mock.patch.object(lf, "_hit_outcome", lambda *a: "ok"), mock.patch.object(lf, "_repeat_hit", lambda *a: False):
            for ms, n in (({"firefly_python_only": True}, 0), ({}, 1)):
                self.ms = ms
                lf.udp_handler(SimpleNamespace(launch_id=LAUNCH, account_id=AID),
                               bytes(12) + struct.pack("<H", 31) + b"\x91" + bytes(30))
                self.assertEqual(len(hits), n)


@unittest.skipUnless(os.path.exists(TEMPLATE), "needs the recorded template")
class Lives(Case):
    """The first life, the others' view and a respawn, and the drones the server counts."""
    def setUp(self):
        super().setUp()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.equips = os.path.join(tmp.name, "equips.json")
        for p in (mock.patch.object(lf, "REPLAY_PATH", TEMPLATE), mock.patch.object(lf, "EQUIP_PATH", self.equips),
                  mock.patch.dict(lf._SAVED_EQUIPS, {}, clear=True), mock.patch.object(lf, "_owned_uids", lambda a: None),
                  mock.patch.dict(lf._match_mode, {LAUNCH: 1}), mock.patch.dict(lf.matchstate.MATCH.players, {}, clear=True)):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(bots._STATE["bots"].clear)
        self.player = lf.matchstate.Player(LAUNCH, AID, "a player", ENT, 0, None)
        lf.matchstate.MATCH.players[LAUNCH] = self.player

    def lives(self, mode, saved=None, active=0):
        with open(self.equips, "w") as f:
            json.dump({str(AID): saved or {}, "_active": {str(AID): active}}, f)
        lf._SAVED_EQUIPS.clear()
        lf._match_mode[LAUNCH] = mode
        lf.new_match()
        first = next(m for m in lf.match_opening(AID, mode=mode) if m[0] == 0x77)
        others = next(m for m in lf.add_player_for(self.player) if m[0] == 0xAF)
        lf._drone_join(ENT, AID)
        return [lf.parse_loadout_block(b, at)[0] for b, at in
                ((first, 23), (others, lf._parse_add_player(others) + 4), (lf.loadout_block(AID), 0))]

    def test_block_and_server_have_the_same_drones(self):
        self.ms = {"map": 1005, "role_drones": True, "firefly_ready": True, "firefly_python_only": True}
        for mode, want in ((25, [24, 1, 3]), (47, [17, None, None])):
            for d in self.lives(mode):
                self.assertEqual([r and r[0] for r in d["drones"]][:3], want)
            self.assertEqual([s and s["drone"] for s in drones._P[ENT]["slots"]], want)
            lf._drone_refresh(ENT, AID)                                        # a respawn
            self.assertEqual([s and s["drone"] for s in drones._P[ENT]["slots"]], want)
        self.assertEqual(drones.ready(ENT, 0), [1, 0, 0])

    def test_melee_has_the_knife_of_the_loadout_picked(self):
        slots = lf._load_json_cached(lf.UNLOCK_SLOTS_PATH, {})["slots"]
        knives = [s[2] for s in slots if len(s) == 4 and s[0] == 0 and s[1] == 4][:2]
        saved = {f"{lo}:0:4": lf._equip_reply(0, lo, 4, lf._uid_of_item(k)).hex() for lo, k in enumerate(knives)}
        for lo, knife in enumerate(knives):
            for d in self.lives(25, saved, lo):
                self.assertEqual([i for i, w in enumerate(d["weapons"]) if w], [2, 3, 4, 9])
                self.assertEqual(d["weapons"][4][0][1], knife)


class InHand(BotCase):
    BOT, PLAYER = 0x6A11, 0x7A11

    def setUp(self):
        super().setUp()
        for k in ("knife", "no_knife_mode", "role_knife", "bot_gun_hook", "melee_hook", "timers", "weapon_profile", "melee_in_hand"):
            if k in bots._STATE:
                self.addCleanup(bots._STATE.__setitem__, k, bots._STATE[k])
            else:
                self.addCleanup(bots._STATE.pop, k, None)
        bots._STATE.update(knife=True, no_knife_mode=False, role_knife=None, bot_gun_hook=lambda e: None, melee_hook=None, timers=[])
        bots.set_weapon_profile("melee")
        self.bot = make_bot(self.BOT, 0, (0, 0, 0))
        self.bot["hold_slot"] = 4
        bots._STATE["bots"] = {self.BOT: self.bot}
        bots._PLAYERS[self.PLAYER] = {"pos": [0, 0, 150], "team": 1, "hp": 100.0}
        self.now = time.monotonic()

    def swing(self, heavy):
        """[(s after the swing, message)] until the next one may start."""
        out, sent = [], []
        with mock.patch("random.random", return_value=0.0 if heavy else 0.61), mock.patch("random.uniform", return_value=0.2):
            for dt in (0.0, 0.2):
                bots._knife_swing(self.BOT, self.bot, "player", self.PLAYER, [0, 0, 150], self.now + dt, out)
            sent += [(0.0, m) for m in out]
            for n in range(1, 60):
                tcp = []
                bots._knife_tick(self.BOT, self.bot, self.now + 0.2 + n / 30, tcp, lambda m: None, lambda e: [])
                bots._switch_tick(self.BOT, self.bot, self.now + 0.2 + n / 30, tcp)
                sent += [(n / 30, m) for m in tcp]
        return [(t, m) for t, m in sent if m[:1] in (b"\x85", b"\xf3")]

    def subs(self, got):
        return [m[5:7].hex() for _t, m in got if m[:1] == b"\xf3"]

    def test_as_the_official_players(self):
        bots._STATE["melee_in_hand"] = True
        for heavy, code, idle in ((False, "1500", 0.575), (True, "1501", 1.385)):
            self.bot.pop("knife_ready", None)
            got = self.swing(heavy)
            self.assertEqual(self.subs(got), [code, "4800"])
            self.assertFalse([m for _t, m in got if m[:1] == b"\x85"])        # no switch
            self.assertAlmostEqual(got[-1][0], idle, delta=0.05)
            self.assertGreaterEqual(self.bot["knife_ready"], self.now + 0.2 + idle - 0.001)

    def test_off_or_with_a_gun_in_hand_as_before(self):
        for on, slot in ((False, 4), (True, 0)):
            bots._STATE["melee_in_hand"] = on
            self.bot["hold_slot"] = slot
            for k in ("knife_ready", "knife", "switch_subs"):
                self.bot.pop(k, None)
            got = self.swing(True)
            self.assertEqual(self.subs(got)[0], "1503")
            self.assertTrue([m for _t, m in got if m[:1] == b"\x85"])

    def test_it_still_hits(self):
        bots._STATE["melee_in_hand"] = True
        self.swing(True)
        self.assertLess(bots._PLAYERS[self.PLAYER]["hp"], 100.0)

    def test_no_knife_in_firefly_war(self):
        bots._STATE["no_knife_mode"] = True
        bots.set_weapon_profile("python")
        self.bot.update(hold_slot=1, reload_done=self.now + 3)
        self.assertEqual(self.swing(True), [])


if __name__ == "__main__":
    unittest.main()
