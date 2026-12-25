# SPDX-License-Identifier: AGPL-3.0-only
"""A player leaving a team match: a bot takes their place (Oct 31: Bio Lab ended up 5 players and 6 bots after three players left)."""
import os
import struct
import unittest

from sightline_dev import bots, login_flow as lf, matchstate
from sightline_dev.testpaths import REPLAY_17 as _REPLAY_17  # noqa: E402


REPLAY = _REPLAY_17


@unittest.skipUnless(os.path.exists(REPLAY), "needs the recorded replay")
class BotFillIn(unittest.TestCase):
    def setUp(self):
        self.saved_path = lf.REPLAY_PATH
        lf.REPLAY_PATH = REPLAY
        self.saved_players = dict(matchstate.MATCH.players)
        matchstate.MATCH.players.clear()
        self.saved_settings = lf.match_settings
        lf.match_settings = lambda: {"bots_per_team": 6}
        self.saved_finished = bots._STATE.get("finished")
        self.saved_over = lf._match_over
        lf._match_over = lambda: False
        recs = lf._replay_records(lf.REPLAY_PATH)
        start = next(i for i, r in enumerate(recs) if r[0] == 0 and r[2][0] == 0x77)
        bots._STATE["ffa"] = False
        self.humans(1, 2)
        self.humans(0, 2)
        lf._setup_bots(recs, start, mode=1, humans=4)

    def tearDown(self):
        matchstate.MATCH.players.clear()
        matchstate.MATCH.players.update(self.saved_players)
        lf.match_settings = self.saved_settings
        lf._match_over = self.saved_over
        lf.REPLAY_PATH = self.saved_path
        bots._STATE["finished"] = self.saved_finished

    def humans(self, team, n, base=0):
        for i in range(n):
            k = base + i
            p = matchstate.Player(bytes([team, k]) * 8, 100 + team * 10 + k, "p", 0x500 + team * 16 + k, k, None)
            p.team = team
            matchstate.MATCH.players[p.launch_id] = p

    def team_bots(self, team):
        return [b for b in bots._STATE["bots"].values() if b.get("team") == team]

    def test_start_leaves_room_for_the_players(self):
        self.assertEqual(len(self.team_bots(0)), 4)
        self.assertEqual(len(self.team_bots(1)), 4)

    def test_a_leaver_is_replaced(self):
        leaver = next(p for p in matchstate.MATCH.players.values() if p.team == 1)
        matchstate.MATCH.players.pop(leaver.launch_id)
        out = lf._bots_fill_in(1, 1)
        self.assertEqual(len(self.team_bots(1)), 5)
        self.assertEqual(len(self.team_bots(0)), 4)
        self.assertEqual([m[:1] for m in out][:1], [b"\xaf"])
        # a new entity, a player id no other bot has, a name no teammate has
        ids = [bytes(b["id"]) for b in bots._STATE["bots"].values()]
        self.assertEqual(len(ids), len(set(ids)))
        names = [b["name"] for b in self.team_bots(1)]
        self.assertEqual(len(names), len(set(names)))

    def test_a_bot_that_made_room_comes_back(self):
        self.humans(1, 1, base=5)                    # a third player on team 1: 3 + 4 > 6, a bot goes
        gone = lf._bots_make_room(1, 1)
        self.assertEqual(len(gone), 1)
        left_out = struct.unpack_from("<I", gone[0], 1)[0]
        for p in [p for p in matchstate.MATCH.players.values() if p.team == 1][:2]:
            matchstate.MATCH.players.pop(p.launch_id)
        out = lf._bots_fill_in(1, 1)
        self.assertEqual(sum(1 for m in out if m[:1] == b"\xaf"), 2)
        ids = {struct.unpack_from("<I", bytes(b["id"]))[0] for b in self.team_bots(1)}
        self.assertIn(left_out, ids)
        humans = sum(1 for p in matchstate.MATCH.players.values() if p.team == 1)
        self.assertEqual(len(self.team_bots(1)) + humans, 6)

    def test_not_in_free_for_all_duel_or_snd(self):
        leaver = next(p for p in matchstate.MATCH.players.values() if p.team == 1)
        matchstate.MATCH.players.pop(leaver.launch_id)
        for mode in (2, lf.DUEL) + tuple(lf.SND_MODES):
            self.assertEqual(lf._bots_fill_in(1, mode), [])
        self.assertEqual(len(self.team_bots(1)), 4)

    def test_not_after_the_end(self):
        leaver = next(p for p in matchstate.MATCH.players.values() if p.team == 1)
        matchstate.MATCH.players.pop(leaver.launch_id)
        lf._match_over = lambda: True
        self.assertEqual(lf._bots_fill_in(1, 1), [])


