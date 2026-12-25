# SPDX-License-Identifier: AGPL-3.0-only
"""Ranking Battle cards: 6c 78 keys 7/8/9 open while ranked is on."""

from pathlib import Path
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow  # noqa: E402

REC = login_flow.CONTENT_RECORD_SIZE


def parse(msg: bytes) -> dict:
    assert msg[:2] == b"\x6c\x78"
    out, off = {}, 3
    for _ in range(msg[2]):
        k = struct.unpack_from("<H", msg, off)[0]
        out[k] = msg[off + 2:off + 2 + REC]
        off += 2 + REC
    assert off == len(msg)
    return out


class SeasonCards(unittest.TestCase):
    def patch(self, ranked=True, clan=True, settings=None):
        ms = {"ranked": ranked, **(settings or {})}
        return mock.patch.multiple(login_flow, match_settings=lambda: ms, ranked_on=lambda: ranked,
                                   clan_queue_on=lambda: clan,
                                   ranked_season=lambda now=None: {"index": 18, "start": 0, "end": 0})

    def test_keys_and_record(self):
        with self.patch():
            msg = login_flow.season_content_msg()
        recs = parse(msg)
        self.assertEqual(sorted(recs), [7, 8, 9])
        self.assertEqual(len(msg), 3 + 3 * (2 + 0x98))
        for rec in recs.values():
            self.assertEqual(rec[0], 0x02)          # open, no dates
            self.assertEqual(rec[1], 18)            # "Season 18"
            self.assertEqual(rec[2:], bytes(REC - 2))  # no dates (PC clock not used), no hours (tile: OPEN)

    def test_no_clan_card_without_clan_queue(self):
        with self.patch(clan=False):
            self.assertEqual(sorted(parse(login_flow.season_content_msg())), [7, 8])

    def test_off(self):
        with self.patch(ranked=False):
            self.assertIsNone(login_flow.season_content_msg())
        with self.patch(settings={"season_cards": False}):
            self.assertIsNone(login_flow.season_content_msg())

    def test_season_number_clamped(self):
        with self.patch(), mock.patch.object(login_flow, "ranked_season", lambda now=None: {"index": 300}):
            self.assertEqual(parse(login_flow.season_content_msg())[8][1], 0xFF)


if __name__ == "__main__":
    unittest.main()
