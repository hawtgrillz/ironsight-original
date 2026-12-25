# SPDX-License-Identifier: AGPL-3.0-only
"""Bot behaviour (Oct 21): gaits that match the official players' states,
field of view, reaction time, range accuracy, turning to an attacker,
hunting enemies."""

import math
import os
import struct
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots  # noqa: E402

LINE = {"nodes": [[0, 0, i * 500] for i in range(10)],
        "edges": [[j for j in (i - 1, i + 1) if 0 <= j < 10] for i in range(10)]}


def make_bot(ent, team, pos, yaw=0):
    rec = bytearray(31)
    rec[0] = 0x02
    struct.pack_into("<I", rec, 1, ent)
    rec[6] = 0x10                     # a recorded pose byte that isn't "on foot"
    struct.pack_into("<3h", rec, 15, *pos)
    return {"id": struct.pack("<I", ent), "af": b"", "c3": None, "record": bytes(rec), "team": team,
            "pos": list(pos), "spawn": list(pos), "path": [], "yaw": yaw, "moving": False,
            "last": time.monotonic(), "hp": 100.0, "dead_until": 0.0, "block": b"", "ent_at": 0,
            "name": f"B{ent}"}


class BotCase(unittest.TestCase):
    def setUp(self):
        self.saved = {k: bots._STATE.get(k) for k in ("bots", "live_at", "ffa", "objective", "finished",
                                                      "paused", "modifier", "weapon_profile")}
        self.saved_players = dict(bots._PLAYERS)
        bots._STATE["bots"] = {}
        bots._PLAYERS.clear()
        bots._STATE["live_at"] = time.monotonic() - 1
        bots._STATE["ffa"] = False
        bots._STATE["objective"] = None
        bots._STATE["finished"] = False
        bots._STATE["paused"] = False
        bots._STATE["modifier"] = None
        bots._STATE["weapon_profile"] = "rifle"
        bots.set_nav(LINE)
        bots.set_walkgrid(None)
        # another test's respawns (player entity -> next one) would credit
        # this test's kills to someone else
        self.saved_renamed = dict(bots._RENAMED)
        bots._RENAMED.clear()

    def tearDown(self):
        bots._RENAMED.clear()
        bots._RENAMED.update(self.saved_renamed)
        bots._STATE.update(self.saved)
        bots._PLAYERS.clear()
        bots._PLAYERS.update(self.saved_players)
        bots.set_nav(None)


class Gait(BotCase):
    def state(self, b):
        bots._STATE["bots"] = {0x2001: b}
        out = bots.state_inner(1, b"\0\0\0\0")
        r = out[0][1:]
        return r[6], struct.unpack_from("<I", r, 7)[0], struct.unpack_from("<f", r, 11)[0]

    def test_states_carry_where_the_bot_looks(self):
        """Oct 27, a player: spectating a bot in Search and Destroy, the view
        always faced the same way. The long entry (kind | 0x20) carries the
        aim: f32 pitch, f32 yaw in degrees (official: u16 0x8007 = -179.96)."""
        b = make_bot(0x2001, 0, (0, 0, 0))
        b["target"], b["push"] = 0x9999, False         # aiming, standing: the yaw stays
        bots._STATE["bots"] = {0x2001: b}
        for u16, deg in ((0x8007, -179.96), (0x4000, 90.0), (0xC000, -90.0)):
            b["yaw"] = u16
            m = bots.state_inner(1, b"\0\0\0\0")[0]
            self.assertEqual(len(m), 44)                   # as the official 0x22 entries
            self.assertEqual(m[1] & 0x20, 0x20)
            self.assertEqual(struct.unpack_from("<H", m, 24)[0], u16)
            pitch, yaw, z = struct.unpack_from("<fff", m, 32)
            self.assertAlmostEqual(yaw, deg, places=2)
            self.assertEqual((pitch, z), (0.0, 0.0))

    def test_running_bot_uses_the_official_jog(self):
        b = make_bot(0x2001, 0, (0, 0, 0))
        b["path"] = [1]
        b["seen_t"] = time.monotonic()     # enemy seen just now: no sprint
        b["last"] = time.monotonic() - 0.1
        state_byte, flags, speed = self.state(b)
        self.assertEqual(state_byte, bots.STATE_BYTE)
        self.assertEqual(flags, bots.RUN_FLAGS)
        self.assertAlmostEqual(speed, bots.BOT_RUN_SPEED / 1000, places=3)
        # moved about 0.1 s worth of jogging
        self.assertAlmostEqual(b["pos"][2], bots.BOT_RUN_SPEED * 0.1, delta=15)

    def test_long_calm_route_sprints(self):
        b = make_bot(0x2001, 0, (0, 0, 0))
        b["path"] = list(range(1, 10))          # 4500 cm to go
        b["last"] = time.monotonic() - 0.1
        _, flags, speed = self.state(b)
        self.assertEqual(flags, bots.SPRINT_FLAGS)
        self.assertAlmostEqual(speed, bots.BOT_SPRINT_SPEED / 1000, places=3)

    def test_standing_bot(self):
        b = make_bot(0x2001, 0, (0, 0, 0))
        b["target"] = 5                          # fighting: stands, aiming (test_bot_aim)
        state_byte, flags, speed = self.state(b)
        self.assertEqual((state_byte, flags, speed), (bots.AIM_STATE_BYTE, 0, 0.0))


class Awareness(BotCase):
    def test_enemy_behind_is_not_seen_unless_close_or_shooting(self):
        b = make_bot(0x2001, 0, (0, 0, 0), yaw=0)          # facing +z
        bots._PLAYERS[0x4B1] = {"pos": [0, 0, -2000], "team": 1, "t": time.monotonic(), "hp": 100}
        now = time.monotonic()
        self.assertIsNone(bots._targets(b, now, 2500))
        bots._PLAYERS[0x4B1]["pos"] = [0, 0, 2000]          # in front
        self.assertEqual(bots._targets(b, now, 2500)[1], 0x4B1)
        bots._PLAYERS[0x4B1]["pos"] = [0, 0, -300]          # behind but very close
        self.assertEqual(bots._targets(b, now, 2500)[1], 0x4B1)
        bots._PLAYERS[0x4B1]["pos"] = [0, 0, -2000]         # behind, but it just shot the bot
        b["threat"] = (0x4B1, now)
        self.assertEqual(bots._targets(b, now, 2500)[1], 0x4B1)

    def test_turns_to_an_unseen_attacker(self):
        b = make_bot(0x2001, 0, (0, 0, 0), yaw=0)
        bots._STATE["bots"] = {0x2001: b}
        bots._PLAYERS[0x4B1] = {"pos": [5000, 0, 0], "team": 1, "t": time.monotonic(), "hp": 100}  # past RETURN_FIRE_RANGE
        b["threat"] = (0x4B1, time.monotonic())
        bots.combat_tick(lambda m: None, lambda m: None, lambda e: [])
        self.assertEqual(b["yaw"], 0xC000)                  # +x (game yaw: forward = (-sin, cos))


