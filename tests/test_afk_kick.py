# SPDX-License-Identifier: AGPL-3.0-only
"""AFK (Oct 28, the owner; Oct 27, a player). The game shows its AFK notice but stays in the match while it is
open; the server takes a player out after a minute (and the game's 3 s)
alive in a live round without moving, turning, firing or chatting."""
import os
import struct
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402
from sightline_dev import matchstate  # noqa: E402


class Sess:
    account_id = 95
    launch_id = b"k" * 8

    def __init__(self):
        self.sent = []

    def push(self, m):
        self.sent.append(m)


class AfkKick(unittest.TestCase):
    def setUp(self):
        saved = lf.match_settings
        self.settings = {}
        lf.match_settings = lambda: dict(self.settings)
        self.addCleanup(setattr, lf, "match_settings", saved)
        matchstate.MATCH.players.clear()
        lf.bots._PLAYERS.clear()
        lf._afk.clear()
        self.addCleanup(matchstate.MATCH.players.clear)
        self.addCleanup(lf.bots._PLAYERS.clear)
        self.addCleanup(lf._afk.clear)
        live, paused = lf.bots._STATE.get("live_at"), lf.bots._STATE.get("paused")
        self.addCleanup(lf.bots._STATE.update, {"live_at": live, "paused": paused})
        lf.bots._STATE["live_at"] = time.monotonic() - 1
        lf.bots._STATE["paused"] = False
        self.sess = Sess()
        self.me, _ = matchstate.MATCH.join(Sess.launch_id, Sess.account_id, "afk", self.sess)
        lf.bots.reset_player(self.me.entity)
        lf._finished.discard(Sess.launch_id)
        self.addCleanup(lf._finished.discard, Sess.launch_id)
        self.t = 1000.0

    def stand(self, seconds, pos=(100.0, 0.0, 100.0), pitch=0, yaw=0, step=0.1):
        """Movement packets every step seconds; True once the player is away."""
        away = False
        for _ in range(int(round(seconds / step))):
            self.t += step
            away = lf.afk_note(self.me, list(pos), pitch, yaw, now=self.t) or away
        return away

    def test_a_minute_still_in_a_live_round(self):
        self.assertFalse(self.stand(62.5))
        self.assertTrue(self.stand(1.0))

    def test_moving_turning_or_firing_starts_it_over(self):
        self.assertFalse(self.stand(50))
        self.assertFalse(self.stand(0.2, pos=(150.0, 0.0, 100.0)))     # a step
        self.assertFalse(self.stand(50, pos=(150.0, 0.0, 100.0)))
        self.assertFalse(self.stand(0.2, pos=(150.0, 0.0, 100.0), yaw=2000))   # looking round
        self.assertFalse(self.stand(50, pos=(150.0, 0.0, 100.0), yaw=2000))
        lf.afk_active(Sess.launch_id)                                    # a shot (UDP 90)
        self.assertFalse(self.stand(50, pos=(150.0, 0.0, 100.0), yaw=2000))
        self.assertIn(0x90, lf.AFK_ACTIVE_OPS)
        lf.afk_active_account(Sess.account_id)                           # a chat line
        self.assertFalse(self.stand(62, pos=(150.0, 0.0, 100.0), yaw=2000))

    def test_jitter_doesnt_count_but_creeping_does(self):
        away = False
        for i in range(640):
            self.t += 0.1
            away = lf.afk_note(self.me, [100.0 + (i % 2) * 2.0, 0.0, 100.0], 0, 3 * (i % 2), now=self.t) or away
        self.assertTrue(away)                       # 2 cm and 3 yaw steps back and forth: still away
        lf._afk.clear()
        away = False
        for i in range(640):
            self.t += 0.1
            away = lf.afk_note(self.me, [100.0 + i * 1.0, 0.0, 100.0], 0, 0, now=self.t) or away
        self.assertFalse(away)                      # 1 cm a packet, 10 cm a second: walking slowly

    def test_waiting_and_dead_time_doesnt_count_nor_start_it_over(self):
        self.assertFalse(self.stand(40))
        lf.bots._STATE["paused"] = True             # between Search and Destroy rounds
        self.assertFalse(self.stand(120))
        lf.bots._STATE["paused"] = False
        self.assertFalse(self.stand(10))
        for _ in range(50):                         # killed: 5 s dead
            self.t += 0.1
            lf.afk_pause(Sess.launch_id, now=self.t)
        self.assertFalse(self.stand(0.1, pos=(2000.0, 0.0, -900.0), yaw=30000))   # the respawn spot
        self.assertFalse(self.stand(12, pos=(2000.0, 0.0, -900.0), yaw=30000))
        self.assertTrue(self.stand(2, pos=(2000.0, 0.0, -900.0), yaw=30000))      # 40 + 10 + 14 alive

    def test_before_the_round_starts(self):
        lf.bots._STATE["live_at"] = None
        self.assertFalse(self.stand(120))

    def test_a_gap_in_the_packets_isnt_time_away(self):
        self.assertFalse(self.stand(10))
        self.t += 300.0
        self.assertFalse(self.stand(10))

    def test_flying_a_drone(self):
        saved = lf.drones.has_live_drone
        lf.drones.has_live_drone = lambda ent: ent == self.me.entity
        try:
            self.assertFalse(self.stand(120))
        finally:
            lf.drones.has_live_drone = saved
        self.assertFalse(self.stand(62))

    def test_it_can_be_switched_off(self):
        self.settings["afk_kick_seconds"] = 0
        self.assertFalse(self.stand(120))

    def test_the_test_probe_and_listed_accounts_stay(self):
        self.settings["afk_exempt"] = [Sess.account_id]
        self.assertFalse(self.stand(120))
        self.assertEqual(lf.AFK_EXEMPT, ())
        del self.settings["afk_exempt"]
        self.settings["afk_probe_accounts"] = [Sess.account_id]
        self.assertFalse(self.stand(120))

    def test_the_test_probe_counts_where_asked(self):
        """the test server ("afk_probe"): a test player standing still
        there checks the kick from end to end."""
        self.me.account_id = 10
        self.settings["afk_probe_accounts"] = [10]
        self.addCleanup(setattr, self.me, "account_id", Sess.account_id)
        self.assertFalse(self.stand(70))
        lf._afk.clear()
        self.settings["afk_probe"] = True
        self.assertFalse(self.stand(62.5))
        self.assertTrue(self.stand(1.0))

    def test_the_kick(self):
        other_sess = Sess()
        other, _ = matchstate.MATCH.join(b"o" * 8, 96, "other", other_sess)
        self.assertTrue(self.stand(64))
        lines = []
        saved = lf._push_aid
        lf._push_aid = lambda aid, msgs: lines.append((aid, msgs))
        timers = []
        saved_timer = lf.threading.Timer

        class T:
            def __init__(self, delay, fn):
                timers.append(fn)
                self.daemon = True

            def start(self):
                pass
        lf.threading.Timer = T
        try:
            lf.afk_kick(self.me)
            for fn in timers:
                fn()
        finally:
            lf.threading.Timer = saved_timer
            lf._push_aid = saved
        self.assertTrue(any(m[:1] == b"\x51" for m in self.sess.sent))           # FinishGame: results, lobby
        self.assertIsNone(matchstate.MATCH.by_launch(Sess.launch_id))            # out of the match
        self.assertIn(b"\xb0" + struct.pack("<I", Sess.account_id), other_sess.sent)   # RemovePlayer
        self.assertIn(Sess.launch_id, lf._finished)
        self.assertEqual(lines[0][0], Sess.account_id)
        self.assertIn(b"A\x00F\x00K\x00", lines[0][1][0])                        # "...for being AFK..."
        self.assertIsNotNone(other)

    def test_the_movement_packets_drive_it(self):
        """udp_handler: the player's own state packets (84) feed afk_note,
        a shot (90) starts the clock over, and away long enough means out."""
        sys.path.insert(0, os.path.dirname(__file__))
        import test_udp_echo as tue
        saved_lane = getattr(lf.lanes, "ACTIVE_UDP_LANE", None)
        lf.lanes.ACTIVE_UDP_LANE = tue.Lane()
        self.addCleanup(setattr, lf.lanes, "ACTIVE_UDP_LANE", saved_lane)

        def move(seq):
            b2 = bytearray(tue.BLOCK2)
            struct.pack_into("<3h", b2, 9, 100, 0, 0)
            pkt = b"\x84" + bytes([seq & 0xFF]) + b"\x02" + struct.pack("<I", self.me.entity) + bytes(b2)
            lf.udp_handler(self.sess, tue.dgram(pkt))
        move(1)
        a = lf._afk[Sess.launch_id]
        self.assertIsNotNone(a["ref"])
        self.assertEqual(a["ref"][2], struct.unpack_from("<H", tue.BLOCK2, 17)[0])   # the yaw (entry byte 23)
        a["idle"] = 30.0
        lf.udp_handler(self.sess, tue.dgram(b"\x90" + bytes(60)))                       # a shot
        self.assertEqual(lf._afk[Sess.launch_id]["idle"], 0.0)
        a["idle"], a["t"] = 62.95, time.monotonic() - 0.2
        move(2)
        self.assertIsNone(matchstate.MATCH.by_launch(Sess.launch_id))                   # taken out
        self.assertTrue(any(m[:1] == b"\x51" for m in self.sess.sent))

    def test_the_line_names_the_time(self):
        """Oct 29, the owner: 2 minutes (afk_kick_seconds 123: the notice at 120
        in the next launcher, then the game's 3 s)."""
        for secs, words in ((63, "a minute"), (123, "2 minutes"), (183, "3 minutes"), (90, "90 seconds")):
            self.settings["afk_kick_seconds"] = secs
            self.assertEqual(lf._afk_span(), words)


if __name__ == "__main__":
    unittest.main()
