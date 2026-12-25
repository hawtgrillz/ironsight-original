# SPDX-License-Identifier: AGPL-3.0-only
"""The last audit's small things (Dec 24): nobody hits, blows up or throws in another player's name; nothing unseen in texts;
the map tables' generator opens the game's archives without the game's key."""
import os
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
import test_player_msgs as base  # noqa: E402
from sightline_dev import login_flow as lf, map_tables  # noqa: E402

bots, e = lf.bots, base.e
ME, OTHER, BOT = base.ME, base.OTHER, base.BOT


class InWhoseName(base.Case):
    def send(self, inner):
        lf.udp_handler(self.sess, base.dgram(inner))

    def test_a_barrel_is_blown_up_by_whoever_shot_it(self):
        shooters = []
        barrel = map_tables.object_key("exp_1")                     # Titan's
        for p in (mock.patch.object(lf, "current_map", lambda: 1001), mock.patch.dict(lf._STATIC, clear=True),
                  mock.patch.object(lf, "barrel_blast", lambda who, *a, **k: shooters.append(who) or [])):
            p.start()
            self.addCleanup(p.stop)
        self.assertTrue(lf.explodes(barrel))
        for said in (ME, OTHER, BOT, base.DRONE, 0x5A1):             # (0x5A1: the bolt or missile that hit)
            lf._STATIC.clear()
            for _ in range(20):
                self.send(b"\x9d" + e(said) + barrel + struct.pack("<H", 5) + struct.pack("<7f", 0, 0, 0, 1, 0, 0, 100) + bytes(9))
        self.assertEqual(shooters, [ME] * 5)
        self.assertEqual(self.log, [])

    def test_only_its_thrower_says_where_a_thing_went_off(self):
        went = []
        things = {0x901: ME, 0x902: OTHER, 0x903: BOT}
        old = {0x3F1: ME}
        things[0x904] = 0x3F1                                        # thrown in the last life
        for p in (mock.patch.dict(bots._GRENADES, {o: {"thrower": t, "weapon": 203, "t": 0.0} for o, t in things.items()}, clear=True),
                  mock.patch.dict(bots._RENAMED, old), mock.patch.object(bots, "on_explode", lambda b, c: went.append(b[1:5]) or True)):
            p.start()
            self.addCleanup(p.stop)
        for obj in things:
            self.send(b"\x8f" + e(obj) + bytes(17))
        self.assertEqual(went, [e(0x901), e(0x903), e(0x904)])
        self.assertEqual(self.log, [("8f", "somebody else's")])
        for msg, refused in ((b"\xf5" + e(0x902) + bytes(44), True), (b"\xf5" + e(0x901) + bytes(44), False),
                             (b"\xbb" + e(BOT) + e(0x902) + bytes(46), True), (b"\xbb" + e(BOT) + e(0x903) + bytes(46), False),
                             (b"\xf5" + e(0x999) + bytes(44), False), (b"\x99\x01" + e(0x902) + e(3), False), (b"\x8f", False)):
            self.assertEqual(lf._others_thrown(self.me, msg), refused, msg[:9].hex())
        self.ms["player_msg_checks"] = False
        self.assertFalse(lf._others_thrown(self.me, b"\x8f" + e(0x902) + bytes(17)))


class Texts(unittest.TestCase):
    def test_nothing_unseen(self):
        for c in "\n\r\t\x00\x85\u00ad\u034f\u061c\u115f\u1160\u180e\u200b\u200c\u200d\u200e\u200f\u2028\u2029\u202a\u202e\u2060\u2066" \
                 "\u2069\u2800\u3164\ufeff\uffa0\ufff9\U000e0001\U000e0041":
            self.assertEqual(lf._one_line("Boss" + c + "Man"), "BossMan", ascii(c))

    def test_every_letter_and_emoji_stays(self):
        for text in ("José Ñandú Łódź Ğ ß œ", "Привет Ελλάδα", "안녕하세요 日本語 ひらがな ｱｲｳ 中文，。", "مرحبا بك שלום", "สวัสดี ไทย नमस्ते தமிழ்",
                     "<3 :) gg!? ~*#@ °C €", "👍🏽 ❤️ 1️⃣ 🇩🇪", "👨‍👩‍👧 🏳️‍🌈 🤷🏽‍♀️", "🏴󠁧󠁢󠁥󠁮󠁧󠁿", "می‌خواهم क्‍ष", "葛󠄀城"):
            self.assertEqual(lf._one_line(text), text, ascii(text))
        self.assertEqual(lf._one_line("a👍\u200d\u200db"), "a👍b")

    def test_a_clan_s_name_and_description(self):
        got = {}

        def create(aid, handle, name, summary, cond, mark):
            got.update(name=name, summary=summary)
            return None, 1

        def update(aid, **kw):
            got.update(kw)
            return None, 1
        s = mock.Mock(account_id=7, launch_id=b"c" * 16)

        def w(text):
            return bytes([len(text) * 2]) + text.encode("utf-16le")
        with mock.patch.object(lf, "clans_on", lambda: True), mock.patch.object(lf, "_clan_fixes", lambda: None), \
                mock.patch.object(lf, "_note_handle", lambda *a: None), mock.patch.object(lf, "match_settings", lambda: {}), \
                mock.patch.object(lf.clans, "clan_of", lambda a: None), mock.patch.object(lf.clans, "create", create), \
                mock.patch.object(lf.clans, "update", update):
            lf.clan_msg(s, b"\x6a\x00" + w("Wolf\u3164") + w("Rules:\r\nbe\u202e nice") + bytes(8))
            self.assertEqual(got, {"name": "Wolf", "summary": "Rules: be nice"})
            got.clear()
            lf.clan_msg(s, b"\x6a\x05" + w("W\u200bolf") + bytes(4) + w("a\u2028b\x07") + bytes(4))
            self.assertEqual((got["name"], got["summary"]), ("Wolf", "a b"))


@unittest.skipUnless((ROOT / "tools" / "make_map_tables.py").exists(), "needs the tool")
class Generator(unittest.TestCase):
    def run_it(self, folder):
        return subprocess.run([sys.executable, "-I", "-B", str(ROOT / "tools" / "make_map_tables.py"), folder, "--check"],
                              capture_output=True, text=True, timeout=60)

    def test_it_says_what_it_needs(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = self.run_it(tmp)
            self.assertEqual(p.returncode, 1)
            self.assertIn("installed Ironsight", p.stderr)

    def test_an_archive_opens_without_the_games_key(self):
        sys.path.insert(0, str(ROOT / "tools"))
        import make_map_tables as mm
        level = b"LEVL" + bytes(40)

        def pack(path, flags):
            raw = struct.pack("<I", len(level)) + zlib.compress(level)
            row = b"map\\pvp\\tower\\tower.bsn".ljust(128, b"\0") + struct.pack("<III", 280, len(raw), flags)
            with open(path, "wb") as fh:
                fh.write(b"RPKG" + struct.pack("<I", 1) + bytes(128) + struct.pack("<I", 1) + row + raw)
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(sys.modules, {"wpg_extract": None}):
            pack(os.path.join(tmp, "map_tower.wpg"), 1)
            self.assertEqual(mm.level_files(tmp), {"tower": level})
            pack(os.path.join(tmp, "map_tower.wpg"), 3)
            with self.assertRaisesRegex(SystemExit, "encrypted.*Unpack its tower.bsn"):
                mm.level_files(tmp)


if __name__ == "__main__":
    unittest.main()