class DropPlayerFill(BotFillIn):
    """_drop_player: only a player leaving a match being played brings a bot,
    and only players in that match hear of it (Oct 31)."""

    def setUp(self):
        super().setUp()
        self.sent = {}
        self.saved_push = lf._push_tcp
        lf._push_tcp = lambda p, msgs: self.sent.setdefault(p.launch_id, []).extend(msgs)
        self.saved_clock = dict(lf._round_clock)
        self.saved_fin = set(lf._finished)
        for p in matchstate.MATCH.players.values():
            lf._round_clock[p.launch_id] = 1.0

    def tearDown(self):
        lf._push_tcp = self.saved_push
        lf._round_clock.clear(); lf._round_clock.update(self.saved_clock)
        lf._finished.clear(); lf._finished.update(self.saved_fin)
        super().tearDown()

    def _mode(self, mode):
        for p in matchstate.MATCH.players.values():
            lf._match_mode[p.launch_id] = mode
            self.addCleanup(lf._match_mode.pop, p.launch_id, None)

    def test_players_on_results_hear_nothing(self):
        self._mode(1)
        players = list(matchstate.MATCH.players.values())
        done = next(p for p in players if p.team == 0)
        lf._finished.add(done.launch_id)
        leaver = next(p for p in players if p.team == 1)
        lf._drop_player(leaver)
        self.assertEqual(len(self.team_bots(1)), 5)
        self.assertNotIn(b"\xaf", [m[:1] for m in self.sent.get(done.launch_id, [])])
        live = next(p for p in players if p is not done and p is not leaver)
        self.assertIn(b"\xaf", [m[:1] for m in self.sent.get(live.launch_id, [])])

    def test_coming_back_or_not_playing_brings_no_bot(self):
        self._mode(1)
        leaver = next(p for p in matchstate.MATCH.players.values() if p.team == 1)
        lf._drop_player(leaver, fill=False)
        self.assertEqual(len(self.team_bots(1)), 4)
        other = next(p for p in matchstate.MATCH.players.values() if p.team == 1)
        lf._round_clock.pop(other.launch_id, None)     # never got into the match
        lf._drop_player(other)
        self.assertEqual(len(self.team_bots(1)), 4)


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(os.path.exists(REPLAY), "needs the recorded replay")
class RoomBots(BotFillIn):
    """An earlier decision: a custom room's "!bots <n>" is the bots a side of the
    match it starts, and of the bots filling in for a leaver."""

    def setUp(self):
        super().setUp()
        self.addCleanup(lf._ROOM_KICKED.pop, "pending", None)
        self.addCleanup(lf._ROOM_KICKED.pop, "used", None)
        self.addCleanup(bots._STATE.__setitem__, "room_per_team", None)
        self.recs = lf._replay_records(lf.REPLAY_PATH)
        self.start = next(i for i, r in enumerate(self.recs) if r[0] == 0 and r[2][0] == 0x77)

    def setup_with(self, n, kicked=None):
        import time
        lf._ROOM_KICKED["pending"] = {"kicked": kicked or {}, "per_team": n, "until": time.monotonic() + 60}
        lf._setup_bots(self.recs, self.start, mode=1, humans=4)

    def test_no_bots(self):
        self.setup_with(0)
        self.assertEqual(self.team_bots(0) + self.team_bots(1), [])
        leaver = next(p for p in matchstate.MATCH.players.values() if p.team == 1)
        matchstate.MATCH.players.pop(leaver.launch_id)
        self.assertEqual(lf._bots_fill_in(1, 1), [])
        self.assertEqual(self.team_bots(1), [])

    def test_two_a_side(self):
        self.setup_with(2)
        self.assertEqual((len(self.team_bots(0)), len(self.team_bots(1))), (2, 2))

    def test_fixed_respawn_for_the_rooms_match_only(self):
        import time
        self.addCleanup(bots._STATE.__setitem__, "fixed_respawn", False)
        self.addCleanup(bots._STATE.__setitem__, "room_friendly_fire", False)
        lf._ROOM_KICKED["pending"] = {"kicked": {}, "per_team": 2, "fixed_respawn": True,
                                      "friendly_fire": True, "until": time.monotonic() + 60}
        lf._setup_bots(self.recs, self.start, mode=1, humans=4)
        self.assertTrue(bots._STATE["fixed_respawn"])
        self.assertTrue(bots._STATE["room_friendly_fire"])
        lf._setup_bots(self.recs, self.start, mode=1, humans=4)          # the next match: no room
        self.assertFalse(bots._STATE["fixed_respawn"])
        self.assertFalse(bots._STATE["room_friendly_fire"])

    def test_a_room_for_two_plays_without_bots_even_set_up_twice(self):
        """Nov 13, a player's report. The room's
        Max Players caps its bots; and the second player loading at the
        same moment set the match up again without the room's settings."""
        import time
        matchstate.MATCH.players.clear()
        self.humans(1, 1)
        members = [p.account_id for p in matchstate.MATCH.players.values()] + [999]
        lf._ROOM_KICKED["pending"] = {"kicked": {}, "per_team": None, "caps": {0: 0, 1: 0},
                                      "members": members, "until": time.monotonic() + 60}
        lf._setup_bots(self.recs, self.start, mode=1, humans=1)
        self.assertEqual(self.team_bots(0) + self.team_bots(1), [])
        self.humans(0, 1)
        lf._setup_bots(self.recs, self.start, mode=1, humans=2)          # the race: again, no pending
        self.assertEqual(self.team_bots(0) + self.team_bots(1), [])
        # someone else's match a moment later is not the room's
        matchstate.MATCH.players.clear()
        self.humans(0, 2, base=5)
        lf._setup_bots(self.recs, self.start, mode=1, humans=2)
        self.assertEqual(len(self.team_bots(0)), 4)

    def test_kicked_bots_stay_out_of_free_for_all(self):
        """Nov 10, a player's report"""
        import time
        shown = [[bots.BOT_DISPLAY_NAMES.get(n, n) for n in bots.NPC_NAMES[t][:2]] for t in (0, 1)]
        kicked = {0: shown[0][:2], 1: shown[1][:1]}
        matchstate.MATCH.players.clear()
        self.humans(0, 1)
        lf._ROOM_KICKED["pending"] = {"kicked": kicked, "per_team": 2, "until": time.monotonic() + 60}
        lf._setup_bots(self.recs, self.start, mode=lf.FFA_MODES[0], humans=1)
        left = self.team_bots(0) + self.team_bots(1)
        self.assertEqual(len(left), 1)
        self.assertNotIn(bots.BOT_DISPLAY_NAMES.get(left[0].get("name"), left[0].get("name")),
                         shown[0] + shown[1][:1])

    def test_a_quick_play_match_after_it_has_the_default(self):
        self.setup_with(0)
        lf._setup_bots(self.recs, self.start, mode=1, humans=4)          # no room this time
        self.assertIsNone(bots._STATE.get("room_per_team"))
        self.assertEqual(len(self.team_bots(0)), 4)