class Reaction(BotCase):
    def test_no_shot_before_the_reaction_time(self):
        b = make_bot(0x2001, 0, (0, 0, 0), yaw=0)
        bots._STATE["bots"] = {0x2001: b}
        bots._PLAYERS[0x4B1] = {"pos": [0, 0, 1000], "team": 1, "t": time.monotonic(), "hp": 100}
        shots = []
        bots.combat_tick(shots.extend, lambda m: None, lambda e: [])
        self.assertEqual(shots, [])                         # just saw the player
        self.assertGreater(b["next_shot"], time.monotonic() + 0.3)
        b["next_shot"] = 0                                  # reaction time over
        bots.combat_tick(shots.extend, lambda m: None, lambda e: [])
        self.assertEqual(len(shots), 1)
        self.assertEqual(shots[0][0], 0xF1)

    def test_a_sniper_scopes_in_before_its_first_shot(self):
        """Oct 27, a player's report: the scope-in time comes on top of the reaction."""
        sniper = next(g for g in range(1, 400) if bots.gun_kind(g) == "sniper")
        b = make_bot(0x2001, 0, (0, 0, 0), yaw=0)
        b["gun"] = sniper
        bots._STATE["bots"] = {0x2001: b}
        bots._PLAYERS[0x4B1] = {"pos": [0, 0, 1000], "team": 1, "t": time.monotonic(), "hp": 100}
        shots = []
        t0 = time.monotonic()
        bots.combat_tick(shots.extend, lambda m: None, lambda e: [])
        self.assertEqual(shots, [])
        low = bots._combat_diff(bots.bot_profile(b))["reaction"][0] + bots.WEAPON_PROFILES["sniper"]["scope"][0]
        self.assertGreaterEqual(b["next_shot"], t0 + low)
        rifle = make_bot(0x2002, 0, (0, 0, 0), yaw=0)            # a rifle bot: the reaction only
        bots._STATE["bots"] = {0x2002: rifle}
        bots.combat_tick(shots.extend, lambda m: None, lambda e: [])
        self.assertLess(rifle["next_shot"], time.monotonic() + bots._combat_diff()["reaction"][1] + 0.05)

    def test_aiming_at_someone_ends_spawn_protection(self):
        """Oct 28, a player's report: a
        bot just respawned stayed unhittable while it ran at you, until it
        fired. Aiming ends it, as for a player."""
        b = make_bot(0x2001, 0, (0, 0, 0), yaw=0)
        b["protected_until"] = time.monotonic() + 3
        bots._STATE["bots"] = {0x2001: b}
        tcp = []
        bots.combat_tick(lambda m: None, tcp.extend, lambda e: [])
        self.assertTrue(bots._protected(b))                 # nobody in sight: still protected
        bots._PLAYERS[0x4B1] = {"pos": [0, 0, 1000], "team": 1, "t": time.monotonic(), "hp": 100}
        bots.combat_tick(lambda m: None, tcp.extend, lambda e: [])
        self.assertFalse(bots._protected(b))
        self.assertIn(b"\xba" + struct.pack("<II", 0x2001, 0), tcp)

    def test_far_targets_are_harder_to_hit(self):
        self.assertGreater(bots.range_factor(300, 2500), bots.range_factor(2400, 2500))
        self.assertGreaterEqual(bots.range_factor(2500, 2500), 0.4)
        self.assertLessEqual(bots.range_factor(0, 2500), 1.3)

    def test_no_testing_override(self):
        self.assertIsNone(bots.TEST_HIT_CHANCE)


class Hunting(BotCase):
    def test_routes_head_for_enemies(self):
        b = make_bot(0x2001, 0, (0, 0, 0))
        bots._STATE["bots"] = {0x2001: b}
        bots._PLAYERS[0x4B1] = {"pos": [0, 0, 4500], "team": 1, "t": time.monotonic(), "hp": 100}
        with mock.patch("random.random", return_value=0.0):
            b["last"] = time.monotonic()
            bots._advance(b, time.monotonic())
        self.assertEqual(b["path"][-1], 9)                  # the node by the enemy

    def test_chases_the_last_seen_position(self):
        b = make_bot(0x2001, 0, (0, 0, 0))
        b["last_seen"] = ([0, 0, 2000], time.monotonic())
        with mock.patch("random.random", return_value=0.99):
            bots._advance(b, time.monotonic())
        self.assertEqual(b["path"][-1], 4)


if __name__ == "__main__":
    unittest.main()


class BotTrigger(unittest.TestCase):
    """A bot's burst comes with the official trigger and stance messages."""

    def test_press_release_idle(self):
        from sightline_dev import bots
        saved = dict(bots.EXTRAS)
        bots.set_extras({"extra_trigger": True})
        self.addCleanup(bots.EXTRAS.update, saved)
        bot, out = {}, []
        bots._trigger(0x2001, bot, True, 10.0, out)
        self.assertEqual(out, [b"\xf3" + struct.pack("<IBB", 0x2001, 3, 0),
                               b"\xf0" + struct.pack("<IBI", 0x2001, 1, 0)])
        out.clear()
        bots._trigger(0x2001, bot, True, 10.1, out)        # held: nothing new
        self.assertEqual(out, [])
        bot["release_at"] = 10.2
        bots._trigger_tick(0x2001, bot, 10.25, out)
        self.assertEqual(out, [b"\xf0" + struct.pack("<IBI", 0x2001, 0, 0)])
        out.clear()
        bots._trigger_tick(0x2001, bot, 10.3, out)
        self.assertEqual(out, [])
        bots._trigger_tick(0x2001, bot, 10.25 + bots.IDLE_AFTER, out)
        self.assertEqual(out, [b"\xf3" + struct.pack("<IBB", 0x2001, 0x48, 0)])


class LowLevelPlayerBots(unittest.TestCase):
    """Default bots aim like a lower-level real player (official replays)."""

    def test_real_gun_damage_and_parts(self):
        from sightline_dev import bots
        diff = dict(bots.DIFFICULTY[None], damage=12.0)
        seen = {}
        for _ in range(3000):
            dmg, part = bots._bot_hit(diff, 500.0)
            seen.setdefault(part, dmg)
        self.assertAlmostEqual(seen[2], 33.0)            # AK-12 chest, close
        self.assertGreater(seen[0], 50.0)                # head x1.6
        share_head = sum(1 for _ in range(4000) if bots._bot_hit(diff, 500.0)[1] == 0) / 4000
        self.assertLess(abs(share_head - bots.HEADSHOT_SHARE), 0.03)


class KillKinds(unittest.TestCase):
    """Official kill kinds (decoded from 28,165 official kills)."""

    def test_multi_revenge_and_streak_stop(self):
        from sightline_dev import bots
        bots._STREAKS.clear()
        A, B, C = 0x71001, 0x71002, 0x71003
        t = 1000.0
        self.assertEqual(bots.kill_kind(B, A, 1, t), 0x01)          # a kill
        self.assertEqual(bots.kill_kind(C, A, 1, t + 2), 0x03)      # double kill
        self.assertEqual(bots.kill_kind(B, A, 1, t + 3), 0x04)      # triple kill
        self.assertEqual(bots.kill_kind(A, B, 1, t + 20), 0x0E)     # A was on 3: streak stopped
        self.assertEqual(bots.kill_kind(B, A, 1, t + 40), 0x0A)     # revenge
        self.assertEqual(bots.kill_kind(C, A, 220, t + 60), 0x01)   # frag grenade: a plain kill
        self.assertEqual(bots.kill_kind(B, A, 9119, t + 80, drone=True), 0x0B)   # a drone's kill
        self.assertEqual(bots.kill_kind(C, A, 1, t + 100, killer_hp=7.0), 0x07)  # close call
        self.assertEqual(bots.kill_kind(B, A, 1, t + 120, king=True), 0x0D)      # king slayer
        bots._STREAKS.clear()

    def test_overrides_in_the_game_scripts_order(self):
        """reward_trigger.lua kill_character: shutdown 5+ / 4, then king
        slayer, then shutdown 3, then revenge, over combos and drone kills."""
        from sightline_dev import bots
        bots._STREAKS.clear()
        A, B = 0x71001, 0x71002
        bots._STREAKS[bots._stat_key(B)] = {"streak": 3, "chain": 0, "last": -1e9, "killed_by": None}
        self.assertEqual(bots.kill_kind(B, A, 1, 1000.0, king=True), 0x0D)
        bots._STREAKS[bots._stat_key(B)] = {"streak": 4, "chain": 0, "last": -1e9, "killed_by": None}
        self.assertEqual(bots.kill_kind(B, A, 1, 1001.0, king=True), 0x0F)
        bots._STREAKS.clear()
        bots.kill_kind(B, A, 1, 2000.0)
        self.assertEqual(bots.kill_kind(B, A, 1, 2001.0, drone=True), 0x03)   # a combo over the drone kind
        bots._STREAKS.clear()

    def test_the_chain_goes_on_after_a_penta_kill(self):
        """Oct 28, a player: a report
        (official: 0x08 for the sixth, 0x09 for the seventh)."""
        from sightline_dev import bots
        bots._STREAKS.clear()
        A = 0x71001
        got = [bots.kill_kind(0x72000 + i, A, 1, 1000.0 + i) for i in range(8)]
        self.assertEqual(got, [0x01, 0x03, 0x04, 0x05, 0x06, 0x08, 0x09, 0x02])
        bots._STREAKS.clear()
        self.assertEqual([bots.kill_kind(0x72000 + i, A, 1, 1000.0 + i) for i in range(10)][-1], 0x14)
        bots._STREAKS.clear()


