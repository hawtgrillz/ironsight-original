# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 17, a player (the test server): a report.
Front Line's end is its old one again by default: the round result c6 (byte 11 = 0, the game's own round board), then
the victory screen END_SECONDS later and 3b 10 FINAL_SECONDS after it, so the FinishGame (scp_pump on the 3b 10)
comes as before. Match setting "frn_score_end": true = an earlier change's end."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf  # noqa: E402
from sightline_dev import frn  # noqa: E402
try:  # the round thread off
    from quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401
except ImportError:
    from tests.quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401

scp = lf.scp
# test server's settings with which a player's match ended (Dec 17)
BUG_HUNTERS = {"scp_last_round_result": True, "scp_final_result_seconds": 1.0, "scp_capture_end_round": False}


class FrontLineEnd(unittest.TestCase):
    def setUp(self):
        self.settings = dict(BUG_HUNTERS)
        p = mock.patch.object(lf, "match_settings", lambda: dict(self.settings))
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(scp.reset)
        for k in ("finished", "paused"):
            self.addCleanup(lf.bots._STATE.__setitem__, k, lf.bots._STATE.get(k))
        scp.S.clear()
        scp.S.update(phase="live", round=1, score={0: 0, 1: 0}, win=1, map=1021, mode=scp.FRN_MODE)

    def timeline(self):
        first = frn._finish(0, 100.0, scp.REASON_NONE)
        seen = [(0.0, m) for m in first if m[:1] in (b"\x3b", b"\xc6")]
        for k in range(1, 200):
            now = 100.0 + k * 0.05
            for m in frn.tick([], None, None, now=now):
                seen.append((round(now - 100.0, 2), m))
            if scp.S.get("phase") == "done":
                break
        return seen

    def test_the_old_end_by_default(self):
        seen = self.timeline()
        names = [m[:2] for _t, m in seen]
        self.assertEqual(names, [b"\x3b\x0c", b"\xc6\x00", b"\x3b\x0e", b"\x3b\x10"])
        c6 = seen[1][1]
        self.assertEqual(c6[11], 0)                                       # the game's own round result
        t = {m[:2]: at for at, m in seen}
        self.assertAlmostEqual(t[b"\x3b\x0e"], frn.END_SECONDS, delta=0.051)
        self.assertAlmostEqual(t[b"\x3b\x10"] - t[b"\x3b\x0e"], frn.FINAL_SECONDS, delta=0.051)
        self.assertTrue(lf.bots._STATE.get("finished"))                   # done: scp_pump sends the 51 on the 3b 10

    def test_batch_9s_end_on_request(self):
        self.settings["frn_score_end"] = True
        seen = self.timeline()
        self.assertEqual([m[:2] for _t, m in seen], [b"\x3b\x0c", b"\xc6\x00", b"\x3b\x0e", b"\x3b\x10"])
        self.assertEqual(seen[1][1][11], 1)
        self.assertEqual(seen[2][0], 0.0)

    def test_the_setting_reader(self):
        self.assertFalse(frn.score_end())
        self.settings["frn_score_end"] = True
        self.assertTrue(frn.score_end())


if __name__ == "__main__":
    unittest.main()
