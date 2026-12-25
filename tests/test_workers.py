# SPDX-License-Identifier: AGPL-3.0-only
"""Several matches at once (Nov 1, the owner): the main process relays a launch's match link and UDP to
a match worker over a local socket (sightline_dev/workers.py), and the lobby
picks where each player plays (login_flow._worker_for)."""
import os
import socket
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from ironsight_retail.protocol import Frame  # noqa: E402
from sightline_dev import lanes, workers  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402


def wait_for(cond, timeout=3.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


class Framing(unittest.TestCase):
    def test_a_message_round_trip(self):
        a, b = socket.socketpair()
        self.addCleanup(a.close)
        self.addCleanup(b.close)
        a.sendall(workers.pack(workers.K_TCP, {"c": 7, "f": 2}, b"\x77abc"))
        kind, header, payload = workers.read_message(b)
        self.assertEqual((kind, header, payload), (workers.K_TCP, {"c": 7, "f": 2}, b"\x77abc"))

    def test_the_other_side_closing_ends_the_read(self):
        a, b = socket.socketpair()
        a.close()
        with self.assertRaises(EOFError):
            workers.read_message(b)
        b.close()


class Sess:
    def __init__(self, launch, account):
        self.launch_id, self.account_id, self.peer, self.lane = launch, account, ("1.2.3.4", 5), "primary"


class Relay(unittest.TestCase):
    """A router with no worker processes of its own and a WorkerClient in a
    thread standing in for worker 1."""

    def setUp(self):
        d = tempfile.mkdtemp()
        self.router = workers.Router(0, os.path.join(d, "w.sock"), [])
        self.router.start()
        self.addCleanup(self.router.close)
        self.seen, self.udp_seen, self.closed = [], [], []

        def tcp(sess, frame):
            self.seen.append((sess.launch_id, sess.account_id, frame.payload))
            return [b"\x77" + b"reply"]
        tcp.closed = lambda sess: self.closed.append(sess.launch_id)

        def udp(sess, payload):
            self.udp_seen.append((sess.launch_id, payload))
            return [b"\xc7back"]
        self.client = workers.WorkerClient(1, self.router.sock_path, tcp, udp)
        self.client.status_fn = lambda: {"mode": 2, "map": 1001, "active": 1, "players": []}
        self.client.connect()
        threading.Thread(target=self.client.run, daemon=True).start()
        self.assertTrue(wait_for(lambda: self.router.ready()))

    def test_the_match_link_and_udp_go_to_the_worker(self):
        launch = bytes(range(16))
        self.assertTrue(self.router.assign(launch, 1, {"a": 42, "mode": 2, "map": 1001}))
        self.assertEqual(self.router.worker_of(launch), 1)
        out = []
        # the lobby connection's first frame (not 77) stays here
        self.assertIsNone(self.router.tcp_route(Sess(launch, 42), Frame(0, b"\x26\x01"), out.append))
        relay = self.router.tcp_route(Sess(launch, 42), Frame(0, b"\x77" + bytes(14)), out.append)
        self.assertIsNotNone(relay)
        relay.frame(Frame(0, b"\x77" + bytes(14)))
        self.assertTrue(wait_for(lambda: out))
        self.assertEqual(bytes(out[0]), b"\x77reply")
        self.assertEqual(self.seen[0][:2], (launch, 42))
        # UDP both ways
        sent = []
        self.router.udp_push = lambda l, p: sent.append((l, p))
        link = self.router.udp_route(launch)
        self.router.udp_in(link, launch, 42, ("1.2.3.4", 9), b"\xc7hi")
        self.assertTrue(wait_for(lambda: sent))
        self.assertEqual(sent[0], (launch, b"\xc7back"))
        # closing the relay closes it in the worker
        relay.close()
        self.assertTrue(wait_for(lambda: self.closed))
        self.assertEqual(self.closed, [launch])

    def test_status_and_unassign(self):
        st = dict(self.router.ready())[1]
        self.assertEqual((st["mode"], st["map"], st["w"]), (2, 1001, 1))
        launch = b"\x01" * 16
        self.router.assign(launch, 1, {"a": 7, "mode": 2})
        self.router.unassign_account(7)
        self.assertIsNone(self.router.worker_of(launch))
        self.assertIsNone(self.router.udp_route(launch))

    def test_a_later_launch_of_the_account_replaces_the_earlier(self):
        self.router.assign(b"\x01" * 16, 1, {"a": 7, "mode": 2})
        self.router.assign(b"\x02" * 16, 1, {"a": 7, "mode": 2})
        self.assertIsNone(self.router.worker_of(b"\x01" * 16))
        self.assertEqual(self.router.worker_of(b"\x02" * 16), 1)

    def test_the_hop_is_measured_both_ways(self):
        """Nov 5: how long packets spend between the main process and
        a worker (in, the worker's own time, out), TCP and UDP."""
        launch = bytes(range(16))
        self.router.assign(launch, 1, {"a": 42, "mode": 2, "map": 1001})
        out, sent = [], []
        relay = self.router.tcp_route(Sess(launch, 42), Frame(0, b"\x77" + bytes(14)), out.append)
        relay.frame(Frame(0, b"\x77" + bytes(14)))
        self.router.udp_push = lambda l, p: sent.append((l, p))
        self.router.udp_in(self.router.udp_route(launch), launch, 42, ("1.2.3.4", 9), b"\xc7hi")
        self.assertTrue(wait_for(lambda: out and sent))
        link = self.router.links[1]
        main = link.hops.take()
        self.assertEqual({k: v["n"] for k, v in main.items()}, {"out_tcp": 1, "out_udp": 1})
        self.assertTrue(wait_for(lambda: len(self.client.hops.samples) == 4))
        worker = self.client.hops.take()
        self.assertEqual(sorted(worker), ["busy_tcp", "busy_udp", "in_tcp", "in_udp"])
        for side in (main, worker):
            for v in side.values():
                self.assertGreaterEqual(v["p50"], 0)
                self.assertLess(v["max"], 1000)
        self.assertEqual(link.hops.take(), {})          # taken: starts again

    def test_hop_stats(self):
        h = workers.HopStats()
        for ms in range(1, 101):
            h.add("in_tcp", float(ms))
        h.since_stamp("in_udp", {})                     # an old main process's message: no stamp
        h.since_stamp("in_udp", {"t": 10.0}, now=10.25)
        got = h.take()
        self.assertEqual(got["in_tcp"], {"n": 100, "p50": 51.0, "p95": 96.0, "p99": 100.0, "max": 100.0})
        self.assertEqual(got["in_udp"]["n"], 1)
        self.assertAlmostEqual(got["in_udp"]["max"], 250.0, places=1)
        self.assertFalse(h.due())

    def test_messages_for_the_lobby(self):
        got = []
        self.router.on_message = lambda i, k, h, p: got.append((i, k, h, p))
        self.client.send(workers.K_E1, {"a": 5, "l": "00" * 16}, b"\xe1xyz")
        self.assertTrue(wait_for(lambda: got))
        self.assertEqual(got[0], (1, workers.K_E1, {"a": 5, "l": "00" * 16}, b"\xe1xyz"))


class FakeRouter:
    def __init__(self, ready):
        self._ready = ready

    def ready(self):
        return list(self._ready)


class Matchmaking(unittest.TestCase):
    """Where a player queueing for a mode plays."""

    def setUp(self):
        saved = (lanes.ROUTER, lf._p0_match, lf._match_full, dict(lf._WORKER_RESERVED))
        lf._WORKER_RESERVED.clear()

        def restore():
            lanes.ROUTER, lf._p0_match, lf._match_full = saved[:3]
            lf._WORKER_RESERVED.clear()
            lf._WORKER_RESERVED.update(saved[3])
        self.addCleanup(restore)
        lf._match_full = lambda launch, aid=None: 0

    def where(self, here, ready, mode=2):
        lf._p0_match = lambda launch, aid: here
        lanes.ROUTER = FakeRouter(ready)
        return lf._worker_for(b"L" * 16, 9, mode)

    def test_no_workers_plays_here(self):
        lanes.ROUTER = None
        lf._p0_match = lambda launch, aid: (True, 1)
        self.assertIsNone(lf._worker_for(b"L" * 16, 9, 2))

    def test_this_process_free_plays_here(self):
        self.assertIsNone(self.where((False, None), [(1, {"active": 0})]))

    def test_the_match_here_in_this_mode_is_joined(self):
        self.assertIsNone(self.where((True, 2), [(1, {"active": 0})]))

    def test_another_mode_here_goes_to_a_free_worker(self):
        self.assertEqual(self.where((True, 1), [(1, {"active": 0}), (2, {"active": 0})]), (1, None))

    def test_a_workers_match_of_this_mode_is_joined_first(self):
        ready = [(1, {"active": 0}), (2, {"active": 3, "mode": 2, "map": 1009, "cap": 8})]
        self.assertEqual(self.where((False, None), ready), (2, 1009))

    def test_a_full_workers_match_is_not_joined(self):
        full = {"active": 8, "mode": 2, "map": 1009}
        self.assertEqual(self.where((True, 1), [(1, full), (2, {"active": 0})]), (2, None))

    def test_a_place_just_handed_out_counts(self):
        # worker 1 was just given a Free For All on Dam; it hasn't reported a player yet
        lf._worker_reserve(1, 2, 1009)
        self.assertEqual(self.where((True, 1), [(1, {"active": 0}), (2, {"active": 0})]), (1, 1009))
        # ...and a Search and Destroy queue goes to the other worker
        self.assertEqual(self.where((True, 1), [(1, {"active": 0}), (2, {"active": 0})], mode=5), (2, None))

    def test_a_custom_rooms_match_here_is_never_joined(self):
        # Nov 7, a player: Quick Play players went into their custom
        # room's match, password and all
        saved = lf._private_match_here
        self.addCleanup(setattr, lf, "_private_match_here", saved)
        lf._private_match_here = lambda launch=None: True
        self.assertEqual(self.where((True, 2), [(1, {"active": 0})]), (1, None))

    def test_a_custom_rooms_match_in_a_worker_is_never_joined(self):
        room = {"active": 2, "mode": 2, "map": 1009, "cap": 8, "private": True}
        self.assertEqual(self.where((True, 1), [(1, room), (2, {"active": 0})]), (2, None))
        lf._worker_reserve(3, 2, 1004)
        lf._WORKER_RESERVED[3]["private"] = True          # a room just sent there
        self.assertEqual(self.where((True, 1), [(3, {"active": 0}), (2, {"active": 0})]), (2, None))

    def test_a_finished_match_counts_as_free(self):
        self.assertEqual(self.where((True, 1), [(1, {"active": 4, "over": True, "mode": 1})]), (1, None))

    def test_a_place_handed_out_before_the_end_doesnt_keep_its_map(self):
        # Nov 9, a player: Cruise four times in a row. A place given
        # in worker 2's Cruise just before it ended kept it "Cruise" for
        # every later queuer.
        self.addCleanup(lf._WORKER_OVER_SEEN.clear)
        lf._WORKER_OVER_SEEN.clear()
        playing = {"active": 9, "mode": 1, "map": 1020}
        self.assertEqual(self.where((True, 5), [(2, playing)], mode=1), (2, 1020))
        lf._worker_reserve(2, 1, 1020)                    # placed 6 s before the end
        over = {"active": 9, "mode": 1, "map": 1020, "over": True}
        self.assertEqual(self.where((True, 5), [(2, over)], mode=1), (2, None))     # free: a new map
        lf._worker_reserve(2, 1, 1031)                    # the next one's vote: Rust
        self.assertEqual(self.where((True, 5), [(2, over)], mode=1), (2, 1031))     # the others follow it
        self.assertEqual(lf._WORKER_RESERVED[2]["map"], 1031)

    def test_a_party_goes_where_its_mate_went(self):
        saved = (lf.parties.members, lf.parties_on)
        lf.parties.members = lambda aid: [9, 10]
        lf.parties_on = lambda: True
        try:
            lf._PLACED[10] = (time.monotonic(), (2, 1009))
            self.assertEqual(self.where((False, None), [(1, {"active": 0}), (2, {"active": 1, "mode": 2, "map": 1009})]),
                             (2, 1009))
            lf._PLACED[10] = (time.monotonic(), None)        # the mate went into this process's match
            self.assertIsNone(self.where((True, 1), [(1, {"active": 0})]))
        finally:
            lf.parties.members, lf.parties_on = saved
            lf._PLACED.pop(10, None)

    def test_a_worker_match_keeps_one_map(self):
        """Nov 6: three countdowns ended together; each
        found worker 1 free and went there with its own map (1004, 1007,
        1027). The worker played 1027 and two players stood in the sky."""
        lanes.ROUTER = FakeRouter([(1, {"active": 0}), (2, {"active": 0})])
        self.assertEqual(lf._worker_map_for(1, 1, 1004), 1004)          # free: the map asked for
        lf._worker_reserve(1, 1, 1027)                                     # the first one is sent: Paloo
        self.assertEqual(lf._worker_map_for(1, 1, 1004), 1027)          # the next one gets Paloo too
        self.assertEqual(lf._worker_map_for(1, 1, 1007), 1027)
        self.assertIsNone(lf._worker_map_for(1, 53, 1018))               # another mode: not there
        self.assertEqual(lf._worker_map_for(2, 53, 1018), 1018)          # the other worker is free
        # a match already being played there keeps its map as well
        lanes.ROUTER = FakeRouter([(1, {"active": 4, "mode": 1, "map": 1009})])
        lf._WORKER_RESERVED.clear()
        self.assertEqual(lf._worker_map_for(1, 1, 1004), 1009)

    def test_a_mate_in_another_modes_match_is_not_followed(self):
        """Nov 6, a player: searched Team Deathmatch only while their
        party mate was in a Capture the Flag here; they were given the CTF, then
        followed the mate into a worker's TDM with their game set up as CTF."""
        saved = (lf.parties.members, lf.parties_on)
        lf.parties.members = lambda aid: [9, 10]
        lf.parties_on = lambda: True
        try:
            tdm_worker = [(1, {"active": 2, "mode": 1, "map": 1001, "cap": 12}), (2, {"active": 0})]
            # the mate is in this process's Capture the Flag: a TDM search goes to the worker's TDM
            lf._PLACED[10] = (time.monotonic(), None, 53)
            self.assertEqual(self.where((True, 53), tdm_worker, mode=1), (1, 1001))
            # the mate is in worker 1's TDM: a CTF search doesn't follow them there
            lf._PLACED[10] = (time.monotonic(), (1, 1001), 1)
            self.assertIsNone(self.where((True, 53), tdm_worker, mode=53))
            # ...and a TDM search does
            self.assertEqual(self.where((False, None), tdm_worker, mode=1), (1, 1001))
            lf._PLACED[10] = (time.monotonic(), None, 1)       # the mate is in this process's TDM
            self.assertIsNone(self.where((True, 1), tdm_worker, mode=1))
        finally:
            lf.parties.members, lf.parties_on = saved
            lf._PLACED.pop(10, None)

    def test_a_placement_from_before_the_mode_was_kept_is_followed(self):
        saved = (lf.parties.members, lf.parties_on)
        lf.parties.members = lambda aid: [9, 10]
        lf.parties_on = lambda: True
        try:
            lf._PLACED[10] = (time.monotonic() - 1, (2, 1009))
            self.assertEqual(self.where((False, None), [(1, {"active": 0}), (2, {"active": 1, "mode": 2, "map": 1009})]),
                             (2, 1009))
        finally:
            lf.parties.members, lf.parties_on = saved
            lf._PLACED.pop(10, None)

    def test_switched_off(self):
        saved = lf.match_settings
        lf.match_settings = lambda: {"match_workers": False}
        try:
            self.assertIsNone(self.where((True, 1), [(1, {"active": 0})]))
        finally:
            lf.match_settings = saved


class QuickPlayRoom(unittest.TestCase):
    """With match workers, the Quick Play room keeps the player's own mode
    when another mode's match is on (Nov 1: queued TDM, got a
    running SND with their game set up for TDM)."""

    def setUp(self):
        saved = (lanes.ROUTER, lf._running_mode, lf._worker_for, lf.pick_quick_mode)
        self.addCleanup(lambda: (setattr(lanes, "ROUTER", saved[0]), setattr(lf, "_running_mode", saved[1]),
                                 setattr(lf, "_worker_for", saved[2]), setattr(lf, "pick_quick_mode", saved[3])))
        lf._running_mode = lambda launch: 5            # a Search and Destroy is on
        lf.pick_quick_mode = lambda modes: modes[0]

    def room_mode(self, modes):
        s = Sess(b"Q" * 16, 4242)
        p = bytes([0x41, 0, len(modes)]) + bytes(modes) + b"\x01\x00\x00\x00\x03deu"
        out = lf.quick_match_enter_room(s, p)
        room = next(m for m in out if m[:1] == b"\x41")
        lf._match_mode.pop(s.launch_id, None)
        return room[7]

    def test_a_free_worker_keeps_the_players_mode(self):
        lf._worker_for = lambda launch, aid, mode: (1, None)
        self.assertEqual(self.room_mode([1]), 1)

    def test_no_worker_keeps_the_searched_mode(self):
        # (Dec 11: put players into a running match of a mode they hadn't ticked) the room keeps TDM and
        # waits (other_mode_wait); with other_mode_wait off it joins the running mode as before
        lf._worker_for = lambda launch, aid, mode: None
        self.assertEqual(self.room_mode([1]), 1)
        saved = lf.match_settings
        self.addCleanup(setattr, lf, "match_settings", saved)
        lf.match_settings = lambda: dict(saved(), other_mode_wait=False)
        self.assertEqual(self.room_mode([1]), 5)

    def test_every_slot_busy_keeps_the_searched_mode(self):
        # Nov 7, a player: queued TDM, got a Search and Destroy room
        lanes.ROUTER = FakeRouter([(1, {"active": 4, "mode": 14, "map": 1001})])
        lf._worker_for = lambda launch, aid, mode: None
        self.assertEqual(self.room_mode([1]), 1)          # waits for a slot (other_mode_wait)

    def test_a_custom_rooms_match_doesnt_set_the_mode(self):
        saved = lf._private_match_here
        self.addCleanup(setattr, lf, "_private_match_here", saved)
        lf._private_match_here = lambda launch=None: True
        lf._worker_for = lambda launch, aid, mode: None
        self.assertEqual(self.room_mode([1]), 1)        # not the room's Search and Destroy

    def test_the_running_mode_ticked_is_joined(self):
        lf._worker_for = lambda launch, aid, mode: (1, None)
        self.assertEqual(self.room_mode([1, 5]), 5)


class WorkerSide(unittest.TestCase):
    def test_a_ctx_sets_the_players_mode_and_a_new_matchs_map(self):
        launch = b"\x09" * 16
        saved_index, saved_map = lf.WORKER_INDEX, dict(lf._MAP_OVERRIDE)
        lf.WORKER_INDEX = 3
        try:
            lf._worker_ctx(launch, {"a": 77, "mode": 5, "region": "deu", "handle": "Tester", "map": 1013})
            self.assertEqual(lf._match_mode[launch], 5)
            self.assertEqual(lf._region[77], "deu")
            self.assertEqual(lf._account_handle[77], "Tester")
            self.assertEqual(lf.current_map(), 1013)
            lobby = lf._WORKER_LOBBY[launch]
            self.assertIn(lobby, lf._channel_sessions())       # pushes for the lobby find it
        finally:
            lf.WORKER_INDEX = saved_index
            lf._MAP_OVERRIDE.clear()
            lf._MAP_OVERRIDE.update(saved_map)
            gone = lf._WORKER_LOBBY.pop(launch, None)
            lf._live_sessions.pop(id(gone), None)
            lf._match_mode.pop(launch, None)


class RelayedPing(unittest.TestCase):
    """Nov 3: a worker has no socket of the player's own, so Tab showed 30 ms
    for everyone in a worker match."""

    def test_the_main_process_sends_each_relayed_players_ping(self):
        a, b = b"\x01" * 16, b"\x02" * 16
        told = []

        class R:
            assigned = {a: 1, b: 2}

            def tell(self, launch, kind, header=None, payload=b""):
                told.append((launch, kind, header))
                return True
        saved = (lanes.ROUTER, lf.WORKER_INDEX, lanes.tcp_rtt_ms, dict(lf._RTT_PUMP))
        self.addCleanup(lambda: (setattr(lanes, "ROUTER", saved[0]), setattr(lf, "WORKER_INDEX", saved[1]),
                                 setattr(lanes, "tcp_rtt_ms", saved[2]), lf._RTT_PUMP.update(saved[3])))
        lanes.ROUTER, lf.WORKER_INDEX = R(), 0
        lanes.tcp_rtt_ms = lambda launch: {a: 131.26, b: None}[launch]
        lf._RTT_PUMP["at"] = 0.0
        lf._worker_rtt_pump()
        self.assertEqual(told, [(a, workers.K_CALL, {"call": "rtt", "ms": 131.3})])
        lf._worker_rtt_pump()                                   # not again within RTT_PUMP_EVERY
        self.assertEqual(len(told), 1)

    def test_a_worker_uses_it(self):
        launch = b"\x03" * 16
        self.addCleanup(lf._RELAYED_RTT.pop, launch, None)
        self.assertEqual(lf._ping_of(launch), 30)               # nothing known: the old fallback
        lf.worker_message(workers.K_CALL, {"l": launch.hex(), "call": "rtt", "ms": 131.3}, b"")
        self.assertEqual(lf._ping_of(launch), 131)
        self.assertEqual(lf._tcp_info(launch)["rtt_ms"], 131.3)
        lf._RELAYED_RTT[launch] = (131.3, time.monotonic() - lf.RELAYED_RTT_FRESH - 1)
        self.assertEqual(lf._ping_of(launch), 30)               # stale


if __name__ == "__main__":
    unittest.main()