class SpawnProtection(unittest.TestCase):
    def test_firing_ends_protection(self):
        from sightline_dev import bots
        bots._PLAYERS[0x5101] = {"protected_until": time.monotonic() + 3}
        self.addCleanup(bots._PLAYERS.pop, 0x5101, None)
        self.assertEqual(bots.end_protection(0x5101), [b"\xba" + struct.pack("<II", 0x5101, 0)])
        self.assertFalse(bots._protected(bots._PLAYERS[0x5101]))
        self.assertEqual(bots.end_protection(0x5101), [])          # once


class StandStillAtTheEnd(unittest.TestCase):
    def test_no_moves_once_finished(self):
        from sightline_dev import bots
        import time
        saved = (dict(bots._NAV), bots._STATE.get("finished"), bots._STATE.get("live_at"))
        try:
            bots.set_nav({"nodes": [[0, 0, 0], [500, 0, 0]], "edges": [[1], [0]]})
            bots._STATE["live_at"] = 0.0
            bots._STATE["finished"] = True
            bot = {"pos": [0, 0, 0], "path": [1], "last": time.monotonic() - 0.3, "yaw": 0, "moving": True}
            bots._advance(bot, time.monotonic())
            self.assertFalse(bot["moving"])
            self.assertEqual(bot["pos"], [0, 0, 0])
        finally:
            bots._NAV.clear(); bots._NAV.update(saved[0])
            bots._STATE["finished"] = saved[1]; bots._STATE["live_at"] = saved[2]

    def test_no_moves_between_rounds(self):
        """Oct 29 (a player): in Search and Destroy the bots walked on under the
        round's result and set off before the next round let players move."""
        from sightline_dev import bots
        import time
        saved = (dict(bots._NAV), bots._STATE.get("finished"), bots._STATE.get("live_at"), bots._STATE.get("paused"))
        try:
            bots.set_nav({"nodes": [[0, 0, 0], [500, 0, 0]], "edges": [[1], [0]]})
            bots._STATE["live_at"] = 0.0
            bots._STATE["finished"] = False
            bots._STATE["paused"] = True
            bot = {"pos": [0, 0, 0], "path": [1], "last": time.monotonic() - 0.3, "yaw": 0, "moving": True}
            bots._advance(bot, time.monotonic())
            self.assertFalse(bot["moving"])
            self.assertEqual(bot["pos"], [0, 0, 0])
            bots._STATE["paused"] = False               # the round goes live
            bot["last"] = time.monotonic() - 0.3
            bots._advance(bot, time.monotonic())
            self.assertNotEqual(bot["pos"], [0, 0, 0])
        finally:
            bots._NAV.clear(); bots._NAV.update(saved[0])
            bots._STATE["finished"] = saved[1]; bots._STATE["live_at"] = saved[2]; bots._STATE["paused"] = saved[3]


class LetGoAtTheEnd(BotCase):
    """Oct 27 (the owner): bots kept shooting through the end screen; the match's
    end stopped combat_tick with a burst's trigger still held."""

    def test_trigger_released_once_finished(self):
        saved = dict(bots.EXTRAS)
        bots.set_extras({"extra_trigger": True})
        self.addCleanup(bots.EXTRAS.update, saved)
        firing = make_bot(0x3001, 0, (0, 0, 0))
        idle = make_bot(0x3002, 0, (0, 0, 500))
        bots._trigger(0x3001, firing, True, time.monotonic(), [])
        firing.update(target=0x4001, push=True, moving=True)
        bots._STATE["bots"] = {0x3001: firing, 0x3002: idle}
        bots._STATE["finished"] = True
        tcp = []
        bots.combat_tick(lambda m: None, tcp.extend, lambda e: [])
        self.assertIn(b"\xf0" + struct.pack("<IBI", 0x3001, 0, 0), tcp)
        self.assertFalse(firing["trigger"])
        self.assertIsNone(firing["target"])
        self.assertFalse(firing["moving"])
        tcp.clear()
        bots.combat_tick(lambda m: None, tcp.extend, lambda e: [])
        self.assertEqual(tcp, [])                       # nothing more until it goes idle
        tcp.extend(bots.stand_down())
        self.assertFalse(any(m[:1] == b"\xf0" for m in tcp))

    def test_paused_round_lets_go_too(self):
        saved = dict(bots.EXTRAS)
        bots.set_extras({"extra_trigger": True})
        self.addCleanup(bots.EXTRAS.update, saved)
        firing = make_bot(0x3003, 1, (0, 0, 0))
        bots._trigger(0x3003, firing, True, time.monotonic(), [])
        bots._STATE["bots"] = {0x3003: firing}
        bots._STATE["paused"] = True
        tcp = []
        bots.combat_tick(lambda m: None, tcp.extend, lambda e: [])
        self.assertIn(b"\xf0" + struct.pack("<IBI", 0x3003, 0, 0), tcp)


class AimAndCover(BotCase):
    """Oct 27 (the owner): bots aimed level whatever the height of their target,
    and hit a player's legs and chest behind waist-high cover."""

    class HeadOnly:
        def clear(self, src, dst, *skips):
            return dst[1] >= 139.0           # only lines to 140 cm get past the wall

    def test_pitch_follows_the_target(self):
        self.assertAlmostEqual(bots._pitch_to([0, 0, 0], [0, 0, 1000]), math.degrees(math.atan2(-30, 1000)), 3)
        up = bots._pitch_to([0, 0, 0], [0, 500, 1000])
        self.assertGreater(up, 20.0)
        self.assertLess(bots._pitch_to([0, 500, 0], [0, 0, 1000]), -20.0)

    def test_hits_land_on_what_shows(self):
        bots._STATE["sight3d"] = self.HeadOnly()
        self.addCleanup(bots._STATE.pop, "sight3d", None)
        exposed = bots.exposed_parts([0, 0, 0], [0, 0, 1000])
        self.assertEqual(exposed, frozenset((0, 1)))
        diff = bots._combat_diff()
        for _ in range(200):
            _dmg, part = bots._bot_hit(diff, 1000.0, None, exposed)
            self.assertIn(part, (0, 1))
        bots._STATE.pop("sight3d", None)
        self.assertEqual(bots.exposed_parts([0, 0, 0], [0, 0, 1000]), bots.ALL_PARTS)

    def test_a_head_hit_is_aimed_at_the_head(self):
        shot = bots._fire(0x5001, [0, 0, 0], [0, 0, 1000], bots.PART_AIM_HEIGHT[0])
        self.assertEqual(struct.unpack_from("<3h", shot, 11)[1], 155)


