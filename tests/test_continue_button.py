# SPDX-License-Identifier: AGPL-3.0-only
"""The lobby's Continue button after a finished match (Dec 18): f6 01 01 with the ExitGame 52 of a finished
player, and the button's Quick Match 41 (0x1402c56a0, the same bytes as Quick Play's 0x1401ecbf0) answered as any
Quick Play 41. Match setting "match_continue_button", default off."""

from pathlib import Path
import struct
import sys
import threading
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf, parties  # noqa: E402

A, B = 31, 32


class S:
    lane = "channel"

    def __init__(self, aid):
        self.account_id, self.launch_id = aid, bytes([aid]) * 16
        self.got = []

    def push(self, m):
        self.got.append(m)


def quick_match(modes, regions=()):
    """A 41 as both of the game's senders build it: the Team Separation bit, the modes, then the server list's
    entries (u32 count; name, u64, u8 each)."""
    out = b"\x41\x00" + bytes([len(modes)]) + bytes(modes) + struct.pack("<I", len(regions))
    for name in regions:
        out += bytes([len(name)]) + name.encode() + struct.pack("<QB", 0, 0)
    return out


class Flag(unittest.TestCase):
    def setUp(self):
        self.s = S(A)
        self.settings = {"match_continue_button": True}
        self.workers = set()
        for p in (mock.patch.object(lf, "match_settings", lambda: dict(self.settings)),
                  mock.patch.object(lf, "_worker_results_accounts", lambda: set(self.workers)),
                  mock.patch.object(lf, "_log_event", lambda ev, **kw: None)):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(lf._finished.discard, self.s.launch_id)
        self.addCleanup(lf._exit_seen.discard, self.s.launch_id)
        lf._finished.discard(self.s.launch_id)
        lf._exit_seen.discard(self.s.launch_id)

    def test_after_a_finished_match_here(self):
        lf._finished.add(self.s.launch_id)
        self.assertEqual(lf.continue_button(self.s), [b"\xf6\x01\x01"])

    def test_after_a_match_workers_finished_match(self):
        self.workers.add(A)
        self.assertEqual(lf.continue_button(self.s), [lf.CONTINUE_ON])
        lf._exit_seen.add(self.s.launch_id)          # its ExitGame already came: past the results
        self.assertEqual(lf.continue_button(self.s), [])

    def test_not_after_leaving_early_nor_off(self):
        self.assertEqual(lf.continue_button(self.s), [])
        lf._finished.add(self.s.launch_id)
        self.settings["match_continue_button"] = False
        self.assertEqual(lf.continue_button(self.s), [])

    def test_no_f6_00(self):
        # f6 00 would overwrite the modes the game keeps for the button; only f6 01 01 goes out
        lf._finished.add(self.s.launch_id)
        self.assertTrue(all(m[:2] != b"\xf6\x00" for m in lf.continue_button(self.s)))


class TheButtonsQuickMatch(unittest.TestCase):
    def read(self, p):
        """What quick_match_enter_room takes from a 41: the modes and the region's place."""
        got = {}

        class Stop(Exception):
            pass

        def pick(modes):
            got["modes"] = list(modes)
            raise Stop

        with mock.patch.object(lf, "request_region", lambda p, at: got.setdefault("region_at", at) and None), \
                mock.patch.object(lf, "pick_quick_mode", pick):
            try:
                lf.quick_match_enter_room(S(A), p)
            except Stop:
                pass
        return got

    def test_read_as_a_quick_play(self):
        self.assertEqual(self.read(quick_match([1, 14, 5], ["EU"])), {"modes": [1, 14, 5], "region_at": 3 + 3 + 4})


class PartyLeader(unittest.TestCase):
    def setUp(self):
        parties.reset()
        self.addCleanup(parties.reset)
        self.addCleanup(self._cancel_timers)
        self.s = {a: S(a) for a in (A, B)}
        for p in (mock.patch.object(lf, "_channel_sessions", lambda: list(self.s.values())),
                  mock.patch.object(lf, "match_settings", lambda: {"parties": True, "match_continue_button": True}),
                  mock.patch.object(lf, "progress_state", lambda aid, cached_only=False: None),
                  mock.patch.object(lf, "_worker_match_accounts", lambda: set()),
                  mock.patch.object(lf, "_worker_results_accounts", lambda: set()),
                  mock.patch.object(lf, "_log_event", lambda ev, **kw: None),
                  mock.patch.dict(lf._account_handle, {A: "Alpha", B: "Bravo"})):
            p.start()
            self.addCleanup(p.stop)
        lf.party_msg(self.s[A], b"\xe2" + struct.pack("<I", B) + parties.wstr8(""))
        lf.party_msg(self.s[B], b"\xe3" + struct.pack("<HI", parties.ACCEPT, A))
        self.s[B].got.clear()

    @staticmethod
    def _cancel_timers():
        for t in threading.enumerate():
            if isinstance(t, threading.Timer):
                t.cancel()

    def test_the_leaders_continue_takes_the_members(self):
        calls = []
        self.addCleanup(lf._PARTY_QUEUE.pop, A, None)
        self.addCleanup(lf._PARTY_PULLED.pop, A, None)
        self.addCleanup(lf._KEEP.pop, "party_enter_users", None)
        with mock.patch.object(lf, "quick_match_enter_room", lambda s, p: (calls.append((s.account_id, p)), [])[1]):
            p = quick_match([1, 14], ["EU"])
            lf.party_follow(self.s[A], p, lambda s: [])
            self.assertEqual(calls, [(B, p)])                      # the member gets the leader's own 41
            self.assertEqual(lf._PARTY_QUEUE[A][0], p)             # kept for a late joiner, as any 41
            calls.clear()
            lf.party_follow(self.s[B], p, lambda s: [])            # a member's 41 takes nobody along
            self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
