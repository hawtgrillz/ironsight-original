# SPDX-License-Identifier: AGPL-3.0-only
"""A party in the Quick Play waiting room: every member's list holds the whole party, whichever message comes last, and one
mode is picked for all of them (a player)."""

from pathlib import Path
import struct
import sys
import threading
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ironsight_retail.protocol import Frame  # noqa: E402
from sightline_dev import login_flow, matchstate, parties  # noqa: E402

SETTINGS = {"standby_seconds": 30, "bots_per_team": 3, "map": 1001, "parties": True}


def quick_match(mode):
    return bytes([0x41, 0, 1, mode]) + bytes.fromhex("01000000036e6165000000000000000000")


class FakeSession:
    peer = None

    def __init__(self, n):
        self.launch_id, self.account_id, self.got = bytes([64 + n]) * 16, 9000 + n, []

    def push(self, m):
        self.got.append(bytes(m))


class FakeStore:
    class Account:
        def __init__(self, aid):
            self.handle = f"Mate{aid - 9000}"

    def get_account(self, aid):
        return self.Account(aid)


class PartyList(unittest.TestCase):
    def setUp(self):
        lf = login_flow
        self.store = lf._KEEP.get("store")           # the handler made below keeps its accounts here, for every later test too
        self.saved = {k: getattr(lf, k) for k in ("match_settings", "set_map", "_session_of", "_handle", "_worker_match_accounts")}
        self.dicts = [(d, dict(d)) for d in (lf._QP, lf._standby_started, lf._PARTY_QUEUE, lf._PARTY_PULLED,
                                             lf._PARTY_MODE, lf._match_mode, matchstate.MATCH.players)]
        for d, _was in self.dicts:
            d.clear()
        self.all = [FakeSession(i) for i in (1, 2, 3)]
        lf.match_settings = lambda: SETTINGS
        lf.set_map = lambda m: None
        lf._session_of = lambda a: next((s for s in self.all if s.account_id == a), None)
        lf._handle = lambda a: f"Mate{a - 9000}"
        for s in self.all[1:]:
            parties.invite(self.all[0].account_id, s.account_id)
            parties.accept(s.account_id, self.all[0].account_id, limit=4)
        self.assertEqual(len(parties.members(self.all[0].account_id)), 3)
        self.handler = lf.make_login_handler(FakeStore())

    def tearDown(self):
        for t in threading.enumerate():
            if isinstance(t, threading.Timer):
                t.cancel()
        for s in reversed(self.all):
            parties.leave(s.account_id)
        for d, was in self.dicts:
            d.clear()
            d.update(was)
        for k, v in self.saved.items():
            setattr(login_flow, k, v)
        login_flow._KEEP["store"] = self.store

    def send(self, s, body):
        for m in self.handler(s, Frame(0, body)):
            s.push(m)

    def names(self, s):
        """Who is in each list this one's game was sent, in order (its list is emptied at every one)."""
        return [[i for i in (1, 2, 3) if f"Mate{i}".encode("utf-16le") in m] for m in s.got if m[:1] == b"\x3d"]

    def test_the_first_list_has_the_whole_party(self):
        self.send(self.all[0], quick_match(1))
        for s in self.all:
            self.assertEqual(self.names(s)[0], [1, 2, 3])

    def test_the_leader_is_the_master(self):
        self.send(self.all[0], quick_match(1))
        for s in self.all:
            self.assertIn("Mate1".encode("utf-16le"), next(m for m in s.got if m[:1] == b"\x38"))

    def test_the_last_list_has_the_whole_party(self):
        self.send(self.all[0], quick_match(1))
        self.send(self.all[0], b"\x46")
        time.sleep(1.3)                               # the second list, a second after the first
        for s in self.all:
            self.assertGreater(len(self.names(s)), 2)
            self.assertEqual(self.names(s)[-1], [1, 2, 3])

    def test_a_mate_still_in_a_match_is_not_listed(self):
        login_flow._worker_match_accounts = lambda: {9003}
        self.send(self.all[0], quick_match(1))
        self.assertEqual(self.names(self.all[0])[0], [1, 2])

    def test_someone_alone_sees_only_themselves(self):
        for s in self.all[1:]:
            parties.leave(s.account_id)
        self.send(self.all[0], quick_match(1))
        self.assertEqual(self.names(self.all[0])[0], [1])

    def test_random_match_is_one_mode_for_all(self):
        for _ in range(12):
            login_flow._QP.clear()
            self.send(self.all[0], quick_match(66))
            self.assertEqual(len({login_flow._match_mode[s.launch_id] for s in self.all}), 1)


if __name__ == "__main__":
    unittest.main()
