# SPDX-License-Identifier: AGPL-3.0-only
"""The last round's result, then the victory screen soon after (Nov 22: Secure Point's end stacked the round
result and the match end). Settings "scp_final_result_seconds" / "snd_final_result_seconds"."""
import unittest

from sightline_dev import login_flow, scp, snd


class FinalResultSeconds(unittest.TestCase):
    def setUp(self):
        saved = dict(scp.S), dict(snd.S), login_flow.match_settings
        self.addCleanup(lambda: (scp.S.clear(), scp.S.update(saved[0]), snd.S.clear(), snd.S.update(saved[1]),
                                 setattr(login_flow, "match_settings", saved[2])))
        self.ms = saved[2]

    def _set(self, **kw):
        login_flow.match_settings = lambda: dict(self.ms(), **kw)

    def test_scp_soon(self):
        self._set(scp_final_result_seconds=1.0)
        scp.S.clear()
        scp.S.update(phase="ended", ended_at=100.0, score={0: 3, 1: 0}, zone={}, final_on_time=True, map=1014)
        self.assertEqual(scp.tick([], None, None, now=100.5), [])
        self.assertIn(b"\x3b\x0e", scp.tick([], None, None, now=101.1))

    def test_scp_unset_full_gap(self):
        self._set()
        scp.S.clear()
        scp.S.update(phase="ended", ended_at=100.0, score={0: 3, 1: 0}, zone={}, final_on_time=True, map=1014)
        self.assertNotIn(b"\x3b\x0e", scp.tick([], None, None, now=101.1))

    def test_snd_soon(self):
        self._set(snd_final_result_seconds=1.0)
        snd.S.clear()
        snd.S.update(phase="ended", ended_at=100.0, score={0: 5, 1: 2}, final_result=True, round=7, win=5)
        out = snd.tick([], None, None, now=101.1) if hasattr(snd, "tick") else None
        self.assertIsNotNone(out)
        self.assertIn(b"\x3b\x0e", out)


if __name__ == "__main__":
    unittest.main()