class PlacedDroneTargets(BotCase):
    """Nov 8, a player's report"""

    class Clear:
        def clear(self, *a):
            return True

    def setUp(self):
        super().setUp()
        from sightline_dev import drones
        self.drones = drones
        bots._STATE["sight3d"] = self.Clear()
        self.addCleanup(bots._STATE.pop, "sight3d", None)
        saved_obj = dict(drones._OBJ)
        self.addCleanup(lambda: (drones._OBJ.clear(), drones._OBJ.update(saved_obj)))
        drones._OBJ.clear()
        for k in ("shoot_drones", "drone_shot_hook", "evade_drones"):
            self.addCleanup(bots._STATE.__setitem__, k, bots._STATE.get(k))
        bots._STATE["shoot_drones"] = True
        bots._STATE["evade_drones"] = False
        self.calls = []
        bots._STATE["drone_shot_hook"] = lambda *a: (self.calls.append(a), [])[1]
        self.bot = make_bot(0x6001, 0, (0, 0, 500))
        bots._STATE["bots"] = {0x6001: self.bot}
        bots._PLAYERS[0x7001] = {"pos": [0, 0, -9000], "team": 1, "hp": 100, "t": time.monotonic()}
        bots._PLAYERS[0x7002] = {"pos": [0, 0, -9000], "team": 0, "hp": 100, "t": time.monotonic()}

    def placed(self, owner, z, obj=0x9001, kind=15, placed=True):
        self.drones._OBJ[obj] = {"owner": owner, "drone": kind, "called": True, "placed": placed,
                                 "hp": 800.0, "last12": struct.pack("<3h3h", 0, 0, z, 0, 0, 0)}

    def test_an_enemy_laws_in_sight_is_the_target(self):
        self.placed(0x7001, 1500)
        now = time.monotonic()
        self.assertEqual(bots._targets(self.bot, now, 5000.0), ("drone", 0x9001, [0.0, 0.0, 1500.0]))

    def test_people_first_and_only_enemy_placed_drones(self):
        now = time.monotonic()
        self.placed(0x7002, 1500)                          # a teammate's
        self.assertIsNone(bots._targets(self.bot, now, 5000.0))
        self.drones._OBJ.clear()
        self.placed(0x7001, 1500, placed=False)            # still in its owner's hands
        self.assertIsNone(bots._targets(self.bot, now, 5000.0))
        self.drones._OBJ.clear()
        self.placed(0x7001, 1500, kind=11)                 # a Hellbird: flying, not placed
        self.assertIsNone(bots._targets(self.bot, now, 5000.0))
        self.drones._OBJ.clear()
        self.placed(0x7001, 1500)
        bots._PLAYERS[0x7001]["pos"] = [0, 0, 1200]        # an enemy player in sight, nearer
        self.assertEqual(bots._targets(self.bot, now, 5000.0)[0], "player")
        # Nov 9, a player: the drone first when it is the nearer one
        bots._PLAYERS[0x7001]["pos"] = [0, 0, 2000]
        self.assertEqual(bots._targets(self.bot, now, 5000.0)[0], "drone")
        bots._STATE["drone_first"] = False
        self.addCleanup(bots._STATE.pop, "drone_first", None)
        self.assertEqual(bots._targets(self.bot, now, 5000.0)[0], "player")
        bots._STATE["drone_first"] = True
        bots._STATE["shoot_drones"] = False
        bots._PLAYERS[0x7001]["pos"] = [0, 0, -9000]
        self.assertIsNone(bots._targets(self.bot, now, 5000.0))

    def test_the_bot_fires_at_it(self):
        import random
        self.placed(0x7001, 1500)
        random.seed(3)
        tcp_all = []
        t0 = time.monotonic()
        for i in range(400):
            self.bot["next_shot"] = 0.0
            with mock.patch.object(bots.time, "monotonic", return_value=t0 + i * 0.2):
                bots.combat_tick(lambda m: None, tcp_all.extend, lambda e: [])
            if self.calls:
                break
        self.assertTrue(self.calls)
        shooter, obj, gun, src = self.calls[0]
        self.assertEqual((shooter, obj), (0x6001, 0x9001))
        self.assertEqual(src, [0, 0, 500])

    def test_noticed_behind_it_and_hunted_when_nobody_is_left(self):
        # Nov 10, a player's report
        now = time.monotonic()
        self.bot["yaw"] = 0x8000                           # facing away from it
        self.placed(0x7001, 2000)                          # 15 m behind
        bots._STATE["hunt_drones"] = True
        self.addCleanup(bots._STATE.pop, "hunt_drones", None)
        self.assertEqual(bots._targets(self.bot, now, 5000.0)[0], "drone")
        bots._STATE["hunt_drones"] = False
        self.assertIsNone(bots._targets(self.bot, now, 5000.0))
        bots._STATE["hunt_drones"] = True
        bots._PLAYERS[0x7001]["dead"] = True               # the only enemy is dead
        self.assertEqual(bots._enemy_position(self.bot), [0.0, 0.0, 2000.0])
        bots._PLAYERS[0x7001]["dead"] = False
        self.assertEqual(bots._enemy_position(self.bot), [0, 0, -9000])

    def test_shot_by_a_hydra_it_fights_back_first(self):
        # Nov 10, a player's report
        now = time.monotonic()
        self.placed(0x7001, 2500, kind=35)                 # a Hydra, 20 m off
        bots._PLAYERS[0x7001]["pos"] = [0, 0, 1200]        # its owner in sight, nearer
        self.assertEqual(bots._targets(self.bot, now, 5000.0)[0], "player")
        self.bot["drone_hit"] = (0x9001, now - 0.5)        # the Hydra just shot it
        self.assertEqual(bots._targets(self.bot, now, 5000.0), ("drone", 0x9001, [0.0, 0.0, 2500.0]))
        bots._STATE["evade_drones"] = True
        self.assertIsNone(bots._drone_threat(self.bot, now))     # no hiding from it
        self.assertFalse(bots._evade_drone(self.bot, now))
        later = now + bots.DRONE_FIGHT_SECONDS + 0.1        # not shot again since: the nearer player
        bots._PLAYERS[0x7001]["t"] = later
        self.assertEqual(bots._targets(self.bot, later, 5000.0)[0], "player")

    def test_an_enemy_metal_reaper_is_fought_not_hidden_from(self):
        # Nov 10, a player's report
        now = time.monotonic()
        self.placed(0x7001, 2500, kind=14, placed=False)   # walking, never "placed"
        self.assertEqual(bots._targets(self.bot, now, 5000.0), ("drone", 0x9001, [0.0, 0.0, 2500.0]))
        self.assertEqual(bots._drone_aim_height(0x9001), bots.WALKER_AIM_HEIGHT)
        bots._STATE["evade_drones"] = True
        self.assertIsNone(bots._drone_threat(self.bot, now))     # in sight, no hiding from it
        self.assertFalse(bots._drone_still_near(self.bot))
        self.bot["drone_hit"] = (0x9001, now - 0.2)               # it hit the bot: fight back
        self.assertEqual(bots._placed_attacker(self.bot, now)[1], 0x9001)
        self.bot["hp"] = bots.DRONE_FIGHT_HP - 1                  # hurt: off to cover
        self.assertIsNotNone(bots._drone_threat(self.bot, now))
        self.bot["hp"] = 100.0
        self.bot.pop("drone_hit")
        bots._STATE["fight_walkers"] = False                       # the old way: hide, don't shoot
        self.addCleanup(bots._STATE.pop, "fight_walkers", None)
        self.assertIsNone(bots._targets(self.bot, now, 5000.0))
        self.assertIsNotNone(bots._drone_threat(self.bot, now))

    def test_an_enemy_observer_in_the_air_is_shot(self):
        # Nov 10, a player's report
        now = time.monotonic()
        self.placed(0x7001, 2000, kind=7, placed=False)    # flying, 20 m off
        self.assertEqual(bots._targets(self.bot, now, 5000.0), ("drone", 0x9001, [0.0, 0.0, 2000.0]))
        self.assertEqual(bots._drone_aim_height(0x9001), bots.AIR_AIM_HEIGHT)
        bots._STATE["shoot_observers"] = False
        self.addCleanup(bots._STATE.pop, "shoot_observers", None)
        self.assertIsNone(bots._targets(self.bot, now, 5000.0))

    def test_hurt_or_out_of_sight_it_still_hides(self):
        now = time.monotonic()
        self.placed(0x7001, 2500, kind=35)
        self.bot["drone_hit"] = (0x9001, now - 0.2)
        self.bot["hp"] = bots.DRONE_FIGHT_HP - 1
        self.assertIsNone(bots._placed_attacker(self.bot, now))
        self.assertIsNotNone(bots._drone_threat(self.bot, now))
        self.bot["hp"] = 100.0

        class Blocked:
            def clear(self, *a):
                return False
        bots._STATE["sight3d"] = Blocked()
        self.assertIsNone(bots._placed_attacker(self.bot, now))
        self.assertIsNotNone(bots._drone_threat(self.bot, now))

    def test_fight_back_setting_and_flying_drones(self):
        now = time.monotonic()
        self.placed(0x7001, 2500, kind=11)                 # a Hellbird: not placed, still hidden from
        self.bot["drone_hit"] = (0x9001, now - 0.2)
        self.assertIsNone(bots._placed_attacker(self.bot, now))
        self.drones._OBJ.clear()
        self.placed(0x7001, 2500, kind=35)
        bots._STATE["fight_placed_drones"] = False
        self.addCleanup(bots._STATE.pop, "fight_placed_drones", None)
        self.assertIsNone(bots._placed_attacker(self.bot, now))
        bots._STATE["fight_placed_drones"] = True
        self.assertIsNotNone(bots._placed_attacker(self.bot, now))

    def test_bot_shot_takes_hp_and_downs_it(self):
        self.placed(0x7001, 1500)
        downs = []
        on_down = lambda *a: (downs.append(a), [b"cd"])[1]
        out = self.drones.bot_shot(0x6001, 0x9001, 1, (0, 0, 500), lambda w, d, k: 500.0, on_down)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0][0], 0x97)
        self.assertAlmostEqual(struct.unpack_from("<f", out[0], 29)[0], 300.0)
        out = self.drones.bot_shot(0x6001, 0x9001, 1, (0, 0, 500), lambda w, d, k: 500.0, on_down)
        self.assertTrue(self.drones._OBJ[0x9001]["destroyed"])
        self.assertIn(b"cd", out)
        self.assertTrue(any(m[:2] == b"\x99\x01" for m in out))
        self.assertEqual(downs, [(0x6001, 15, 1, None)])
        self.assertEqual(self.drones.bot_shot(0x6001, 0x9001, 1, (0, 0, 500), lambda w, d, k: 1.0), [])


