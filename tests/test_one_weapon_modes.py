# SPDX-License-Identifier: AGPL-3.0-only
"""The one-weapon modes as testers asked for them (Dec 23), each behind a setting that is off in the original: grenades in
Shotgun Match, its power-ups in the pistol, crossbow, sniper and rocket modes, their icons on the minimap, a bot's snowball
that hurts when it lands, Snowball's goal in points; and !mode tutorial."""
import struct
import sys
import time
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from sightline_dev import live_items as li, login_flow as lf  # noqa: E402
from quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401

bots = lf.bots
ME, BOT, THIRD = 0x298, 0x2001, 0x2002
EMPTY = [(0, 0xFFFF, 0), 0, []]


def gun(number, item=0xFFFF, uid=0):
    return [(number, item, uid), 0, []]


class Case(unittest.TestCase):
    def setUp(self):
        self.settings, self.sent, self.mine = {}, [], []
        saved, players, stats = dict(bots._STATE), dict(bots._PLAYERS), dict(bots._STATS)
        self.addCleanup(lambda: (bots._STATE.clear(), bots._STATE.update(saved)))
        self.addCleanup(lambda: (bots._PLAYERS.clear(), bots._PLAYERS.update(players)))
        self.addCleanup(lambda: (bots._STATS.clear(), bots._STATS.update(stats)))
        self.addCleanup(bots._SNOW_FLYING.clear)
        self.me = types.SimpleNamespace(entity=ME, launch_id=b"one weapon", account_id=9)
        for name, v in (("_broadcast", self.sent.extend), ("_push_tcp", lambda p, m: self.mine.extend(m)),
                        ("_round_clock", {b"one weapon": 0.0}), ("_live_pending", {}), ("_finished", set()),
                        ("match_settings", lambda: dict(self.settings))):
            self.patch(lf, name, v)
        self.patch(lf.matchstate.MATCH, "players", {9: self.me})
        bots._PLAYERS.clear()
        bots._PLAYERS[ME] = {"hp": 100.0, "team": 1, "dead": False, "pos": [0.0, 0.0, 900.0]}
        bots._STATE.update(live_items=None, finished=False, room_goal=None,
                           bots={BOT: {"hp": 100.0, "team": 0, "pos": [0.0, 0.0, 0.0], "name": "x"}})

    def patch(self, *a):
        p = mock.patch.object(*a)
        p.start()
        self.addCleanup(p.stop)


class ShotgunGrenades(Case):
    BLOCK = {"weapons": [gun(1), gun(190, 21139, 5), gun(225), gun(229)] + [EMPTY] * 9}

    def slots(self, **kw):
        got = lf._shotgun_role_block({"weapons": [list(w) for w in self.BLOCK["weapons"]]}, **kw)["weapons"]
        return [w[0][0] if w else 0 for w in got[:4]]

    def test_only_with_the_setting_and_never_for_a_bot(self):
        self.assertEqual(self.slots()[2:], [0, 0])
        self.settings["shotgun_own_grenades"] = True
        self.assertEqual(self.slots()[0], 0)
        self.assertIn(self.slots()[1], (189, 190, 191, 192))
        self.assertEqual(self.slots()[2:], [225, 229])
        self.assertEqual(self.slots(bot=True)[2:], [0, 0])


