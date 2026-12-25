# SPDX-License-Identifier: AGPL-3.0-only
"""Match workers: each match link on its own thread, the UDP on another
(Nov 8: Nov 7 16-22 UTC, a player joining a worker match held
everyone's movement and shots for 300-600 ms, almost every minute: one
thread took every message in turn). And a worker still running older
workers.py code restarts itself once it's idle (login_flow.worker_status)."""
import os
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from ironsight_retail.protocol import Frame  # noqa: E402
from sightline_dev import matchstate, workers  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402


def wait_for(cond, timeout=3.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.01)
    return False


class Sess:
    def __init__(self, launch, account):
        self.launch_id, self.account_id, self.peer, self.lane = launch, account, ("1.2.3.4", 5), "primary"


class Threads(unittest.TestCase):
    def start(self, threaded=True):
        d = tempfile.mkdtemp()
        self.router = workers.Router(0, os.path.join(d, "w.sock"), [])
        self.router.start()
        self.addCleanup(self.router.close)
        self.seen, self.udp_at = [], []
        self.slow_done = threading.Event()

        def tcp(sess, frame):
            if frame.payload[:1] == b"\x99":
                time.sleep(0.6)                      # a slow frame: a player joining
                self.slow_done.set()
            self.seen.append((sess.account_id, frame.payload))
            return []
        tcp.closed = lambda sess: None

        def udp(sess, payload):
            self.udp_at.append((time.monotonic(), self.slow_done.is_set()))
            return []
        self.client = workers.WorkerClient(1, self.router.sock_path, tcp, udp)
        self.client.threaded = threaded
        self.client.status_fn = lambda: {"mode": 2, "map": 1001, "active": 1, "players": []}
        self.client.connect()
        threading.Thread(target=self.client.run, daemon=True).start()
        self.assertTrue(wait_for(lambda: self.router.ready()))

    def link(self, launch, account):
        self.router.assign(launch, 1, {"a": account, "mode": 2, "map": 1001})
        relay = self.router.tcp_route(Sess(launch, account), Frame(0, b"\x77" + bytes(14)), lambda p: None)
        relay.frame(Frame(0, b"\x77" + bytes(14)))
        return relay

    def test_a_slow_frame_holds_up_nobody_elses_movement_or_shots(self):
        self.start()
        a, b = bytes(range(16)), bytes(range(1, 17))
        ra, rb = self.link(a, 41), self.link(b, 42)
        self.assertTrue(wait_for(lambda: len(self.seen) == 2))
        ra.frame(Frame(0, b"\x99slow"))
        time.sleep(0.05)
        t0 = time.monotonic()
        self.router.udp_in(self.router.udp_route(b), b, 42, ("1.2.3.4", 9), b"\xc7move")
        rb.frame(Frame(0, b"\xf1shot"))
        self.assertTrue(wait_for(lambda: self.udp_at and (42, b"\xf1shot") in self.seen, 0.4))
        self.assertLess(self.udp_at[0][0] - t0, 0.3)
        self.assertFalse(self.udp_at[0][1])                  # before the slow frame was done
        self.assertTrue(wait_for(self.slow_done.is_set))

    def test_one_links_frames_stay_in_order(self):
        self.start()
        a = bytes(range(16))
        ra = self.link(a, 41)
        for k in range(20):
            ra.frame(Frame(0, b"\xf1" + bytes([k])))
        self.assertTrue(wait_for(lambda: len(self.seen) == 21))
        self.assertEqual([p[1] for _a, p in self.seen[1:]], list(range(20)))

    def test_the_old_way(self):
        self.start(threaded=False)
        a, b = bytes(range(16)), bytes(range(1, 17))
        ra, _rb = self.link(a, 41), self.link(b, 42)
        self.assertTrue(wait_for(lambda: len(self.seen) == 2))
        ra.frame(Frame(0, b"\x99slow"))
        time.sleep(0.05)
        self.router.udp_in(self.router.udp_route(b), b, 42, ("1.2.3.4", 9), b"\xc7move")
        self.assertTrue(wait_for(lambda: self.udp_at, 2.0))
        self.assertTrue(self.udp_at[0][1])                   # it waited for the slow frame