class DroneEvasion(BotCase):
    """Nov 7, a player: in Secure Point the bots stood on the point while
    an enemy Hellbird or Blade drone killed them. A bot that sees an enemy
    attack drone close by (or was just hit by one) hides where it can't see
    it, then looks again."""

    class WallAt900:
        def clear(self, src, dst, *skips):
            return (src[2] < 900.0) == (dst[2] < 900.0)

    def setUp(self):
        super().setUp()
        from sightline_dev import drones
        self.drones = drones
        bots._STATE["sight3d"] = self.WallAt900()
        self.addCleanup(bots._STATE.pop, "sight3d", None)
        saved_obj = dict(drones._OBJ)
        self.addCleanup(lambda: (drones._OBJ.clear(), drones._OBJ.update(saved_obj)))
        drones._OBJ.clear()
        bots._STATE["evade_drones"] = True
        self.addCleanup(bots._STATE.pop, "evade_drones", None)
        bots._STATE["drone_alert"] = False                 # seen within 35 m only (the alert: DroneAlert)
        self.addCleanup(bots._STATE.pop, "drone_alert", None)
        self.bot = make_bot(0x6001, 0, (0, 0, 500))
        bots._STATE["bots"] = {0x6001: self.bot}
        bots._PLAYERS[0x7001] = {"pos": [0, 0, -4000], "team": 1, "hp": 100, "t": time.monotonic()}
        bots._PLAYERS[0x7002] = {"pos": [0, 0, -4000], "team": 0, "hp": 100, "t": time.monotonic()}

    def drone(self, owner, z, obj=0x9001, kind=11, y=800, fired=True):
        self.drones._OBJ[obj] = {"owner": owner, "drone": kind, "called": True,
                                 "last12": struct.pack("<3h3h", 0, y, z, 0, 0, 0)}
        if fired:
            self.drones._OBJ[obj]["fired_at"] = 0.0         # it has shot (bots.ZEUS_WAITS_FOR_FIRE)

    def test_the_zeus_high_above_too(self):
        # Nov 8, a player: a report (drone_info gives it no attack flag)
        now = time.monotonic()
        self.drone(0x7001, -1000, kind=12, y=8000)       # 80 m up, 15 m off along the ground
        self.assertTrue(bots._evade_drone(self.bot, now))
        self.assertEqual(self.bot["path"][-1], 2)
        self.assertTrue(bots._drone_still_near(self.bot))
        self.drones._OBJ.clear()
        bot2 = make_bot(0x6002, 0, (0, 0, 500))
        bots._STATE["bots"][0x6002] = bot2
        self.drone(0x7001, -6000, kind=12, y=8000)       # 65 m off along the ground
        self.assertFalse(bots._evade_drone(bot2, now))
        self.drones._OBJ.clear()
        self.drone(0x7001, -1000, kind=11, y=8000)       # a Hellbird that high: straight-line range
        self.assertFalse(bots._evade_drone(bot2, now + 1))

    def test_an_enemy_drone_in_sight_sends_the_bot_behind_the_wall(self):
        self.drone(0x7001, -1000)
        now = time.monotonic()
        self.assertTrue(bots._evade_drone(self.bot, now))
        self.assertEqual(self.bot["path"][-1], 2)          # z = 1000, out of the drone's sight
        self.assertGreater(self.bot["cover_until"], now + 2.0)
        tcp = []
        bots.combat_tick(lambda m: None, tcp.extend, lambda e: [])
        self.assertIsNone(self.bot.get("target"))

    def test_own_side_far_off_unseen_or_harmless_drones_are_left_alone(self):
        now = time.monotonic()
        self.drone(0x7002, -1000)                          # a teammate's
        self.assertFalse(bots._evade_drone(self.bot, now))
        self.drones._OBJ.clear()
        self.drone(0x7001, -6000)                          # 60 m off
        self.assertFalse(bots._evade_drone(self.bot, now + 1))
        self.drones._OBJ.clear()
        self.drone(0x7001, 2000)                           # behind the wall
        self.assertFalse(bots._evade_drone(self.bot, now + 2))
        self.drones._OBJ.clear()
        self.drone(0x7001, -1000, kind=3)                  # a UAV (no attack)
        self.assertFalse(bots._evade_drone(self.bot, now + 3))

    def test_an_escort_at_its_owners_side_is_fought(self):
        """"bots_fight_escorts": nobody runs from a player because an Escort flies beside them."""
        self.addCleanup(bots._STATE.pop, "fight_escorts", None)
        p = mock.patch.dict(bots._STATE, {"shoot_escorts": False})      # (on: hit by it, a healthy bot shoots back anyway)
        p.start()
        self.addCleanup(p.stop)
        now = time.monotonic()
        for kind in (13, 26):
            for on in (False, True):
                bots._STATE["fight_escorts"] = on
                bot = bots._STATE["bots"][0x6001] = make_bot(0x6001, 0, (0, 0, 500))
                self.drone(0x7001, -1000, kind=kind)
                seen = kind == 13 and not on                     # (26, its operation twin, is no attack drone in drone_info)
                self.assertIs(bots._evade_drone(bot, now), seen)
                self.assertIs(bots._drone_still_near(bot), seen)
                bot = bots._STATE["bots"][0x6001] = make_bot(0x6001, 0, (0, 0, 500))
                bot["drone_hit"] = (0x9001, now)                 # it has shot the bot
                self.assertIs(bots._evade_drone(bot, now), not on)
        self.drone(0x7001, -1000, kind=11)                       # a Hellbird: as before
        self.assertTrue(bots._evade_drone(bot, now + 1))

    def test_hit_by_a_drone_far_away_it_hides_from_the_drone(self):
        self.drone(0x7001, -6000)
        now = time.monotonic()
        self.bot["drone_hit"] = (0x9001, now)
        self.assertTrue(bots._evade_drone(self.bot, now))
        self.assertEqual(self.bot["path"][-1], 2)

    def test_back_out_as_soon_as_the_drone_is_gone(self):
        # Nov 7, a player's report
        self.drone(0x7001, -1000)
        now = time.monotonic()
        self.assertTrue(bots._evade_drone(self.bot, now))
        bots._drone_cover_over(self.bot, now + 1.0)
        self.assertGreater(self.bot["cover_until"], now + 1.0)      # still up: stays hidden
        self.drones._OBJ[0x9001]["destroyed"] = True                 # shot down
        bots._drone_cover_over(self.bot, now + 2.0)
        self.assertLessEqual(self.bot["cover_until"], now + 2.0)
        self.assertEqual(self.bot["path"], [])

    def test_it_can_be_switched_off(self):
        bots._STATE["evade_drones"] = False
        self.drone(0x7001, -1000)
        self.assertFalse(bots._evade_drone(self.bot, time.monotonic()))