class PowerUpModes(Case):
    def test_where_they_are(self):
        everywhere = li.MODES + li.EXTRA_MODES
        on = lambda **kw: {m for m in everywhere + (1, 3) if li.in_mode(m, kw)}  # noqa: E731
        self.assertEqual(on(), set())
        self.assertEqual(on(live_items_modes=True), set())
        self.assertEqual(on(live_items=True), set(li.MODES))
        self.assertEqual(on(live_items=True, live_items_modes=[65, 1]), set(li.MODES) | {65})
        self.assertEqual(on(live_items=True, live_items_modes=True), set(everywhere))

    def test_a_blast_only_there(self):
        for extra, want in ((False, 30.0), (True, 60.0)):
            bots._STATE["live_items"] = dict(li.new_state(1019), extra=extra)
            li.use(bots._STATE["live_items"], ME, li.DAMAGE, time.monotonic())
            self.assertEqual(bots.live_blast_damage(BOT, ME, 30.0), want)
        bots._STATE["live_items"] = None
        self.assertEqual(bots.live_blast_damage(BOT, ME, 30.0), 30.0)

    def used(self, slot3, left):
        """What comes back after a power-up from slot 3 was used."""
        bots._STATE["live_items"] = s = {"map": 1019, "extra": True}
        self.patch(lf, "life_loadout_block", lambda p: b"")
        self.patch(lf, "parse_loadout_block", lambda b, at: ({"weapons": [EMPTY] * 3 + [slot3]}, 0))
        self.patch(lf, "_ammo_state", lambda e: left)
        lf._live_items_tick()
        s["back"] = {ME: time.monotonic() - 1}
        self.sent.clear()
        self.mine.clear()
        lf._live_items_tick()
        self.assertEqual(s["back"], {})
        return [m for m in self.sent if m[:1] == b"\xb5"], [m for m in self.mine if m[:1] == b"\x9c"]

    def test_the_own_grenade_comes_back(self):
        give, ammo = self.used(gun(229, 0xFFFF, 0), None)
        self.assertEqual(give, [b"\xb5" + struct.pack("<IBHHQBI", ME, 3, 229, 0xFFFF, 0, 0, 1)])
        self.assertEqual(ammo, [b"\x9c" + struct.pack("<IQHHH", ME, 0, 229, 1, 0)])

    def test_not_one_that_was_thrown_or_never_there(self):
        self.assertEqual(self.used(gun(229), {3: (229, 0, 0, 0)}), ([], []))
        self.assertEqual(self.used(EMPTY, None), ([], []))

    def test_not_over_the_next_power_up(self):
        bots._STATE["live_items"] = s = {"map": 1019, "extra": True}
        lf._live_items_tick()
        s["stim"], s["back"] = {ME: time.monotonic()}, {ME: 0.0}
        with mock.patch.object(lf, "_live_own_back", side_effect=AssertionError("over the Stimpack")):
            self.assertEqual(lf._live_backs(s, time.monotonic()), [])


class OnTheMinimap(Case):
    def lay(self, mark):
        bots._STATE["live_items"] = {"map": 1019, "extra": False, "mark": mark}
        self.sent.clear()
        lf._live_items_tick()
        return bots._STATE["live_items"]

    def test_one_icon_for_each_item_under_it(self):
        self.lay(False)
        self.assertEqual({m[:2] for m in self.sent}, {b"\xb1\x06"})
        s = self.lay(True)
        items = {struct.unpack_from("<I", m, 14)[0]: m for m in self.sent if m[:2] == b"\xb1\x06"}
        icons = {struct.unpack_from("<I", m, 15)[0]: m for m in self.sent if m[:2] == b"\xb1\x00"}
        self.assertEqual((len(items), len(icons)), (13, 13))
        for obj, mark in s["marks"].items():
            x, y, z = struct.unpack_from("<3h", icons[mark], 19)
            self.assertEqual(struct.unpack_from("<H", icons[mark], 2)[0], li.GUN_OF[s["objs"][obj][1]])
            ix, iy, iz = struct.unpack_from("<3h", items[obj], 18)
            self.assertEqual((x, z), (ix, iz))
            self.assertAlmostEqual(iy - y, li.MARK_DOWN_CM, delta=1)

    def test_the_icon_goes_with_the_item(self):
        s = self.lay(True)
        obj, mark = next(iter(s["marks"].items()))
        self.sent.clear()
        self.assertTrue(lf._live_item_pickup(ME, b"\xb3" + struct.pack("<I", obj)))
        lf._live_items_tick()
        self.assertIn(b"\xb8" + struct.pack("<IBI", mark, 0, 0), self.sent)
        self.assertNotIn(obj, s["marks"])

    def test_a_late_player_gets_them_too(self):
        self.lay(True)
        lf.matchstate.MATCH.players[10] = types.SimpleNamespace(entity=0x300, launch_id=b"late", account_id=10)
        lf._round_clock[b"late"] = 1.0
        self.mine.clear()
        lf._live_items_tick()
        self.assertEqual([m[:2] for m in self.mine].count(b"\xb1\x00"), 13)

    def test_the_other_icon(self):
        self.lay("item")
        got = [m for m in self.sent if m[:4] == b"\xb1\x06" + struct.pack("<H", li.MARK_ITEM)]
        self.assertEqual((len(got), {len(m) for m in got}), (13, {64}))


