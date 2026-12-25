# SPDX-License-Identifier: AGPL-3.0-only
"""Close watch (Nov 22): every datagram the server sends a watched account is logged (udp_sent), not one in
lanes.UDP_SENT_LOG_EVERY; login_flow._watch_tick takes the list from match settings "watch_accounts"."""

from __future__ import annotations

import os
import socket
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ironsight_retail.relay_identity import (  # noqa: E402
    RelayDirection,
    UDPEnvelopeMode,
    encode_udp_datagram,
)
from sightline_dev import lanes  # noqa: E402
from tests.test_e2e import ServerCase  # noqa: E402


class WatchedDatagrams(ServerCase):
    def setUp(self):
        super().setUp()
        old_every, old_watch = lanes.UDP_SENT_LOG_EVERY, lanes.WATCH_ACCOUNTS
        self.addCleanup(setattr, lanes, "UDP_SENT_LOG_EVERY", old_every)
        self.addCleanup(setattr, lanes, "WATCH_ACCOUNTS", old_watch)
        lanes.UDP_SENT_LOG_EVERY = 30
        # (Dec 9 ship flake) a login_flow loop thread left by an earlier test runs _watch_tick every 5 s and put
        # WATCH_ACCOUNTS back to the settings' (empty) set mid-test: hold its clock while this runs
        lf = sys.modules.get("sightline_dev.login_flow")
        if lf is not None and hasattr(lf, "_watch_at"):
            held = lf._watch_at[0]
            self.addCleanup(lf._watch_at.__setitem__, 0, held)
            lf._watch_at[0] = float("inf")

    def player(self, name):
        cred = self.client.register(name, f"pw-{name}-12345", name.title()).credential
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.settimeout(5)
        self.addCleanup(sock.close)
        return cred, os.urandom(16), sock

    def send(self, player, first, n):
        cred, epoch, sock = player
        for seq in range(first, first + n):
            sock.sendto(encode_udp_datagram(cred, seq, RelayDirection.CLIENT_TO_SERVER, b"ping%d" % seq,
                                            mode=UDPEnvelopeMode.ENCRYPTED_V2, nonce_epoch=epoch),
                        ("127.0.0.1", self.udp.port))
            sock.recvfrom(65535)
        return self.wait_for("udp_datagram")[-1]["account"]

    def test_only_a_sample_without_a_watch(self):
        self.send(self.player("ann"), 1, 5)
        self.assertLessEqual(len(self.events("udp_sent")), 1)

    def test_every_reply_to_a_watched_account(self):
        bob, cy = self.player("bob"), self.player("cyril")
        bob_id = self.send(bob, 1, 1)
        self.send(cy, 1, 1)
        before = len(self.events("udp_sent"))
        lanes.WATCH_ACCOUNTS = frozenset({bob_id})
        self.send(bob, 2, 5)
        self.send(cy, 2, 5)                          # not watched: still one in 30 at most
        self.wait_for("udp_sent", before + 5)        # the line is written just after the reply goes out
        time.sleep(0.2)
        sent = self.events("udp_sent")[before:]
        # bob's 5, and at most one of cyril's: the 1-in-30 sample counts the server's sends, which earlier
        # tests in the same run move on, so it can land on one of theirs (the Dec 9 ship flake)
        self.assertIn(len(sent), (5, 6))


class WatchTick(unittest.TestCase):
    def test_settings_list_becomes_the_lanes_set(self):
        from sightline_dev import login_flow
        old = lanes.WATCH_ACCOUNTS
        self.addCleanup(setattr, lanes, "WATCH_ACCOUNTS", old)
        self.addCleanup(login_flow._watch_at.__setitem__, 0, 0.0)
        with mock.patch.object(login_flow, "match_settings", return_value={"watch_accounts": [12, "34", "x"]}):
            login_flow._watch_at[0] = 0.0
            login_flow._watch_tick(now=1e9)
        self.assertEqual(lanes.WATCH_ACCOUNTS, frozenset({12, 34}))
        with mock.patch.object(login_flow, "match_settings", return_value={}):
            login_flow._watch_tick(now=1e9 + 1)          # within WATCH_CHECK_SECONDS: not read again
            self.assertEqual(lanes.WATCH_ACCOUNTS, frozenset({12, 34}))
            login_flow._watch_tick(now=1e9 + 10)
        self.assertEqual(lanes.WATCH_ACCOUNTS, frozenset())


if __name__ == "__main__":
    unittest.main()
