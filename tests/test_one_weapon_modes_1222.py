# SPDX-License-Identifier: AGPL-3.0-only
"""One-weapon modes, a test server round of Dec 22: the MP picked up in the pistol modes, fists that hit in Boxing, bots'
semi-automatic guns at a player's pace, no melee in the pistol modes, no drones in Rocket Battle, launchers that don't
lie on the ground as live rounds."""
import json
import os
import struct
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("IRONSIGHT_WORKER", "1")

from sightline_dev import login_flow as lf  # noqa: E402

bots = lf.bots
MP, GLOCK18C, AK12, EMP, ROCKET, M320 = 242, 213, 1, 198, 249, 193
ME, BOT = 0x7c01, 0x7c02


def entry(gun, item=0xFFFF):
    return struct.pack("<HHQ", gun, item, 0) + b"\x00"


class Base(unittest.TestCase):
    def setUp(self):
        self.settings = {}
        self.log, self.sent = [], []
        for name, new in (("match_settings", lambda: self.settings),
                          ("_log_event", lambda ev, **kw: self.log.append((ev, kw))),
                          ("_log_error", lambda *a: self.fail(a)), ("_broadcast", self.sent.extend)):
            p = mock.patch.object(lf, name, new)
            p.start()
            self.addCleanup(p.stop)
        keys = ("role_mode", "finished", "semi_auto_pace", "modifier", "launcher_drops", "weapon_entry_hook",
                "no_weapon_drops", "weapon_profile", "ffa")
        saved = {k: bots._STATE.get(k) for k in keys}
        self.addCleanup(bots._STATE.update, saved)
        timers = list(bots._STATE["timers"])
        self.addCleanup(lambda: bots._STATE["timers"].__setitem__(slice(None), timers))
        for k in keys:
            bots._STATE[k] = None
        bots._STATE["finished"] = bots._STATE["ffa"] = False


class PistolModes(Base):
    def test_every_semi_automatic_pistol_can_be_picked_up(self):
        semi = [g for g in bots.GUNS if lf._semi_auto_pistol(g)]
        self.assertIn(MP, semi)
        self.assertTrue(all(lf.mode_gun_ok("pistol", g) for g in semi))
        self.assertFalse(lf.mode_gun_ok("pistol", AK12))
        self.settings["pickup_mode_kit_only"] = True
        bots._STATE["role_mode"] = 67
        for gun, refused in ((MP, False), (AK12, True)):
            with mock.patch.object(bots, "weapon_drop_gun", return_value=gun):
                self.assertEqual(lf._mode_pickup_refused(b"\xb3" + struct.pack("<I", 5)), refused)

    def test_no_melee_only_when_set(self):
        knife = [(197, 0, 0), 0, []]
        d = {"weapons": [None, [(MP, 1, 1), 1, [None] * 5], None, None, knife] + [None] * 8, "tail": b""}
        self.settings["pistol_own_sidearm"] = True
        self.assertEqual(lf._pistol_secondary_block(
            {"weapons": list(d["weapons"]), "tail": b""})["weapons"][4], knife)
        self.settings["pistol_no_melee"] = True
        w = lf._pistol_secondary_block({"weapons": list(d["weapons"]), "tail": b""})["weapons"]
        self.assertIsNone(w[4])
        self.assertEqual(w[1][0][0], MP)


class RocketBattle(Base):
    def test_drones_off_only_when_set_and_only_there(self):
        self.assertFalse(lf._rocket_drones_off(lf.ROCKET_MODE))
        self.settings["rocket_no_drones"] = True
        self.assertTrue(lf._rocket_drones_off(lf.ROCKET_MODE))
        self.assertFalse(lf._rocket_drones_off(2))
        with open(ROOT / "sightline_dev" / "original_settings.json", encoding="utf-8") as fh:
            self.assertNotIn("rocket_no_drones", json.load(fh))

    def drop(self, gun, mode, item=0xFFFF):
        bots._STATE["role_mode"] = mode
        bots._STATE["weapon_entry_hook"] = lambda ent: entry(gun, item)
        with mock.patch.object(bots, "_picked_entry", return_value=None):
            return bots.weapon_drop(BOT, pos=[0, 0, 0])

    def test_a_dead_ones_launcher_does_not_lie_there(self):
        with mock.patch.object(bots, "is_bot", return_value=True):
            self.assertEqual(self.drop(ROCKET, 62), [])
            self.assertEqual(self.drop(EMP, 2, item=7), [])
            self.assertEqual(len(self.drop(M320, 2, item=7)), 1)
            self.assertEqual(len(self.drop(EMP, 45)), 1)                    # Battle Royale's loot
            self.assertEqual(self.drop(ROCKET, 45), [])
            self.assertEqual(len(self.drop(AK12, 2, item=101)), 1)
            bots._STATE["launcher_drops"] = True
            self.assertEqual(len(self.drop(ROCKET, 62)), 1)

    def test_a_modes_own_gun_goes_after_its_time(self):
        n = len(bots._STATE["timers"])
        with mock.patch.object(bots, "is_bot", return_value=True):
            msg = self.drop(184, 47)[0]
            obj = struct.unpack_from("<I", msg, 15)[0]
            self.assertIn(obj, bots._WEAPON_DROPS)
            self.assertEqual(len(bots._STATE["timers"]), n + 1)
            bots._STATE["timers"].pop()[1]()
            self.assertNotIn(obj, bots._WEAPON_DROPS)
            self.drop(184, 45)
            self.assertEqual(len(bots._STATE["timers"]), n)                 # loot stays for the match

    def test_one_from_before_the_update_goes_at_the_first_report(self):
        bots._STATE["role_mode"] = 62
        bots._WEAPON_DROPS[77001] = entry(ROCKET)
        bots._WEAPON_DROPS[77002] = entry(AK12)
        self.addCleanup(bots._WEAPON_DROPS.pop, 77002, None)
        self.assertTrue(lf._launcher_lying(77001))
        self.assertEqual(self.sent, [b"\xb8" + struct.pack("<IBI", 77001, 0, 0)])
        self.assertFalse(lf._launcher_lying(77001))
        self.assertTrue(lf._launcher_lying(77002))                          # not a launcher: stays, nothing sent
        self.assertIn(77002, bots._WEAPON_DROPS)
        self.assertTrue(lf._launcher_lying(77002))
        self.assertEqual(len(self.sent), 1)
        self.assertEqual([e for e, _f in self.log], ["launcher_drop_gone", "drop_reported_as_round"])      # once