class SnowballLands(Case):
    def setUp(self):
        super().setUp()
        for name, v in (("_protected", lambda b: False), ("line_of_sight", lambda *a: self.seen),
                        ("shield_blocks", lambda *a: False)):
            self.patch(bots, name, v)
        self.seen = True
        self.bot = bots._STATE["bots"][BOT]

    def throw(self, moved=0.0, target=ME, kind="player"):
        bots._SNOW_FLYING.clear()
        victim = bots._PLAYERS[ME] if kind == "player" else bots._STATE["bots"][target]
        victim.update(hp=100.0, pos=[0.0, 0.0, 900.0])
        bots._snow_aimed(BOT, self.bot, kind, target, [0.0, 0.0, 900.0], 2, 10.0)
        out = []
        bots._snow_land(10.0, out, out.extend, None)
        self.assertEqual((victim["hp"], out), (100.0, []))                 # still in the air
        victim["pos"] = [moved, 0.0, 900.0]
        bots._snow_land(12.0, out, out.extend, None)
        self.assertEqual(bots._SNOW_FLYING, [])
        return 100.0 - victim["hp"], out

    def test_it_hurts_when_it_gets_there(self):
        hurt, out = self.throw()
        self.assertEqual(hurt, bots.gun_damage(bots.SNOWBALL_GUN, 2, 900.0))
        self.assertGreater(hurt, 0)
        self.assertIn(bots.change_hp(ME, 100.0 - hurt), out)

    def test_a_step_aside_or_a_wall(self):
        self.assertEqual(self.throw(moved=bots.SNOW_DODGE_CM + 10)[0], 0.0)
        self.seen = False
        self.assertEqual(self.throw()[0], 0.0)

    def test_the_other_side_s_bots(self):
        bots._STATE["bots"][THIRD] = {"hp": 100.0, "team": 1, "pos": [0.0, 0.0, 900.0], "name": "y"}
        self.assertGreater(self.throw(target=THIRD, kind="bot")[0], 0.0)

    def test_thrown_at_where_they_will_be(self):
        bot = {"pos": [0.0, 0.0, 0.0], "snow": {"was": (ME, 9.5, [0.0, 0.0, 900.0])}}
        got = bots._snow_lead(bot, ME, [150.0, 0.0, 900.0], 10.0)           # 3 m/s to the side
        self.assertAlmostEqual(got[0], 150.0 + 300.0 * (912.4 / bots.SNOWBALL_SPEED), delta=2.0)
        self.assertEqual(bots._snow_lead(bot, BOT, [150.0, 0.0, 900.0], 10.0), [150.0, 0.0, 900.0])
        self.assertEqual(bots._snow_lead(bot, ME, [900.0, 0.0, 900.0], 10.0), [900.0, 0.0, 900.0])    # a respawn


class SnowballGoal(Case):
    def reached(self, points, kills):
        bots._STATE["score"] = {0: kills, 1: 0}
        bots._STATS.clear()
        bots._STATS[("pid", 9)] = {"score": points, "kills": kills}
        return lf._score_reached(lf.SNOWBALL_MODE)

    def test_a_room_s_choice(self):
        room = {"mode": lf.SNOWBALL_MODE, "score": 50}
        self.assertEqual((lf.room_goal(lf.SNOWBALL_MODE, 50), lf._room_goal_asked(room)), (50, 50))
        self.settings["snowball_score_goal"] = True
        self.assertEqual((lf.room_goal(lf.SNOWBALL_MODE, 50), lf._room_goal_asked(room)), (5000, 5000))
        self.assertEqual(lf.room_goal(1, 50), 50)

    def test_points_end_it(self):
        bots._STATE["room_goal"] = 5000
        self.assertFalse(self.reached(5000, 20))                            # as it was: kills
        self.settings["snowball_score_goal"] = True
        self.assertFalse(self.reached(4990, 20))
        self.assertTrue(self.reached(5000, 20))


class ModeTutorial(Case):
    def test_it_says_where_the_tutorial_is(self):
        self.patch(lf, "_pug_room_locked", lambda s: None)
        said = lambda: b"".join(lf.room_mode_lines(self.me, "!mode tutorial")).replace(b"\0", b"").decode("latin1")  # noqa: E731
        self.assertIn("own game", said())
        self.assertNotIn("!tutorial", said())
        self.settings["tutorial_replay"] = True
        self.assertIn("!tutorial", said())


if __name__ == "__main__":
    unittest.main()
