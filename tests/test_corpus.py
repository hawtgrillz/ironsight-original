# SPDX-License-Identifier: AGPL-3.0-only
"""The replay test set (Nov 18): one complete official
recording per mode in the server repo (tests/corpus/, from a player's 99
recordings) with the facts we read from it (expected.json). Two checks:
our tools still read each recording the same way, and the messages our
server builds for a mode have the official layout (GameModeInfo d0, the team
score 3e, FinishGame 51, the match and round timers)."""
import json
import os
from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sightline_dev.testpaths import CORPUS  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import protocol_diff as pd  # noqa: E402

from sightline_dev import login_flow, scp, snd, ctf, gungame  # noqa: E402

EXPECTED = os.path.join(CORPUS, "expected.json")
# the shared copy keeps expected.json but not the recordings themselves
HAVE_RECORDINGS = os.path.isfile(EXPECTED) and any(n.endswith(".rep") for n in os.listdir(CORPUS))


def load():
    with open(EXPECTED, encoding="utf-8") as fh:
        return json.load(fh)


def server_messages(name):
    return [q for k, _t, q in pd.rep_records(os.path.join(CORPUS, name)) if k == 0 and q]


@unittest.skipUnless(HAVE_RECORDINGS, "needs the replay test set (tests/corpus/*.rep)")
class Corpus(unittest.TestCase):
    def test_every_recording_reads_as_before(self):
        for name, want in load().items():
            with self.subTest(name):
                path = os.path.join(CORPUS, name)
                d = open(path, "rb").read()
                n = struct.unpack_from("<I", d, 24)[0]
                self.assertEqual(d[28:28 + n].decode("ascii"), want["map"])
                self.assertEqual(struct.unpack_from("<I", d, 28 + n)[0], want["mode"])
                recs = pd.rep_records(path)
                self.assertEqual(len(recs), want["records"])
                self.assertEqual(sum(1 for k, _t, q in recs if k == 0 and q), want["server"])

    def test_one_recording_per_mode_we_run(self):
        modes = {w["mode"] for w in load().values()}
        self.assertTrue({1, 2, 5, 14, 53, 55, 70} <= modes)

    def test_mode_info_layout(self):
        for name, want in load().items():
            mode = want["mode"]
            with self.subTest(name):
                if mode == scp.MODE:
                    ours = scp.mode_info()
                elif mode == snd.MODE:
                    ours = snd.mode_info()
                else:
                    ours = login_flow.bot_mode_info(mode, 0)
                    self.assertEqual(struct.unpack_from("<I", ours, 2)[0], want["match_ms"])
                self.assertIn(len(ours), want["d0_len"])
                self.assertEqual(ours[1], want["d0_mode"])

    def test_round_timers(self):
        for name, mod in (("scp_14_map01027.rep", scp), ("snd_05_map01025.rep", snd)):
            with self.subTest(name):
                official = [struct.unpack_from("<I", q, 10)[0] for q in server_messages(name) if q[0] == 0xD0]
                self.assertIn(struct.unpack_from("<I", mod.mode_info(), 10)[0], set(official))

    def test_team_score_and_finish_lengths(self):
        builders = {scp.MODE: scp.team_score_msg, ctf.MODE: ctf.team_score_msg, gungame.MODE: gungame.team_score_msg}
        for name, want in load().items():
            with self.subTest(name):
                if want["mode"] in builders:
                    self.assertIn(len(builders[want["mode"]]()), want["team_score_len"])
                self.assertIn(len(login_flow.finish_game(0, 1, 2)), want["finish_len"])


if __name__ == "__main__":
    unittest.main()