class Boxing(Base):
    def setUp(self):
        super().setUp()
        self.me = mock.Mock(entity=ME, account_id=5, launch_id=b"B" * 16)
        for name, new in (("_player_of", lambda s: self.me), ("player_team", lambda p: 0), ("pvp_hit", lambda *a: False)):
            p = mock.patch.object(lf, name, new)
            p.start()
            self.addCleanup(p.stop)
        lf._match_mode[self.me.launch_id] = lf.BOXING_MODE
        self.addCleanup(lf._match_mode.pop, self.me.launch_id, None)
        self.addCleanup(lf._punch_at.pop, self.me.launch_id, None)
        lf._punch_at.pop(self.me.launch_id, None)
        lf._sniper_melee_seen.pop(self.me.launch_id, None)
        bots._PLAYERS[ME] = {"team": 0, "dead": False, "pos": [0.0, 0.0, 0.0], "yaw": bots._yaw_to((0, 0, 0), (0, 0, 100))}
        self.addCleanup(bots._PLAYERS.pop, ME, None)
        bots._STATE["bots"][BOT] = {"hp": 100.0, "team": 1, "pos": [0.0, 0.0, 120.0], "name": "x"}
        self.addCleanup(bots._STATE["bots"].pop, BOT, None)
        self.runs = []
        p = mock.patch.object(lf.threading, "Timer", lambda s, fn: self.runs.append(fn) or mock.Mock())
        p.start()
        self.addCleanup(p.stop)

    def punch(self, sub=3):
        lf._boxing_punch(None, b"\xf3" + struct.pack("<I", ME) + bytes([sub, 0]))

    def test_a_punch_lands_with_the_fists_damage(self):
        hits = []
        with mock.patch.object(bots, "on_hit", lambda hit, bc: hits.append(hit) or True):
            self.punch()
            self.punch()                                                    # the same punch's second press
            self.assertEqual(len(self.runs), 1)
            self.assertTrue(self.runs[0]())
        target, attacker, gun = struct.unpack_from("<IIH", hits[0], 1)
        self.assertEqual((target, attacker, gun), (BOT, ME, 0))
        self.assertEqual(bots.gun_damage(0, 2, 100.0), 5.0)                    # (official: 182 of 182 punches)
        self.assertEqual(self.log[0][0], "sniper_melee")

    def test_nobody_in_reach_another_mode_off_or_the_games_own_hit(self):
        bots._STATE["bots"][BOT]["pos"] = [0.0, 0.0, 900.0]
        self.punch()
        self.assertFalse(self.runs.pop()())
        lf._punch_at.clear()
        self.punch(sub=0x48)
        lf._match_mode[self.me.launch_id] = 2
        self.punch()
        lf._match_mode[self.me.launch_id] = lf.BOXING_MODE
        self.settings["boxing_server_hits"] = False
        self.punch()
        self.assertEqual(self.runs, [])
        self.settings.clear()
        bots._STATE["bots"][BOT]["pos"] = [0.0, 0.0, 120.0]
        self.punch()
        lf._sniper_melee_seen[self.me.launch_id] = time.monotonic() + 1
        self.assertFalse(self.runs.pop()())


class SemiAutoPace(Base):
    def test_off_as_before(self):
        wp = bots.bot_profile({"gun": 180})
        self.assertEqual((wp["interval"], wp["burst"]), (0.3, (2, 3)))

    def test_by_gun_and_difficulty(self):
        bots._STATE["semi_auto_pace"] = True
        self.assertAlmostEqual(bots.bot_profile({"gun": 180})["interval"], 0.191)
        self.assertAlmostEqual(bots.bot_profile({"gun": 4})["interval"], 0.180)
        self.assertEqual(bots.bot_profile({"gun": 185})["burst"], bots.SEMI_HEAVY_BURST)
        gaps = []
        for m in ("bot_normal", None, "bot_easy"):
            bots._STATE["modifier"] = m
            gaps.append(bots.bot_profile({"gun": MP})["interval"])
        self.assertEqual(gaps, sorted(gaps))
        for g in bots.SEMI_GAPS_MS:                                         # never faster than the gun itself
            self.assertGreaterEqual(bots.semi_gap(g) * 1000, bots.gun_fire(g)[2])
        for g in (AK12, 112, 191, 194, ROCKET, 0, 252):
            self.assertIsNone(bots.semi_gap(g), g)
        self.assertIsNone(bots.bot_profile({"gun": AK12}).get("spread"))
        bots._STATE["modifier"] = None
        bots._STATE["weapon_profile"] = "pistol"
        self.assertAlmostEqual(bots.bot_profile({})["interval"], 0.191)     # the mode's plain M1911


if __name__ == "__main__":
    unittest.main()