class DroneAlert(DroneEvasion):
    """Nov 9, a player: bots fighting someone never noticed
    an enemy Blade, Hellbird or Zeus. Those three alert every enemy bot in a
    wide range, seen or not."""

    # the same scene; DroneEvasion's own tests are about the seen-only way
    test_the_zeus_high_above_too = None
    test_an_enemy_drone_in_sight_sends_the_bot_behind_the_wall = None
    test_own_side_far_off_unseen_or_harmless_drones_are_left_alone = None
    test_hit_by_a_drone_far_away_it_hides_from_the_drone = None
    test_back_out_as_soon_as_the_drone_is_gone = None
    test_it_can_be_switched_off = None

    def setUp(self):
        super().setUp()
        bots._STATE["drone_alert"] = True

    def test_an_unseen_hellbird_further_off_sends_the_bot_to_cover(self):
        self.drone(0x7001, 2000)                             # behind the wall: it can't see it
        now = time.monotonic()
        self.assertTrue(bots._evade_drone(self.bot, now))
        self.assertTrue(bots._drone_still_near(self.bot))
        bot2 = make_bot(0x6002, 0, (0, 0, 500))
        bots._STATE["bots"][0x6002] = bot2
        self.drones._OBJ.clear()
        self.drone(0x7001, -6000, kind=8)                    # a Blade 65 m off, in sight
        self.assertFalse(bots._evade_drone(bot2, now))       # out of its 60 m
        self.drones._OBJ.clear()
        self.drone(0x7001, -5000, kind=8)                    # 55 m
        self.assertTrue(bots._evade_drone(bot2, now + 1))

    def test_the_zeus_sends_it_under_a_roof(self):
        self.drone(0x7001, -6000, kind=12, y=8000)           # 65 m off along the ground
        self.assertEqual(bots._drone_threat(self.bot, time.monotonic()), [0, 0 + bots.DRONE_ABOVE, 500])

    def test_a_zeus_that_hasnt_fired_yet_is_left_alone(self):
        # Nov 15, a player's report
        self.drone(0x7001, -6000, kind=12, y=8000, fired=False)
        self.assertIsNone(bots._drone_threat(self.bot, time.monotonic()))
        self.drones._OBJ[0x9001]["fired_at"] = time.monotonic()           # its first shell
        self.assertEqual(bots._drone_threat(self.bot, time.monotonic()), [0, 0 + bots.DRONE_ABOVE, 500])
        self.drone(0x7001, -6000, kind=12, y=8000, fired=False)
        bots._STATE["zeus_waits_for_fire"] = False                         # the old way: from its call
        self.addCleanup(bots._STATE.pop, "zeus_waits_for_fire", None)
        self.assertIsNotNone(bots._drone_threat(self.bot, time.monotonic()))
        self.drone(0x7001, -6000, kind=11, fired=False)                    # a Hellbird: as before
        bots._STATE["zeus_waits_for_fire"] = True
        self.assertIsNotNone(bots._drone_threat(self.bot, time.monotonic()))

    def test_other_attack_drones_still_need_to_be_seen(self):
        self.drone(0x7001, 2000, kind=31)                    # a Rocketbird behind the wall
        self.assertFalse(bots._evade_drone(self.bot, time.monotonic()))


class DroneSplashCover(DroneAlert):
    """Nov 10, a player's report: cover from a drone is a spot no shell it could fire lands near."""

    test_an_unseen_hellbird_further_off_sends_the_bot_to_cover = None
    test_the_zeus_sends_it_under_a_roof = None
    test_other_attack_drones_still_need_to_be_seen = None

    class WallAndRoom:
        """A wall at z 900, and a roofed room from z 1900 to 2600 (walls
        all round, up to 3 m)."""
        @staticmethod
        def inside(p):
            return 1900.0 <= p[2] <= 2600.0 and p[1] < 300.0

        def clear(self, src, dst, *skips):
            if (src[2] < 900.0) != (dst[2] < 900.0):
                return False
            return self.inside(src) == self.inside(dst)

    def setUp(self):
        super().setUp()
        bots._STATE["sight3d"] = self.WallAndRoom()
        bots._SPLASH_USE.update(t=0.0, n=0)

    def test_a_hellbird_sends_the_bot_under_the_roof(self):
        self.drone(0x7001, -1000)                            # in sight, 15 m off
        self.assertTrue(bots._evade_drone(self.bot, time.monotonic()))
        self.assertEqual(self.bot["path"][-1], 4)            # z 2000, in the room; not z 1000 under open sky

    def test_the_old_way_is_a_setting_away(self):
        bots._STATE["drone_splash_cover"] = False
        self.addCleanup(bots._STATE.pop, "drone_splash_cover", None)
        self.drone(0x7001, -1000)
        self.assertTrue(bots._evade_drone(self.bot, time.monotonic()))
        self.assertEqual(self.bot["path"][-1], 2)            # just out of its sight

    def test_nowhere_safe_the_nearest_hidden_spot(self):
        bots._STATE["sight3d"] = DroneEvasion.WallAt900()
        self.drone(0x7001, -1000)
        self.assertTrue(bots._evade_drone(self.bot, time.monotonic()))
        self.assertEqual(self.bot["path"][-1], 2)

    def test_the_budget_spent_the_nearest_hidden_spot(self):
        bots._SPLASH_USE.update(t=time.monotonic(), n=bots.DRONE_SPLASH_BUDGET)
        self.drone(0x7001, -1000)
        self.assertTrue(bots._evade_drone(self.bot, time.monotonic()))
        self.assertEqual(self.bot["path"][-1], 2)

    def test_a_spot_with_a_wall_on_the_drone_side_and_a_roof(self):
        node = (0.0, 0.0, 2000.0)
        views = ((0.0, 800.0, -1000.0), (0.0, 800.0, 2000.0))
        self.assertTrue(bots._splash_safe(node, views, 250.0, time.monotonic()))
        self.assertFalse(bots._splash_safe((0.0, 0.0, 1000.0), views, 250.0, time.monotonic()))


class RampOrWall(BotCase):
    """Nov 7, a player (Duel crates): a long link up passed the slope test but
    went straight up a 2.2 m crate; bots got up without the crate ramps."""

    class Crate:
        def floor_below(self, x, y, z, depth):
            return 220.0 if abs(x) <= 100 and z >= 150 else 0.0   # a crate; a ramp beside it at x 600

    class Ramp:
        def floor_below(self, x, y, z, depth):
            return max(0.0, min(220.0, z))           # rises steadily

    def climbs_kept(self, grid, check=True):
        bots._STATE["sight3d"] = grid
        bots._STATE["ramp_floor_check"] = check
        self.addCleanup(bots._STATE.pop, "sight3d", None)
        bots._STATE["climbs"] = None
        nav = {"nodes": [[0, 0, 0], [0, 220, 240], [600, 0, 0], [600, 220, 240]],
               "edges": [[1, 2], [0, 3], [0, 3], [1, 2]]}
        bots.set_nav(nav)
        bots.one_way_drops()
        return 1 in bots._NAV["edges"][0]

    def test_up_a_wall_is_a_climb(self):
        self.assertFalse(self.climbs_kept(self.Crate()))
        self.assertEqual(bots._floor_step([0, 0, 0], [0, 220, 240]), 220.0)

    def test_a_real_ramp_stays(self):
        self.assertTrue(self.climbs_kept(self.Ramp()))

    def test_the_old_way_is_a_setting_away(self):
        self.assertTrue(self.climbs_kept(self.Crate(), check=False))

    class LowCrate:
        """Duel's lower crates (a player, Nov 7, "not working"):
        a 100 cm side, under CLIMB_MAX_RISE, so it was never checked."""
        def floor_below(self, x, y, z, depth):
            return 100.0 if abs(x) <= 100 and z >= 150 else 0.0

    class Kerb:
        def floor_below(self, x, y, z, depth):
            return 60.0 if abs(x) <= 100 and z >= 150 else 0.0

    def low_kept(self, grid, rise, climbed=False):
        bots._STATE["sight3d"] = grid
        bots._STATE["ramp_floor_check"] = True
        self.addCleanup(bots._STATE.pop, "sight3d", None)
        bots._STATE["climbs"] = None
        nav = {"nodes": [[0, 0, 0], [0, rise, 240], [600, 0, 0], [600, rise, 240]],
               "edges": [[1, 2], [0, 3], [0, 3], [1, 2]]}
        bots.set_nav(nav)
        if climbed:
            bots._STATE["climbs"] = {(bots.nav_cell([0, 0, 0]), bots.nav_cell([0, rise, 240]))}
        bots.one_way_drops()
        self.addCleanup(bots._STATE.__setitem__, "climbs", None)
        return 1 in bots._NAV["edges"][0]

    def test_a_low_crate_side_is_a_climb_too(self):
        self.assertFalse(self.low_kept(self.LowCrate(), 100))
        self.assertTrue(self.low_kept(self.LowCrate(), 100, climbed=True))   # players got up there

    def test_a_kerb_or_a_small_jump_stays(self):
        self.assertTrue(self.low_kept(self.Kerb(), 60))


