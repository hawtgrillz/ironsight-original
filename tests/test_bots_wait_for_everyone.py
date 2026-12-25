# SPDX-License-Identifier: AGPL-3.0-only
"""Oct 28, a player's report. Each game counts down from when it finished loading;
the bots now go once every player in the match has moved, not at the first
one's move (or LIVE_FALLBACK_SECONDS after the round start)."""
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots  # noqa: E402


class BotsWaitForEveryone(unittest.TestCase):
    def setUp(self):
        saved_players = dict(bots._PLAYERS)
        saved_live = bots._STATE.get("live_at")
        self.addCleanup(lambda: (bots._PLAYERS.clear(), bots._PLAYERS.update(saved_players),
                                 bots._STATE.__setitem__("live_at", saved_live)))
        bots._PLAYERS.clear()
        bots._STATE["live_at"] = None

    def test_the_first_to_load_does_not_start_them(self):
        bots.note_player(0x401, (0.0, 0.0, 0.0))
        bots.note_player(0x402, (500.0, 0.0, 0.0))
        bots.note_player(0x401, (100.0, 0.0, 0.0))        # done counting down first
        self.assertFalse(bots.is_live())
        bots.note_player(0x402, (500.0, 0.0, 10.0))       # 10 cm: still held
        self.assertFalse(bots.is_live())
        bots.note_player(0x402, (500.0, 0.0, 100.0))      # the last one moves
        self.assertTrue(bots.is_live())

    def test_being_put_somewhere_is_not_moving(self):
        """Nov 10, a player's report: the game placing the player (a spawn) set them off."""
        bots.note_player(0x401, (0.0, 0.0, 0.0))
        bots.note_player(0x401, (2500.0, 0.0, 1800.0))    # placed at a spawn, within the same moment
        self.assertFalse(bots.is_live())
        bots.note_player(0x401, (2500.0, 0.0, 1810.0))    # 10 cm from there: still held
        self.assertFalse(bots.is_live())
        bots.note_player(0x401, (2560.0, 0.0, 1800.0))    # walks
        self.assertTrue(bots.is_live())

    def test_one_player_as_before(self):
        bots.note_player(0x401, (0.0, 0.0, 0.0))
        bots.note_player(0x401, (0.0, 80.0, 0.0))         # settling onto the ground
        self.assertFalse(bots.is_live())
        bots.note_player(0x401, (40.0, 0.0, 0.0))
        self.assertTrue(bots.is_live())

    def test_a_player_done_counting_down_need_not_move(self):
        # Oct 29, a player's report: standing still with the
        # gun in hand after the 4 s countdown doesn't hold them
        bots._READY_AT.clear()
        self.addCleanup(bots._READY_AT.clear)
        t0 = time.monotonic()
        bots.note_round_start(0x401, now=t0)
        bots.note_player(0x401, (0.0, 0.0, 0.0))
        bots.check_ready(now=t0 + 2.0)
        self.assertFalse(bots.is_live())                  # still counting down
        bots.check_ready(now=t0 + bots.START_COUNTDOWN_SECONDS + 0.1)
        self.assertTrue(bots.is_live())

    def test_one_still_counting_down_holds_them(self):
        bots._READY_AT.clear()
        self.addCleanup(bots._READY_AT.clear)
        t0 = time.monotonic()
        bots.note_round_start(0x401, now=t0)
        bots.note_round_start(0x402, now=t0 + 17.0)       # loaded 17 s later
        bots.note_player(0x401, (0.0, 0.0, 0.0))
        bots.note_player(0x402, (500.0, 0.0, 0.0))
        bots.check_ready(now=t0 + 10.0)
        self.assertFalse(bots.is_live())
        bots.check_ready(now=t0 + 17.0 + bots.START_COUNTDOWN_SECONDS + 0.1)
        self.assertTrue(bots.is_live())

    def test_players_on_the_old_results_do_not_hold_them(self):
        # Nov 8, a player (Observatory TDM): queued as the match ended, got a
        # new one of their own; the two players still on the old match's
        # results never counted down in it and the bots stood still
        saved = bots._STATE.get("ready_skip")
        self.addCleanup(bots._STATE.__setitem__, "ready_skip", saved)
        bots._STATE["ready_skip"] = lambda: {0x402, 0x403}
        bots.note_player(0x402, (500.0, 0.0, 0.0))
        bots.note_player(0x403, (900.0, 0.0, 0.0))
        bots.note_player(0x401, (0.0, 0.0, 0.0))
        self.assertFalse(bots.is_live())
        bots.note_player(0x401, (100.0, 0.0, 0.0))        # the new match's player moves
        self.assertTrue(bots.is_live())

    def test_nobody_left_in_the_match_does_not_start_them(self):
        saved = bots._STATE.get("ready_skip")
        self.addCleanup(bots._STATE.__setitem__, "ready_skip", saved)
        bots._STATE["ready_skip"] = lambda: {0x401}
        bots.note_player(0x401, (0.0, 0.0, 0.0))
        bots.note_player(0x401, (100.0, 0.0, 0.0))
        self.assertFalse(bots.is_live())

    def test_the_server_skips_the_players_on_results(self):
        from sightline_dev import login_flow as lf, matchstate

        class P:
            def __init__(self, launch, entity):
                self.launch_id, self.entity = launch, entity
        saved_players = dict(matchstate.MATCH.players)
        saved_finished = set(lf._finished)
        self.addCleanup(lambda: (matchstate.MATCH.players.clear(), matchstate.MATCH.players.update(saved_players),
                                 lf._finished.clear(), lf._finished.update(saved_finished)))
        matchstate.MATCH.players.clear()
        matchstate.MATCH.players.update({b"a": P(b"a", 0x401), b"b": P(b"b", 0x402)})
        lf._finished.clear()
        lf._finished.add(b"b")
        self.assertIs(bots._STATE["ready_skip"], lf._on_old_results)
        self.assertEqual(lf._on_old_results(), {0x402})

    def test_the_fallback_still_starts_them(self):
        bots.note_player(0x401, (0.0, 0.0, 0.0))
        bots.note_player(0x402, (0.0, 0.0, 0.0))
        bots.note_player(0x401, (100.0, 0.0, 0.0))
        bots.go_live(0.0)                                 # round start + LIVE_FALLBACK_SECONDS
        self.assertTrue(bots.is_live())


if __name__ == "__main__":
    unittest.main()
