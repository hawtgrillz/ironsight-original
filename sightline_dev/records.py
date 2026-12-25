# SPDX-License-Identifier: AGPL-3.0-only
"""Career record messages built from an account's own record
(progress.add_record), in place of the recorded player's (Oct 24).

SeasonRecord 72 (lobby dispatcher 0x1402d6862 -> 0x1402d7880), u8 sub, then
entries until the end of the message (reader 0x14036c720, 76 bytes each):
  u8 kind, u8 key, u32 kills, deaths, assists, most kills, u32, u32,
  play time (minutes), matches, wins, u32, u16, u16, u32 map, u32, u32,
  f32 (the game works K/D and KDA out itself, 0x14036c6d0), f32 best K/D,
  u32, u32, u16
  sub 2  totals by kind (0x140272ab0): kinds 1-3 go to player+0x7688 +
         kind * 0x60; the profile's record view (RecordViewNew,
         0x1401fa3e0) shows kind 2: KDA / KDR, most kills, best KDR, play
         time, matches and the win rate. Official: kinds 1, 2 and 4.
  sub 3  one entry per game mode, key = the mode (0x140272da0)
  sub 4  one entry per map, the map in the u32 map field (0x140273250)
  Official 17.rep: 72 02 kind 2 = 122,100 kills, 63,701 deaths, 4,562
  matches, 2,766 wins, 38,697 minutes.

ViewRecord 28 (0x14026d530): f32 K/D, u32 kills, deaths, assists, u8,
  u32 x3, f32 x9 (the first is the win rate: official 2776 / (2776 + 1774)
  = 0.610), then u8 game mode, u16 n, n x (u32 kills, deaths, u32, u32
  points), oldest first. The results screen's point log (0x140291540,
  SetPointLog) draws the last u32 of the entries whose mode is the one
  just played (player+0x35c). Official 50.rep -> 51.rep: the list moved on
  by one and the new last entry had the 26 kills of that match.
"""
from __future__ import annotations

import struct

SEASON_ENTRY = struct.Struct("<BBIIIIIIIIIIHHIIIffIIH")
KIND_MATCHES = 2            # the kind the record view shows
TOTAL_KINDS = (1, KIND_MATCHES, 4)


def _entry(kind: int, key: int, row: dict, map_id: int = 0) -> bytes:
    kills, deaths, assists = (int(row.get(k, 0)) for k in ("kills", "deaths", "assists"))
    kda = (kills + assists) / deaths if deaths else 0.0
    return SEASON_ENTRY.pack(kind, key & 0xFF, kills, deaths, assists, int(row.get("most_kills", 0)),
                             0, 0, int(row.get("seconds", 0)) // 60, int(row.get("matches", 0)),
                             int(row.get("wins", 0)), 0, 0, 0, map_id, 0, 0, kda,
                             float(row.get("best_kdr", 0.0)), 0, 0, 0)


def _sorted_rows(table: dict):
    out = []
    for key, row in (table or {}).items():
        try:
            out.append((int(key), row))
        except (TypeError, ValueError):
            continue
    return sorted(out)


def season_msgs(record: dict, totals) -> list[bytes]:
    """72 02 (totals), 72 03 (per mode) and 72 04 (per map)."""
    record = record or {}
    sub2 = b"\x72\x02" + b"".join(_entry(k, 0, totals if k == KIND_MATCHES else {}) for k in TOTAL_KINDS)
    sub3 = b"\x72\x03" + b"".join(_entry(KIND_MATCHES, mode, row)
                                  for mode, row in _sorted_rows(record.get("modes")) if 0 <= mode < 0x100)
    sub4 = b"\x72\x04" + b"".join(_entry(KIND_MATCHES, 0, row, mp)
                                  for mp, row in _sorted_rows(record.get("maps")) if 0 <= mp < 1 << 32)
    return [sub2, sub3, sub4]


def view_record(record: dict, totals, mode: int | None = None) -> bytes:
    """ViewRecord 28: the totals and the last matches of one mode (the last
    one played if none is given)."""
    record = record or {}
    kills, deaths, assists = (int(totals.get(k, 0)) for k in ("kills", "deaths", "assists"))
    matches, wins = int(totals.get("matches", 0)), int(totals.get("wins", 0))
    recent = record.get("recent") or {}
    if mode is None:
        mode = int(record.get("last_mode", 0) or 0)
    rows = [r for r in recent.get(str(mode), []) if isinstance(r, list) and len(r) == 4][-10:]
    out = struct.pack("<fIIIBIII", kills / deaths if deaths else float(kills), kills, deaths, assists, 0,
                      int(totals.get("headshots", 0)), wins, max(0, matches - wins))
    out += struct.pack("<9f", wins / matches if matches else 0.0, *([0.0] * 8))
    out += struct.pack("<BH", mode & 0xFF, len(rows))
    out += b"".join(struct.pack("<4I", *(max(0, min(int(v), 0xFFFFFFFF)) for v in r)) for r in rows)
    return b"\x28" + out


def record_msgs(record: dict, totals) -> list[bytes]:
    """Everything the lobby and the end of a match send about the record."""
    return [view_record(record, totals)] + season_msgs(record, totals)