class TakeCover(BotCase):
    """Oct 27 (the owner): bots never took cover. Hurt and hit, a bot runs to the
    nearest point its attacker can't see, and holds its fire there."""

    class WallAt900:
        def clear(self, src, dst, *skips):
            # a wall across the line at z = 900: nothing on the far side shows
            return (src[2] < 900.0) == (dst[2] < 900.0)

    def setUp(self):
        super().setUp()
        bots._STATE["sight3d"] = self.WallAt900()
        self.addCleanup(bots._STATE.pop, "sight3d", None)
        self.bot = make_bot(0x6001, 0, (0, 0, 500))
        bots._STATE["bots"] = {0x6001: self.bot}
        bots._PLAYERS[0x7001] = {"pos": [0, 0, -1500], "team": 1, "hp": 100, "t": time.monotonic()}
        saved = bots._STATE.get("bot_hurt_cover")
        self.addCleanup(lambda: bots._STATE.pop("bot_hurt_cover", None) if saved is None
                        else bots._STATE.__setitem__("bot_hurt_cover", saved))
        bots._STATE["bot_hurt_cover"] = True              # off by default since Nov 12 (a player)

    def test_off_by_default_hurt_bots_fight_on(self):
        """Nov 12, a player: 'Keep them as aggressive as on full health.'"""
        now = time.monotonic()
        self.bot["hp"] = 40.0
        self.bot["threat"] = (0x7001, now)
        bots._STATE.pop("bot_hurt_cover", None)
        with mock.patch("random.random", return_value=0.0):
            self.assertFalse(bots._take_cover(self.bot, now))
        snapshot = dict(bots._STATE)                      # set_extras sets many keys: put them all back
        self.addCleanup(lambda: (bots._STATE.clear(), bots._STATE.update(snapshot)))
        bots.set_extras({})
        self.assertFalse(bots._STATE["bot_hurt_cover"])
        bots.set_extras({"bot_hurt_cover": True})
        self.assertTrue(bots._STATE["bot_hurt_cover"])

    def test_hurt_and_hit_goes_behind_the_wall(self):
        now = time.monotonic()
        self.bot["hp"] = 40.0
        self.bot["threat"] = (0x7001, now)
        with mock.patch("random.random", return_value=0.0):
            self.assertTrue(bots._take_cover(self.bot, now))
        self.assertEqual(self.bot["path"][-1], 2)          # z = 1000, past the wall
        self.assertGreater(self.bot["cover_until"], now + 2.0)
        tcp = []
        bots.combat_tick(lambda m: None, tcp.extend, lambda e: [])
        self.assertIsNone(self.bot.get("target"))           # no shooting from cover
        self.bot["path"] = []
        bots._advance(self.bot, time.monotonic())
        self.assertFalse(self.bot["moving"])                # stays there for now

    def test_healthy_or_unhit_bots_keep_fighting(self):
        now = time.monotonic()
        self.bot["hp"] = 90.0
        self.bot["threat"] = (0x7001, now)
        with mock.patch("random.random", return_value=0.0):
            self.assertFalse(bots._take_cover(self.bot, now))
        self.bot["hp"] = 40.0
        self.bot["threat"] = (0x7001, now - 5.0)
        with mock.patch("random.random", return_value=0.0):
            self.assertFalse(bots._take_cover(self.bot, now))


class OneWayDrops(unittest.TestCase):
    """Oct 26, a player: bots flew up where players had jumped down."""
    def test_drop_is_one_way_unless_it_is_the_only_way(self):
        from sightline_dev import bots
        saved = dict(bots._NAV)
        climbs = bots._STATE.get("climbs")
        bots._STATE["climbs"] = None          # no climbs file: the old rule
        try:
            # 0 (top) - 1 (bottom): a 3 m drop, 1 m across; 1 - 2 - 0 a ramp back up
            bots.set_nav({"nodes": [[0, 300, 0], [100, 0, 0], [800, 150, 0]],
                          "edges": [[1, 2], [0, 2], [0, 1]]})
            self.assertEqual(bots.one_way_drops(), 1)
            self.assertEqual(bots._NAV["edges"][1], [2])          # no straight climb from the bottom
            self.assertIn(1, bots._NAV["edges"][0])              # still down
            # without the ramp the climb stays (no trap)
            bots.set_nav({"nodes": [[0, 300, 0], [100, 0, 0]], "edges": [[1], [0]]})
            self.assertEqual(bots.one_way_drops(), 0)
            self.assertEqual(bots._NAV["edges"][1], [0])
        finally:
            bots._NAV.clear(); bots._NAV.update(saved)
            bots._STATE["climbs"] = climbs


class RealClimbsOnly(unittest.TestCase):
    """Oct 31 (a player, Dam): bots climbed up to roofs players only came down
    from. With the map's climbs (map_climbs.json), a steep link goes up only
    where players climbed, and the bots keep the part of the map they can
    both reach and leave."""
    def setUp(self):
        from sightline_dev import bots
        self.bots = bots
        self.saved = (dict(bots._NAV), bots._STATE.get("climbs"))

    def tearDown(self):
        b = self.bots
        b._NAV.clear(); b._NAV.update(self.saved[0])
        b._STATE["climbs"] = self.saved[1]

    def test_a_roof_only_jumped_down_from_goes(self):
        b = self.bots
        # 0 - 1 - 2 on the ground (both ways); 3 a roof 3 m up, linked to 2
        # both ways (as the prunes leave it), never climbed
        b.set_nav({"nodes": [[0, 0, 0], [200, 0, 0], [400, 0, 0], [450, 300, 0]],
                   "edges": [[1], [0, 2], [1, 3], [2]]})
        b._STATE["climbs"] = set()
        b.one_way_drops()
        self.assertEqual(len(b._NAV["nodes"]), 3)
        self.assertNotIn([450, 300, 0], b._NAV["nodes"])

    def test_a_ladder_players_climbed_stays(self):
        b = self.bots
        b.set_nav({"nodes": [[0, 0, 0], [200, 0, 0], [400, 0, 0], [450, 300, 0]],
                   "edges": [[1], [0, 2], [1, 3], [2]]})
        b._STATE["climbs"] = {(b.nav_cell([400, 0, 0]), b.nav_cell([450, 300, 0]))}
        b.one_way_drops()
        self.assertEqual(len(b._NAV["nodes"]), 4)
        self.assertIn(3, b._NAV["edges"][2])                   # up the ladder
        self.assertIn(2, b._NAV["edges"][3])                   # and down

    def test_a_pit_nobody_climbed_out_of_goes(self):
        b = self.bots
        b.set_nav({"nodes": [[0, 300, 0], [200, 300, 0], [250, 0, 0]],
                   "edges": [[1], [0, 2], [1]]})
        b._STATE["climbs"] = set()
        b.one_way_drops()
        self.assertEqual(b._NAV["nodes"], [[0, 300, 0], [200, 300, 0]])

    def test_strong_parts(self):
        parts = self.bots._strong_parts([[1], [2], [0, 3], []])
        self.assertEqual(sorted(sorted(p) for p in parts), [[0, 1, 2], [3]])


class OneIdCounter(unittest.TestCase):
    """Oct 28, a player: objects and characters had their own
    counters, which met after a few hours; a Metal Reaper got the id its
    caller had had one life before and the match went to the spectator
    view. One counter now, as the official server's."""

    def setUp(self):
        self.saved = (bots._STATE["serial"], bots._STATE["object"])

    def tearDown(self):
        bots._STATE["serial"], bots._STATE["object"] = self.saved

    def test_characters_and_objects_never_share_an_id(self):
        for serial, obj in ((0x3bc7, 0x3bac), (0x2100, 0x3000), (0x400, 0x700)):
            bots._STATE["serial"], bots._STATE["object"] = serial, obj
            ids = []
            for i in range(50):
                ids.append(bots.new_player_entity() if i % 3 == 0 else bots.new_object())
            self.assertEqual(len(set(ids)), len(ids))
            self.assertEqual(ids, sorted(ids))
            self.assertGreater(ids[0], max(serial, obj, bots.ENTITY_BASE))


