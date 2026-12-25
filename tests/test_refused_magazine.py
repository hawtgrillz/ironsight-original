# SPDX-License-Identifier: AGPL-3.0-only
"""A magazine a player can't use doesn't block what lies beside it (login_flow._hide_magazine; Dec 24, our own test, Cyborg)."""
import struct
import types
import unittest
from unittest import mock

from sightline_dev import bots, cyborg
from sightline_dev import login_flow as lf

ME, OTHER = 4801, 4802


class RefusedMagazine(unittest.TestCase):
    def setUp(self):
        self.me = types.SimpleNamespace(entity=ME, account_id=9, launch_id=b"me")
        self.sent, self.all, self.gun, self.full = [], [], [None], [False]
        self.settings = {}
        lf._TBR.pop("mag_look", None)
        self.addCleanup(lf._TBR.pop, "mag_look", None)
        for p in (mock.patch.object(lf, "match_settings", lambda: self.settings),
                  mock.patch.object(lf, "_push_tcp", lambda p, m: self.sent.extend(m)),
                  mock.patch.object(lf, "_broadcast", self.all.extend),
                  mock.patch.object(lf, "_player_of", lambda s: self.me), mock.patch.object(lf, "_entity_of", lambda s: ME),
                  mock.patch.object(lf, "_full_ammo_notice", lambda p: False),
                  mock.patch.object(lf, "_magazine_refused", lambda p, b: self.full[0] and self.is_mag(b)),
                  mock.patch.object(lf, "_magazine_refill", lambda *a, **k: []),
                  mock.patch.object(lf, "HIDDEN_MAG_LOOK_S", 0.0),
                  mock.patch.object(lf.flightrec, "pickup", lambda s, b, out: out),
                  mock.patch.object(lf.matchstate.MATCH, "by_launch", lambda launch: self.me if launch == b"me" else None),
                  mock.patch.object(bots, "picked_gun", lambda e: self.gun[0]),
                  mock.patch.object(bots, "picked_sidearm", lambda e: None),
                  mock.patch.object(cyborg, "active", lambda: True), mock.patch.object(cyborg, "is_cyborg", lambda k: False),
                  mock.patch.dict(lf._HIDDEN_MAGS, clear=True), mock.patch.dict(bots._PLAYERS, {ME: {"dead": False}}),
                  mock.patch.dict(bots._DROPS, clear=True), mock.patch.dict(bots._DROP_ITEMS, clear=True),
                  mock.patch.dict(bots._DROP_MSGS, clear=True)):
            p.start()
            self.addCleanup(p.stop)
        self.laid = bots.place_item(7016, (10.0, 20.0, 30.0))
        self.mag = struct.unpack_from("<I", self.laid, 14)[0]

    def is_mag(self, b):
        return bots.drop_item_of(struct.unpack_from("<I", b, 1)[0]) in lf.MAGAZINE_ITEMS

    def ask(self):
        return lf.pickup(None, b"\xb3" + struct.pack("<I", self.mag))

    def test_gone_for_this_player_until_they_have_a_gun(self):
        self.ask()
        self.assertEqual((self.sent, self.all), ([b"\xb8" + struct.pack("<IBI", self.mag, 6, 0)], []))     # nobody else's
        self.assertIn(self.mag, bots._DROPS)
        self.sent.clear()
        lf._hidden_mags_tick()
        self.assertEqual(self.sent, [])                      # still no gun
        self.gun[0] = (1, 0, (30, 0))
        lf._hidden_mags_tick()
        lf._hidden_mags_tick()
        self.assertEqual(self.sent, [self.laid])             # back, once, just as it was
        self.ask()
        self.assertEqual(self.all, [b"\xb4" + struct.pack("<II", ME, self.mag)])

    def test_full_ammunition_too(self):
        self.gun[0], self.full[0] = (1, 0, (30, 0)), True
        self.ask()
        self.assertEqual(len(self.sent), 1)
        self.full[0] = False
        lf._hidden_mags_tick()
        self.assertEqual(self.sent[1:], [self.laid])

    def test_not_back_when_somebody_took_it_or_in_the_next_match(self):
        self.ask()
        bots.pickup_drop(OTHER, b"\xb3" + struct.pack("<I", self.mag))
        self.gun[0] = (1, 0, (30, 0))
        lf._hidden_mags_tick()
        self.assertEqual((len(self.sent), dict(lf._HIDDEN_MAGS)), (1, {}))
        self.laid = bots.place_item(7016, (0.0, 0.0, 0.0))
        self.mag, self.gun[0] = struct.unpack_from("<I", self.laid, 14)[0], None
        self.ask()
        self.gun[0] = (1, 0, (30, 0))
        with mock.patch.dict(lf._MATCH_SERIAL, {"n": lf._MATCH_SERIAL.get("n", 0) + 1}):
            lf._hidden_mags_tick()
        self.assertEqual((len(self.sent), dict(lf._HIDDEN_MAGS)), (2, {}))

    def test_a_cyborg_gets_none_back(self):
        self.ask()
        with mock.patch.object(cyborg, "is_cyborg", lambda k: True):
            self.gun[0] = (1, 0, (30, 0))
            lf._hidden_mags_tick()
        self.assertEqual((len(self.sent), dict(lf._HIDDEN_MAGS)), (1, {}))

    def test_as_before_with_the_setting_off(self):
        self.settings["refused_magazine_hidden"] = False
        self.ask()
        self.assertEqual((self.sent, dict(lf._HIDDEN_MAGS)), ([], {}))


if __name__ == "__main__":
    unittest.main()
