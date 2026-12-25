# SPDX-License-Identifier: AGPL-3.0-only
"""The friend list and chat put themselves right (Dec 21; two players, Dec 20; another player, Dec 21)."""
from pathlib import Path
import json
import os
import struct
import sys
import tempfile
import time
import types
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import chat_filter, friends, shared  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402

A, B = 41, 42


class S:
    lane = "channel"

    def __init__(self, aid, launch=None):
        self.account_id, self.launch_id = aid, launch or bytes([aid]) * 16
        self.got = []
        self.push = self.got.append


def count(msgs):
    """How many friends each FriendList 61 in msgs has."""
    return [struct.unpack_from("<H", m, 1)[0] for m in msgs if m[:1] == b"\x61"]


class Lists(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path = os.path.join(d.name, "friends.json")
        friends.use_path(self.path)
        self.addCleanup(friends.use_path, None)
        self.addCleanup(friends._MAIL.clear)
        self.addCleanup(shared.set_remote, None)
        self.settings = {"friends": True, "friend_calls_async": False}
        self.later = []
        for target, name, new in ((lf, "match_settings", lambda: self.settings), (lf, "clans_on", lambda: False),
                                  (lf, "_in_background", lambda fn, name: self.later.append(fn)),
                                  (lf, "_live_sessions", {}), (lf, "_FRIENDS_LAST", {}), (lf, "_FRIENDS_SENT", {}),
                                  (lf, "_FRIENDS_LATER", {}), (lf, "FRIEND_LIST_RETRY", (0.0, 0.0, 0.0))):
            p = mock.patch.object(target, name, new)
            p.start()
            self.addCleanup(p.stop)
        self.a = S(A)
        lf._live_sessions[id(self.a)] = self.a
        friends.note(B, name="Bee", level=3, state=1, region="x")
        friends.request(A, B)
        friends.answer(B, A, True)
        self.down = 0

        def remote(module, fn, args, kwargs):
            if self.down:
                self.down -= 1
                raise shared.Unreachable("down")
            return shared.serve("sea", module, fn, args, kwargs)
        self.remote = remote

    def test_the_main_server_away_as_the_lobby_opens(self):
        shared.set_remote(self.remote)
        self.down = 3                     # the lobby's try and two more
        self.assertEqual(count(lf.friend_frames(A)), [])
        self.assertEqual(len(self.later), 1)
        self.later.pop()()
        self.assertEqual(count(self.a.got), [1])
        self.assertIn(friends.state_msg(B, 1, 3), self.a.got)
        self.assertEqual(lf._FRIENDS_LATER, {})

    def test_the_last_lists_go_out_meanwhile(self):
        self.assertEqual(count(lf.friend_frames(A)), [1])
        shared.set_remote(self.remote)
        self.down = 99
        out = lf.friend_frames(A)
        self.assertEqual(count(out), [1])
        self.assertFalse([m for m in out if m[:1] == b"\x64"])         # nobody shown online

    def test_one_retry_at_a_time_and_none_for_a_player_who_left(self):
        shared.set_remote(self.remote)
        self.down = 99
        lf.friend_frames(A)
        lf.friend_frames(A)
        self.assertEqual(len(self.later), 1)
        lf._live_sessions.clear()
        self.later.pop()()
        self.assertEqual(self.a.got, [])
        self.assertEqual(lf._FRIENDS_LATER, {})

    def test_off(self):
        self.settings["friend_list_retry"] = False
        shared.set_remote(self.remote)
        self.down = 1
        self.assertEqual(lf.friend_frames(A), [])
        self.assertEqual(self.later, [])

    def test_a_new_lobby_connection_of_the_same_game(self):
        with mock.patch.object(lf, "_lobby_sent", {self.a.launch_id}), \
                mock.patch.object(lf, "_season_check_soon", lambda: None):
            lf.friend_frames(A)
            self.assertEqual(lf.enter_lobby_reply(self.a), [b"\x2e"])
            self.assertEqual(self.later, [])                 # the connection that has them
            again = S(A, self.a.launch_id)
            lf._live_sessions.clear()
            lf._live_sessions[id(again)] = again
            self.assertEqual(lf.enter_lobby_reply(again), [b"\x2e"])
            self.assertEqual(len(self.later), 1)
            self.later.pop()()
        self.assertEqual(count(again.got), [1])


class File(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir, self.path = d.name, os.path.join(d.name, "friends.json")
        friends.use_path(self.path)
        self.addCleanup(friends.use_path, None)
        friends.request(A, B)
        friends.answer(B, A, True)
        friends.note(A, name="Ay")

    def test_a_broken_file_uses_the_copy_and_is_kept(self):
        with open(self.path, "w", encoding="utf-8") as fh:
            fh.write('{"friends": {"4')
        friends.use_path(self.path)
        with open(self.path + ".bak", "w", encoding="utf-8") as fh:
            json.dump({"friends": {str(A): {str(B): 1}, str(B): {str(A): 1}}}, fh)
        self.assertEqual(friends.friends_of(A), [B])
        self.assertTrue([f for f in os.listdir(self.dir) if ".broken-" in f])

    def test_a_file_that_cannot_be_read_now_is_not_overwritten(self):
        friends.use_path(self.path)
        with mock.patch.object(friends, "open", side_effect=PermissionError("busy"), create=True):
            with self.assertRaises(OSError):
                friends.note(B, name="Bee")
        self.assertEqual(friends.friends_of(A), [B])

    def test_a_copy_is_kept(self):
        os.remove(self.path + ".bak")
        friends.note(B, name="Bee")
        with open(self.path + ".bak", encoding="utf-8") as fh:
            self.assertIn(str(B), json.load(fh)["friends"][str(A)])


class KeptFromAnOlderVersion(unittest.TestCase):
    """(Dec 22) The copy in memory outlives a hot reload: one kept from before the "blocks" part came made
    every friends list the regions asked for fail."""
    def test_a_kept_copy_without_a_part_gets_it(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        friends.use_path(os.path.join(d.name, "friends.json"))
        self.addCleanup(friends.use_path, None)
        friends.request(A, B)
        for part in friends.PARTS:
            friends._KEPT["doc"].pop(part, None)
            self.assertIn("blocks", friends.view(A), part)
        friends.request(A, B)
        self.assertTrue(friends.answer(B, A, True))


class Chat(unittest.TestCase):
    def strikes(self, doc):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        path = os.path.join(d.name, "s.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(doc, fh)
        return chat_filter.Strikes(path)

    def test_a_bad_strike_record_does_not_stop_the_chat(self):
        s = S(A)
        for doc in ([], {"acct:41": {"muted_until": None}}, {"acct:41": {"muted_until": "x"}}, {"acct:41": [1]}):
            with mock.patch.object(lf, "_chat_strikes", self.strikes(doc)):
                self.assertIsNone(lf._slur_check(s, "hello"), doc)
        muted = self.strikes({"acct:41": {"muted_until": time.time() + 600}})
        with mock.patch.object(lf, "_chat_strikes", muted):
            self.assertTrue(lf._slur_check(s, "hello"))

    def test_a_busy_match_worker_keeps_its_match_chat(self):
        link = types.SimpleNamespace(alive=True, status={"players": [{"l": "aa", "t": 1}, {"l": "bb", "fin": True}]})
        gone = types.SimpleNamespace(alive=False, status={"players": [{"l": "cc", "t": 0}]})
        r = types.SimpleNamespace(links={0: link, 1: gone}, ready=lambda: [])
        with mock.patch.object(lf, "_router", lambda: r):
            self.assertEqual(lf._worker_matches(), {"aa": (0, 1)})


if __name__ == "__main__":
    unittest.main()
