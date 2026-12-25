# SPDX-License-Identifier: AGPL-3.0-only
"""A mode on a map the server has no data for (Oct 30: a Secure
Point on Rust, which had no zones then; every round was a draw and the match
never ended). Rust and Tower have their zones since
(from their .bsn, a player: Rust was a Secure Point map); Oceanfront's .bsn has
none, so it stands in for a map without them."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402

scp = lf.scp
bots = lf.bots


class MapFitsMode(unittest.TestCase):
    def test_which_maps(self):
        self.assertFalse(lf.map_fits_mode(14, 1007))       # Secure Point: Oceanfront has no zones
        self.assertTrue(lf.map_fits_mode(14, 1006))        # Mart has them
        self.assertTrue(lf.map_fits_mode(14, 1022))        # Rust and Tower too, from their .bsn
        self.assertTrue(lf.map_fits_mode(64, 1019))        # (Pistol Match lists Tower)
        self.assertTrue(lf.map_fits_mode(1, 1007))         # Team Deathmatch anywhere
        for m in lf.vote_maps(14, count=50):
            self.assertTrue(lf.map_fits_mode(14, m), m)     # the vote only offers fitting maps

    def test_a_new_match_on_such_a_map_is_team_deathmatch(self):
        class S:
            launch_id = b"Q" * 16
            account_id = 77
        saved_map, saved_run = lf.current_map(), lf._running_mode
        self.addCleanup(lambda: (lf.set_map(saved_map), setattr(lf, "_running_mode", saved_run),
                                 lf._match_mode.pop(S.launch_id, None)))
        lf._running_mode = lambda launch: None              # no match on
        lf.set_map(1007)
        lf._match_mode[S.launch_id] = 14
        lf._join_running_mode(S())
        self.assertEqual(lf._match_mode[S.launch_id], lf.MODE_STAND_IN)
        lf.set_map(1006)                                    # a map with zones: as asked
        lf._match_mode[S.launch_id] = 14
        lf._join_running_mode(S())
        self.assertEqual(lf._match_mode[S.launch_id], 14)


class ZonelessSecurePointEnds(unittest.TestCase):
    def setUp(self):
        lf._scp_lock.acquire()
        self.addCleanup(lf._scp_lock.release)
        self.addCleanup(scp.reset)
        saved = (bots._STATE.get("live_at"), dict(bots._STATE["bots"]))
        self.addCleanup(lambda: (bots._STATE.update(live_at=saved[0]), bots._STATE["bots"].clear(),
                                 bots._STATE["bots"].update(saved[1]), bots._STATE.update(finished=False)))
        bots._STATE["bots"] = {}
        bots._STATE["live_at"] = 0.0

    def test_after_its_first_round(self):
        t = 1000.0
        scp.start_match(1007, now=t)
        t += scp.ROUND_MS / 1000.0 + 1
        scp.tick([], lambda *a: [], lambda m: None, now=t)              # the round times out: a draw
        self.assertEqual(scp.S["phase"], "ended")
        t += scp.ROUND_RESTART_SECONDS + 1
        scp.tick([], lambda *a: [], lambda m: None, now=t)
        self.assertEqual(scp.S["phase"], "finishing")                     # not a next round
        t += scp.FINISH_DELAY_SECONDS + 1
        self.assertEqual(scp.tick([], lambda *a: [], lambda m: None, now=t), [b"\x3b\x10"])


class RustAndTowerZones(unittest.TestCase):
    def test_from_their_bsn(self):
        # rust.bsn / tower.bsn scp_a/b/c (00000000/40/80 403e8254), the same
        # 7.8 x 2.25 x 7.8 boxes as every other map
        rust = scp.map_data(1022)["zones"]
        self.assertEqual(rust["a"]["pos"], [3263.2, 1280.0, -2742.0])
        self.assertEqual(rust["b"]["pos"], [-1642.6, 681.0, 1749.1])
        self.assertEqual(rust["c"]["pos"], [-2713.4, 799.2, 3226.4])
        self.assertEqual(scp.map_data(1019)["zones"]["b"]["pos"], [-947.0, -147.0, 16.0])
        for mp in (1019, 1022):
            for z in scp.map_data(mp)["zones"].values():
                self.assertEqual(z["half"], [390.0, 225.0, 390.0])
            # starts: the .bsn team bases, as on every map with replays
            starts = scp.map_data(mp)["starts"]
            self.assertEqual(len(starts["0"]), 6)
            self.assertEqual(len(starts["1"]), 6)


if __name__ == "__main__":
    unittest.main()


class StandInLine(unittest.TestCase):
    """Nov 20, a player ("Wrong match"): only Resource Takeover ticked put them in a running Team Deathmatch with
    nothing saying why; a server line says so now."""

    def test_only_a_mode_quick_play_does_not_run(self):
        self.assertEqual(lf.pick_quick_mode([23]), 1)
        line = lf.stand_in_line([23], 1)
        self.assertIsNotNone(line)
        self.assertIn("Resource Takeover isn't in Quick Play yet, so this match is Team Deathmatch.".encode("utf-16-le"), line)

    def test_nothing_when_a_ticked_mode_is_played(self):
        self.assertIsNone(lf.stand_in_line([1, 23], 1))
        self.assertIsNone(lf.stand_in_line([2], 2))
        self.assertIsNone(lf.stand_in_line([], 5))
        self.assertIsNone(lf.stand_in_line([66], 64))       # Pistol Match Random: drawn, not stood in for

    def test_several_and_short(self):
        line = lf.stand_in_line([23, 29], 1)
        self.assertIn("Resource Takeover and Mission: EMP aren't".encode("utf-16-le"), line)