class VaultWindows(unittest.TestCase):
    """Oct 31, a player (Paloo): bots glided through broken windows; official
    players jumped over the sill (movement code 0x10 up, 0x2C down)."""
    def setUp(self):
        from sightline_dev import bots
        self.bots = bots
        self.saved = bots._STATE.get("vault_panes")
        bots._STATE["vault_panes"] = [{"c": (0.0, 0.0), "n": (1.0, 0.0), "half": 100.0, "sill": 90.0}]

    def tearDown(self):
        self.bots._STATE["vault_panes"] = self.saved

    def walk(self, start, end, y=0.0, steps=40):
        b = self.bots
        bot = {"pos": list(start), "moving": True}
        out = []
        for i in range(1, steps + 1):
            prev = list(bot["pos"])
            f = i / steps
            bot["pos"] = [start[0] + (end[0] - start[0]) * f, y, start[2] + (end[2] - start[2]) * f]
            b._vault(bot, prev)
            out.append((bot["pos"][0], bot["pos"][2], bot["lift"], bot["vault_code"]))
        return out

    def test_through_the_window_it_jumps_over_the_sill(self):
        rows = self.walk((-200, 0, 20), (200, 0, 20))
        top = max(r[2] for r in rows)
        self.assertAlmostEqual(top, 90 + self.bots.VAULT_CLEAR, delta=5)
        before = [r[3] for r in rows if -80 < r[0] < -5]
        after = [r[3] for r in rows if 5 < r[0] < 80]
        self.assertTrue(before and all(c == self.bots.JUMP_CODE for c in before))
        self.assertTrue(after and all(c == self.bots.FALL_CODE for c in after))
        self.assertTrue(all(r[2] == 0 and r[3] is None for r in rows if abs(r[0]) >= self.bots.VAULT_REACH))

    def test_along_the_window_or_past_its_end_no_jump(self):
        self.assertTrue(all(r[3] is None for r in self.walk((50, 0, -200), (50, 0, 200))))
        self.assertTrue(all(r[3] is None for r in self.walk((-200, 0, 150), (200, 0, 150))))

    def test_no_sill_no_jump(self):
        self.assertTrue(all(r[3] is None for r in self.walk((-200, 0, 0), (200, 0, 0), y=80.0)))

    def test_the_state_carries_the_jump(self):
        b = self.bots
        bot = {"pos": [-30.0, 0.0, 0.0], "moving": True}
        b._vault(bot, [-40.0, 0.0, 0.0])
        self.assertEqual(bot["vault_code"], b.JUMP_CODE)
        self.assertGreater(bot["lift"], 80)

    def test_paloo_storefront_sills(self):
        from sightline_dev import login_flow, sight3d
        g = sight3d.read(os.path.join(sight3d.SIGHT_DIR, "paloo.bin"))
        panes = login_flow.vault_panes(1027, g)
        self.assertGreaterEqual(len(panes), 12)
        # the storefront by the ATMs: sills ~0.9-1 m over the street (-287)
        rises = [p["sill"] + 287.5 for p in panes]
        self.assertTrue(sum(1 for r in rises if 80 <= r <= 115) >= 8)

    def test_no_vaults_through_vehicles(self):
        # Nov 11, a player: bots jumped 1.4 m up beside Dam's trucks
        # (their cab windows were taken for windows to vault)
        from sightline_dev import login_flow, sight3d
        g = sight3d.read(os.path.join(sight3d.SIGHT_DIR, "dam.bin"))
        panes = login_flow.vault_panes(1009, g)
        self.assertEqual(len(panes), 4)                       # the four window_07 panes
        for x, z in ((-334, -3632), (-350, 3505), (2148, -2180), (387, -2362),    # truck and car cabs
                     (691, 276)):                                                   # a monitor
            self.assertFalse(any(abs(p["c"][0] - x) < 30 and abs(p["c"][1] - z) < 30 for p in panes))
        self.assertGreater(len(login_flow.vault_panes(1009, g, vehicles=True)), 15)
        models = login_flow._load_json_cached(login_flow.GLASS_MODELS_PATH, {}).get("maps", {})
        self.assertEqual(sum(1 for m in models.get("1009", {}).values() if m.startswith("vehicle\\")), 16)


class WanderWherePlayersWent(unittest.TestCase):
    """Oct 31, a player: bots' movement "makes little reasoning". Their
    wandering goals now follow where official players went (map_heat.json)."""
    def setUp(self):
        from sightline_dev import bots
        self.bots = bots
        self.saved = (dict(bots._NAV), bots._STATE.get("heat"))

    def tearDown(self):
        b = self.bots
        b._NAV.clear(); b._NAV.update(self.saved[0])
        b._STATE["heat"] = self.saved[1]

    def test_busy_cells_come_up_more(self):
        import random
        b = self.bots
        b.set_nav({"nodes": [[100, 0, 100], [2100, 0, 100], [4100, 0, 100]], "edges": [[1], [0, 2], [1]]})
        b._STATE["heat"] = {b.nav_cell([2100, 0, 100]): 99}
        rng = random.Random(5)
        picks = [b._wander_goal(rng, 3) for _ in range(3000)]
        share = picks.count(1) / len(picks)
        self.assertAlmostEqual(share, 10 / 12, delta=0.03)     # sqrt(100) against 1 + 1
        self.assertTrue(picks.count(0) and picks.count(2))      # the quiet ones still come up

    def test_without_data_any_point(self):
        import random
        b = self.bots
        b.set_nav({"nodes": [[100, 0, 100], [2100, 0, 100]], "edges": [[1], [0]]})
        b._STATE["heat"] = None
        rng = random.Random(1)
        picks = [b._wander_goal(rng, 2) for _ in range(2000)]
        self.assertAlmostEqual(picks.count(1) / 2000, 0.5, delta=0.05)

    def test_every_map_with_paths_has_heat(self):
        import json
        from sightline_dev import login_flow
        nav = json.load(open(os.path.join(os.path.dirname(login_flow.__file__), "map_nav.json")))
        missing = []
        for name in nav:
            if name in login_flow.UNUSED_MAPS:
                continue                      # Riverside / Apartment: never played officially, no recordings
            heat = login_flow.map_heat(name)
            if not heat:
                missing.append(name)          # no official recordings (Downtown): any point, as before
                continue
            covered = sum(1 for n in nav[name]["nodes"] if heat.get(self.bots.nav_cell(n)))
            self.assertGreater(covered / len(nav[name]["nodes"]), 0.5, name)
        self.assertLessEqual(len(missing), 1, missing)


class FlagCarrierRuns(BotCase):
    """Nov 10, a player's report"""

    def setUp(self):
        super().setUp()
        saved = bots._STATE.get("ctf_carrier_runs")
        self.addCleanup(bots._STATE.__setitem__, "ctf_carrier_runs", saved)

    def fight(self, flag_run):
        b = make_bot(0x2001, 0, (0, 0, 0), yaw=0)
        b["path"] = [1, 2, 3]                      # its route home
        if flag_run:
            b["flag_run"] = True
            b["focus"] = [0, 0, 4500]
        bots._STATE["bots"] = {0x2001: b}
        bots._PLAYERS[0x4B1] = {"pos": [0, 0, 1000], "team": 1, "t": time.monotonic(), "hp": 100}
        bots.combat_tick(lambda m: None, lambda m: None, lambda e: [])
        return b

    def test_a_carrier_keeps_its_route_and_moves_while_fighting(self):
        b = self.fight(True)
        self.assertEqual(b["target"], 0x4B1)
        self.assertTrue(b["push"])
        self.assertEqual(b["path"], [1, 2, 3])     # not a fight route, not stopped
        self.assertEqual(b.get("cover_until", 0.0), 0.0)

    def test_any_other_bot_stops_to_fight(self):
        b = self.fight(False)
        self.assertFalse(b["push"])
        self.assertEqual(b["path"], [])