class CodeRestart(unittest.TestCase):
    class OldClient:                     # a worker still on the class it started with
        def __init__(self):
            self.sessions = {}

    class NewClient(OldClient):
        CODE_VERSION = lf.WORKERS_CODE_WANTED

    def setUp(self):
        self.saved = (lf.WORKER_INDEX, lf.match_settings, dict(lf._WORKER_IDLE), dict(matchstate.MATCH.players),
                      lf._WORKER["client"])
        lf.WORKER_INDEX = 1
        lf.match_settings = lambda: {}
        lf._WORKER_IDLE.clear()
        lf._WORKER["client"] = self.OldClient()
        matchstate.MATCH.players.clear()

    def tearDown(self):
        lf.WORKER_INDEX, lf.match_settings = self.saved[0], self.saved[1]
        lf._WORKER_IDLE.clear()
        lf._WORKER_IDLE.update(self.saved[2])
        matchstate.MATCH.players.clear()
        matchstate.MATCH.players.update(self.saved[3])
        lf._WORKER["client"] = self.saved[4]

    def test_old_code_restarts_once_idle(self):
        self.assertFalse(lf._worker_restart_due(now=1000.0))       # idle from now
        self.assertFalse(lf._worker_restart_due(now=1010.0))
        self.assertTrue(lf._worker_restart_due(now=1000.0 + lf.WORKER_RESTART_IDLE))

    def test_someone_sent_here_puts_it_off(self):
        lf._worker_restart_due(now=1000.0)
        lf._WORKER_IDLE["ctx"] = 1015.0
        self.assertFalse(lf._worker_restart_due(now=1021.0))
        self.assertFalse(lf._worker_restart_due(now=1015.0 + lf.WORKER_RESTART_IDLE + 1))   # idle again from then
        self.assertTrue(lf._worker_restart_due(now=1015.0 + 2 * lf.WORKER_RESTART_IDLE + 2))

    def test_new_code_or_setting_off(self):
        lf._WORKER["client"] = self.NewClient()
        lf._worker_restart_due(now=1000.0)
        self.assertFalse(lf._worker_restart_due(now=2000.0))
        # the module reloaded along with login_flow says nothing about the running client
        self.assertEqual(workers.CODE_VERSION, lf.WORKERS_CODE_WANTED)
        lf._WORKER["client"] = self.OldClient()
        lf.match_settings = lambda: {"worker_code_restart": False}
        lf._worker_restart_due(now=1000.0)
        self.assertFalse(lf._worker_restart_due(now=2000.0))

    def test_an_open_link_or_a_player_keeps_it_up(self):
        lf._WORKER["client"].sessions = {7: object()}
        lf._worker_restart_due(now=1000.0)
        self.assertFalse(lf._worker_restart_due(now=1000.0 + 5 * lf.WORKER_RESTART_IDLE))
        lf._WORKER["client"].sessions = {}
        self.assertFalse(lf._worker_restart_due(now=1000.0 + 6 * lf.WORKER_RESTART_IDLE))     # idle from now
        self.assertTrue(lf._worker_restart_due(now=1000.0 + 7 * lf.WORKER_RESTART_IDLE))

    def test_the_real_client_class_is_current(self):
        self.assertEqual(workers.WorkerClient.CODE_VERSION, lf.WORKERS_CODE_WANTED)

    def test_the_main_process_sends_nobody_to_a_restarting_worker(self):
        lf._WORKER_RESERVED.pop(1, None)
        m, _mp, _n, idle = lf._worker_view(1, {"active": 0, "restarting": True}, 0.0)
        self.assertEqual((m, idle), ("restarting", False))
        m, _mp, _n, idle = lf._worker_view(1, {"active": 0}, 0.0)
        self.assertTrue(idle)


if __name__ == "__main__":
    unittest.main()
