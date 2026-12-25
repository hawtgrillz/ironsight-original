# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 23: "Would you like to rejoin the game you were just playing?" - the game's own offer (op 49)
after a lost connection; match setting "match_return" (false; true = every mode; a list of modes). Patches only inside
each test."""
import json
import struct
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
from sightline_dev import custom_rooms as cr, login_flow as lf, matchstate, snd  # noqa: E402
from test_load_wait import REPLAY, FakeSession  # noqa: E402
from test_room_join import A, B, C, Base as RoomBase, S as RoomS, enter, start  # noqa: E402

CLEAR = b"\x49\x00" + bytes(4)
YES = lambda n: b"\x49\x01" + struct.pack("<I", n)        # noqa: E731
NO = lambda n: b"\x49\x05" + struct.pack("<II", n, 0)     # noqa: E731


def state_clean(case):
    for t in (lf._LOST, lf._LEAVING, lf._ROOM_LOST, lf._OFFERS):
        t.clear()
        case.addCleanup(t.clear)
    p = mock.patch.object(lf, "RETURN_CHECK_S", 0.02)
    p.start()
    case.addCleanup(p.stop)


class Router:
    def __init__(self):
        self.st, self.told, self.links = {}, [], {}

    def ready(self):
        return sorted(self.st.items())


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class QuickPlay(unittest.TestCase):
    ME, MATE, FOE = 90001, 90002, 90003

    def setUp(self):
        lf.REPLAY_PATH = str(REPLAY)
        saved = dict(matchstate.MATCH.players)
        matchstate.MATCH.players.clear()
        self.addCleanup(lambda: (matchstate.MATCH.players.clear(), matchstate.MATCH.players.update(saved)))
        self.settings = dict(lf.match_settings(), match_return=True, custom_rooms=False, pug_server=False)
        state_clean(self)
        self.sessions = {}
        for name, value in (("match_settings", lambda: self.settings), ("_router", lambda: self.router),
                            ("_session_of", lambda a, launch=None: self.sessions.get(a)),
                            ("_match_over", lambda: self.over), ("_log_event", self.note)):
            p = mock.patch.object(lf, name, value)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(lf.bots, "BOTS_ENABLED", False)
        p.start()
        self.addCleanup(p.stop)
        self.router, self.over, self.events = None, False, []
        self.players = {a: self.join(a, b"%016d" % a, team) for a, team in ((self.ME, 0), (self.MATE, 0), (self.FOE, 1))}

    def note(self, name, **k):
        self.events.append(name)

    def join(self, aid, launch, team, mode=1):
        s = FakeSession(launch, aid)
        p = matchstate.MATCH.join(launch, aid, "p%d" % aid, s)[0]
        p.team = team
        lf._match_mode[launch], lf._round_clock[launch] = mode, time.monotonic()
        for t in (lf._match_mode, lf._round_clock):
            self.addCleanup(t.pop, launch, None)
        self.sessions[aid] = s
        return p

    def again(self):
        """The game was started again: the same account, a new launch, in the lobby."""
        s = self.sessions[self.ME] = FakeSession(b"new-game-of-mine", self.ME)
        self.addCleanup(lf._match_mode.pop, s.launch_id, None)
        self.addCleanup(lf._PLACED.pop, self.ME, None)
        return s

    def offer(self, s):
        out = lf.match_return_offer(s)
        self.assertEqual([m[:2] for m in out], [b"\x49\x00"])
        return struct.unpack_from("<I", out[0], 2)[0]

    def test_yes_goes_back_on_the_same_side(self):
        lf._drop_player(self.players[self.ME])
        s = self.again()
        n = self.offer(s)
        self.assertGreater(n, 0)
        out = lf.match_return_msg(s, YES(n), lambda kind, aid: b"\x50" + bytes([kind]), None)
        self.assertEqual(out[0], CLEAR)
        self.assertEqual((out[1][:1], out[1][7], out[2]), (b"\x41", 1, b"\x50\x02"))
        self.assertEqual(lf._match_mode[s.launch_id], 1)
        with mock.patch.object(lf, "balanced_team", lambda *a, **k: 1):
            try:
                lf.join_match(s, "me")
            except Exception:       # noqa: BLE001  (the join's later parts need a whole server)
                pass
        self.assertEqual(matchstate.MATCH.by_launch(s.launch_id).team, 0)
        self.assertNotIn(self.ME, lf._LOST)
        self.assertEqual(lf.match_return_offer(s), [])

    def test_the_old_games_place_still_held(self):
        """the new game is in the lobby before the old connection is known to be dead"""
        self.assertGreater(self.offer(self.again()), 0)

    def test_no_offer_for_someone_who_left(self):
        with mock.patch.object(lf.threading, "Timer"):
            lf._leave_match(self.sessions[self.ME], b"\x83")
        self.assertEqual(lf.match_return_offer(self.again()), [])

    def test_no_offer_with_nobody_real_left_or_for_other_modes(self):
        lf._drop_player(self.players[self.ME])
        self.settings["match_return"] = [35, 48, 50]
        self.assertEqual(lf.match_return_offer(self.again()), [])
        self.settings["match_return"] = True
        for a in (self.MATE, self.FOE):
            lf._drop_player(self.players[a])
        self.assertEqual(lf.match_return_offer(self.again()), [])

    def test_the_match_ends_first(self):
        lf._drop_player(self.players[self.ME])
        s = self.again()
        n = self.offer(s)
        self.over = True
        time.sleep(0.3)
        self.assertEqual(s.pushed, [lf.RETURN_CANCELED, CLEAR])
        self.assertEqual(lf.match_return_msg(s, YES(n), None, None), [lf.RETURN_CANCELED, CLEAR])       # pressed too late

    def test_no_clears_it_and_the_loss_counts_then(self):
        done = []
        lf._drop_player(self.players[self.ME])
        lf._once_gone(self.ME, lambda: done.append(1), "t")
        time.sleep(0.1)
        self.assertEqual(done, [])                       # still able to come back
        s = self.again()
        self.assertEqual(lf.match_return_msg(s, NO(self.offer(s)), None, None), [CLEAR])
        time.sleep(0.2)
        self.assertEqual(done, [1])
        self.assertEqual(lf.match_return_offer(s), [])

    def test_the_loss_never_counts_for_someone_back(self):
        done = []
        lf._drop_player(self.players[self.ME])
        lf._once_gone(self.ME, lambda: done.append(1), "t")
        self.assertIsNotNone(lf._back_from_lost(self.ME))
        time.sleep(0.2)
        self.assertEqual(done, [])
        lf._once_gone(self.MATE, lambda: done.append(2), "t")      # somebody who left: at once
        time.sleep(0.1)
        self.assertEqual(done, [2])

    def test_a_match_on_a_worker(self):
        matchstate.MATCH.players.clear()
        self.router = Router()
        s = self.again()
        sent = []
        self.router.st[3] = {"mode": 48, "map": 1005, "over": False, "lost": [self.ME],
                             "players": [{"a": self.FOE, "l": "00", "fin": False}]}
        n = self.offer(s)
        out = lf.match_return_msg(s, YES(n), None, lambda *a: sent.append(a) or True)
        self.assertEqual((out, [m[:1] for m in s.pushed]), ([], [b"\x49", b"\x41"]))
        self.assertEqual(sent[0][1:4], (3, 48, 1005))
        out = lf.match_return_msg(s, YES(self.offer(s)), None, lambda *a: False)
        self.assertEqual(out, [lf.RETURN_CANCELED])      # the worker took another match meanwhile
        for change in ({"over": True}, {"private": True}, {"lost": []}, {"restarting": True}):
            self.router.st[3] = dict({"mode": 48, "map": 1005, "over": False, "lost": [self.ME],
                                      "players": [{"a": self.FOE, "l": "00", "fin": False}]}, **change)
            self.assertIsNone(lf._return_place(self.ME, s.launch_id), change)

    def test_the_worker_says_who_it_lost(self):
        self.assertNotIn("lost", lf.worker_status())
        lf._drop_player(self.players[self.ME])
        self.assertEqual(lf.worker_status()["lost"], [self.ME])
        lf.worker_message(lf.workers.K_CALL, {"call": "return_no", "a": self.ME}, b"")
        self.assertNotIn("lost", lf.worker_status())

    def test_off(self):
        self.settings["match_return"] = False
        lf._drop_player(self.players[self.ME])
        s = self.again()
        self.assertEqual((lf._LOST, lf.match_return_offer(s), lf.match_return_msg(s, YES(1), None, None)), ({}, [], []))

    def test_rankeds_ban_waits_too(self):
        aid = self.ME
        self.addCleanup(lf._RANKED_BAN.pop, aid, None)
        self.settings.update(ranked=True, ranked_leave_ban_min=30, ranked_leave_loss=False)
        for p in self.players.values():
            lf._match_mode[p.launch_id] = snd.RANKED_MODE
        with mock.patch.object(lf, "ranked_on", lambda: True):
            lf._drop_player(self.players[aid])
            time.sleep(0.1)
            self.assertNotIn(aid, lf._RANKED_BAN)
            lf._LOST.pop(aid)                            # No
            time.sleep(0.2)
            self.assertIn(aid, lf._RANKED_BAN)


class CustomRoom(RoomBase):
    settings = dict(RoomBase.settings, match_return=True)

    def setUp(self):
        super().setUp()
        state_clean(self)
        self.make()
        self.rid = cr.room_of(A)["id"]
        for a in (B, C):
            lf.room_enter(self.s[a], enter(self.rid), start, "x")
        cr.set_team(B, cr.TEAM_EDEN)
        cr.set_status(self.rid, cr.STATUS_PLAYING)
        self.lost = mock.patch.object(lf, "_lost_players", lambda: [B])
        self.lost.start()
        self.addCleanup(self.lost.stop)
        for s in self.s.values():
            s.got.clear()

    def new_game(self):
        s = self.s[B] = RoomS(B)
        s.launch_id = b"b" * 16
        return s

    def test_back_into_the_room_and_its_match(self):
        lf._note_room_lost(B)
        lf.room_leave(B)
        s = self.new_game()
        out = lf.match_return_offer(s)
        n = struct.unpack_from("<I", out[0], 2)[0]
        out = lf.match_return_msg(s, YES(n), lambda kind, aid: start(aid), None)
        self.assertEqual((out[0], out[1][:1], out[-1]), (CLEAR, b"\x31", start(B)))
        room = cr.get(self.rid)
        self.assertIn(B, room["members"])
        self.assertEqual(room["teams"][B], cr.TEAM_EDEN)

    def test_no_reaches_the_rooms_worker(self):
        lf._note_room_lost(B)
        lf.room_leave(B)
        s, router, link = self.new_game(), Router(), mock.Mock()
        router.st[2] = {"mode": 1, "map": 1005, "private": True, "lost": [B], "players": []}
        router.st[3] = {"mode": 1, "map": 1005, "lost": [], "players": []}
        router.links = {2: link, 3: mock.Mock()}
        n = struct.unpack_from("<I", lf.match_return_offer(s)[0], 2)[0]
        with mock.patch.object(lf, "_router", lambda: router):
            self.assertEqual(lf.match_return_msg(s, NO(n), None, None), [CLEAR])
        link.send.assert_called_once_with(lf.workers.K_CALL, {"call": "return_no", "a": B})
        router.links[3].send.assert_not_called()

    def test_the_old_place_in_the_room_still_held(self):
        with mock.patch.dict(lf._START_LAUNCH, {B: self.s[B].launch_id}):
            self.assertEqual(lf.match_return_offer(self.s[B]), [])       # the game that is in it
            self.assertEqual(len(lf.match_return_offer(self.new_game())), 1)

    def test_not_after_its_match(self):
        lf._note_room_lost(B)
        lf.room_leave(B)
        cr.back_from_match(self.rid)
        self.assertEqual(lf.match_return_offer(self.new_game()), [])


class Original(unittest.TestCase):
    def test_the_modes_with_a_penalty_for_leaving(self):
        d = json.loads((ROOT / "sightline_dev" / "original_settings.json").read_text(encoding="utf-8"))
        with mock.patch.object(lf, "match_settings", lambda: d):
            self.assertTrue(lf.match_return_on(48) and lf.match_return_on(lf.DUEL))
            self.assertTrue(lf.match_return_on(59, clan_match=True))
            self.assertFalse(lf.match_return_on(1) or lf.match_return_on(59))


class RankedLeaves(unittest.TestCase):
    """The leave of a Ranked Match counts in the lobby, wherever the match runs, and the Exit box knows how many."""
    AID = 90011

    def setUp(self):
        lf._RANKED_BAN.pop(self.AID, None)
        self.addCleanup(lf._RANKED_BAN.pop, self.AID, None)
        self.settings = dict(lf.match_settings(), ranked_leave_ban_min=30)
        self.sent = []
        for name, value in (("match_settings", lambda: self.settings), ("ranked_on", lambda: True),
                            ("_push_aid", lambda aid, msgs, *a, **k: self.sent.extend(msgs))):
            p = mock.patch.object(lf, name, value)
            p.start()
            self.addCleanup(p.stop)

    def test_number_is_free(self):
        kinds = [v for m in (lf, lf.workers, lf.testlab) if m is not None for k, v in vars(m).items()
                 if k.startswith("K_") and isinstance(v, int) and k != "K_RANKED_BAN"]
        self.assertNotIn(lf.K_RANKED_BAN, kinds)

    def test_worker_hands_it_over(self):
        client = mock.Mock()
        with mock.patch.object(lf, "WORKER_INDEX", 1), mock.patch.dict(lf._WORKER, client=client):
            lf._ranked_ban(self.AID, 30)
        client.send.assert_called_once_with(lf.K_RANKED_BAN, {"a": self.AID, "m": 30})
        self.assertNotIn(self.AID, lf._RANKED_BAN)
        lf.worker_router_message(1, lf.K_RANKED_BAN, client.send.call_args[0][1], b"")
        until, times = lf._RANKED_BAN[self.AID]
        self.assertEqual(times, 1)
        self.assertAlmostEqual(until - time.time(), 1800, delta=5)

    def test_exit_box(self):
        self.assertEqual(lf.ranked_leaves_msg(self.AID), [])
        lf._ranked_ban(self.AID, 30)
        lf._ranked_ban(self.AID, 30)
        self.assertEqual(self.sent, [b"\x4d\x0f" + struct.pack("<IIII", 0, 0, n, 0) for n in (1, 2)])
        self.settings["ranked_leave_ban_min"] = 0
        self.assertEqual(lf.ranked_leaves_msg(self.AID), [])


if __name__ == "__main__":
    unittest.main()
