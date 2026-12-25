# SPDX-License-Identifier: AGPL-3.0-only
"""A player's Dec 16 loot request, the parts adds: their grenades and tacticals
("loot_nade_items") and sights ("loot_sight_items", the newer optics in bots.SIGHT_BASES), a sight the gun can't
take left lying ("loot_sight_deny"), Cyborg loot waves every 3 minutes to the end ("cyborg_restock_every_s",
"cyborg_restock_waves", "cyborg_restock_full"), Battle Royale's loot over the whole map ("brm_loot_spread_cm") and
EMP on cyborgs ("cyborg_emp_rate"). Unset, everything is as before."""
import os
import random
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import cyborg  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402

bots = lf.bots

HIS_NADES = [5005, 5011, 5001, 5015, 5003, 5004, 5002, 5010, 5009, 5014, 5012, 5006, 5007, 5008, 5018, 5016, 5233]
HIS_OPTICS = [3003, 3005, 3006, 3009, 31372, 3002, 31374, 3007, 3001, 31371, 32824, 32848, 3010, 3011, 3014, 3015,
              3008, 3013]


def _laid(msgs):
    """(guns, items) laid: b1 00 <u16 gun> ..., b1 06 <u16 item> ..."""
    guns = [struct.unpack_from("<H", m, 2)[0] for m in msgs if m[:2] == b"\xb1\x00"]
    items = [struct.unpack_from("<H", m, 2)[0] for m in msgs if m[:2] == b"\xb1\x06"]
    return guns, items


class Base(unittest.TestCase):
    def setUp(self):
        self.settings = {}
        drops, items = dict(bots._DROPS), dict(bots._DROP_ITEMS)
        weapons = dict(bots._WEAPON_DROPS)

        def put_back():
            bots._DROPS.clear(); bots._DROPS.update(drops)
            bots._DROP_ITEMS.clear(); bots._DROP_ITEMS.update(items)
            bots._WEAPON_DROPS.clear(); bots._WEAPON_DROPS.update(weapons)
        self.addCleanup(put_back)
        p = mock.patch.object(lf, "match_settings", lambda: self.settings)
        p.start()
        self.addCleanup(p.stop)


class Unset(Base):
    def test_unset_is_as_before(self):
        self.assertEqual(lf._loot_nades(), tuple(cyborg.LOOT_NADES))
        self.assertEqual(lf._loot_sights(), tuple(cyborg.LOOT_SIGHTS))
        self.assertEqual(lf._loot_spread_cell("brm_loot_spread_cm"), 0.0)
        self.assertEqual(lf._restock_every(), lf.RESTOCK_EVERY_S)
        self.assertEqual(lf._restock_waves(), lf.RESTOCK_WAVES)
        with mock.patch.object(cyborg, "active", lambda: True), mock.patch.object(cyborg, "is_cyborg", lambda k: True):
            self.assertEqual(lf._blast_rate(("pid", 1), 237), 1.0)
        self.assertIs(bots._STATE.get("blast_rate_hook"), lf._blast_rate)


class Lists(Base):
    def test_his_grenades_and_tacticals(self):
        self.settings["loot_nade_items"] = HIS_NADES + [5013, 9900, True, "x"]
        got = lf._loot_nades()
        self.assertEqual(sorted(set(got)), sorted(HIS_NADES))   # all 17 of theirs; 5013 (no weapon) and junk out
        for item in got:
            self.assertIn(item, cyborg.LOOT_NADE_GUNS)          # each one goes into its slot when picked up

    def test_his_sights_optics_only(self):
        # 3004 (Silencer), 32825 (Pistol Silencer), 32705 (Silencer .338), 32849 (Tactical Laser): not optics;
        # 33225 (Kobra): no field item
        self.settings["loot_sight_items"] = HIS_OPTICS + [3004, 32825, 32705, 32849, 33225, 3016]
        got = lf._loot_sights()
        self.assertEqual(sorted(set(got)), sorted(HIS_OPTICS))

    def test_a_new_optic_mounts_in_the_optic_place(self):
        entry = bots.loot_entry(1)
        new = bots.with_sight(entry, 31372)                        # HAMR
        self.assertIsNotNone(new)
        self.assertEqual(struct.unpack_from("<HH", new, 13), (60, 31372))


class Deny(Base):
    def test_the_game_s_deny_list(self):
        self.assertTrue(lf._sight_denied(116, 3015))      # Scout Scope on the SVD
        self.assertFalse(lf._sight_denied(1, 3015))       # on the AK-12: fine
        self.assertTrue(lf._sight_denied(1, 3013))        # Viper on a rifle
        self.assertTrue(lf._sight_denied(185, 32848))     # FRO on the Desert Eagle

    def test_a_sight_the_gun_cant_take_stays_lying(self):
        player = mock.Mock(account_id=7)
        payload = b"\xb3" + struct.pack("<I", 4242)
        with mock.patch.object(cyborg, "active", lambda: True), \
                mock.patch.object(cyborg, "is_cyborg", lambda k: False), \
                mock.patch.object(bots, "drop_item_of", lambda o: 3015), \
                mock.patch.object(bots, "picked_gun", lambda e: (116, 0, (10, 0))):
            self.assertFalse(lf._cyborg_pickup_refused(9, player, payload))     # unset: mounted, as before
            self.settings["loot_sight_deny"] = True
            self.assertTrue(lf._cyborg_pickup_refused(9, player, payload))
            with mock.patch.object(bots, "picked_gun", lambda e: (1, 0, (10, 0))):
                self.assertFalse(lf._cyborg_pickup_refused(9, player, payload))


class Waves(Base):
    def setUp(self):
        super().setUp()
        self.saved = (dict(cyborg.S), dict(bots._NAV))
        self.addCleanup(lambda: (cyborg.S.clear(), cyborg.S.update(self.saved[0]),
                                 bots._NAV.clear(), bots._NAV.update(self.saved[1])))
        cyborg.reset(True)
        cyborg.S["first_at"] = 100.0
        bots._NAV["nodes"] = [[x * 500.0, 0.0, z * 500.0] for x in range(20) for z in range(20)]
        self.settings.update(cyborg_loot=True)
        self.sent = []
        for name, fn in (("_broadcast", lambda msgs: self.sent.extend(msgs)), ("_push_tcp", lambda p, m: None),
                         ("_log_event", lambda *a, **k: None), ("_alive_pos", lambda k, e: (0.0, 0.0, 0.0))):
            p = mock.patch.object(lf, name, fn)
            p.start()
            self.addCleanup(p.stop)

    def test_every_three_minutes_to_the_end(self):
        self.settings.update(cyborg_restock_every_s=180, cyborg_restock_waves=0)
        due = lf._cyborg_restock_due
        self.assertFalse(due(100.0 + 179))
        self.assertTrue(due(100.0 + 180))
        for wave in range(1, 8):                      # well past the old 4 waves
            cyborg.S["restocks"] = wave
            self.assertFalse(due(100.0 + 180 * (wave + 1) - 1))
            self.assertTrue(due(100.0 + 180 * (wave + 1)))

    def test_a_full_wave_has_every_kind(self):
        self.settings.update(cyborg_restock_full=True, loot_gun_pool=[242], loot_nade_items=[5012],
                             loot_sight_items=[31371])
        lf._cyborg_restock([("player", 0x2401, ("pid", 11))], 280.0, random.Random(3))
        guns, items = _laid(self.sent)
        n_guns, n_mags, n_nades, n_sights = lf._loot_counts(1, 1.0)
        self.assertEqual(guns, [242] * n_guns)       # the MP from their pool
        self.assertEqual(items.count(5012), n_nades)
        self.assertEqual(items.count(31371), n_sights)
        self.assertEqual(len(items) - n_nades - n_sights, n_mags)

    def test_unset_wave_is_magazines_and_grenades(self):
        lf._cyborg_restock([("player", 0x2401, ("pid", 11))], 160.0, random.Random(3))
        guns, items = _laid(self.sent)
        self.assertEqual(guns, [])
        self.assertEqual(len(items), lf.RESTOCK_MIN_MAGS + lf.RESTOCK_MIN_NADES)


class Royale(Base):
    def _loot(self, nodes, people, seed=5):
        msgs = []
        lf._brm_loot_cyborg_style(nodes, people, msgs, random.Random(seed))
        return msgs

    def test_short_map_keeps_every_kind(self):
        nodes = [[x * 500.0, 0.0, z * 500.0] for x in range(27) for z in range(30)][:801]    # Outpost's 801
        self.settings.update(brm_loot_scale=5)
        _g, items = _laid(self._loot(nodes, 20))
        self.assertFalse(set(items) & set(cyborg.LOOT_SIGHTS))       # as before: the sights are cut
        self.settings.update(brm_loot_spread_cm=3000)
        msgs = self._loot(nodes, 20)
        guns, items = _laid(msgs)
        self.assertLessEqual(len(msgs), 801)
        self.assertTrue(set(items) & set(cyborg.LOOT_SIGHTS))
        self.assertTrue(set(items) & set(cyborg.LOOT_NADES))
        self.assertGreater(len(guns), 200)

    def test_every_square_gets_loot(self):
        nodes = [[x * 400.0, 0.0, z * 400.0] for x in range(60) for z in range(60)]
        self.settings.update(brm_loot_spread_cm=3000)
        msgs = self._loot(nodes, 8)
        squares = {(int(n[0] // 3000), int(n[2] // 3000)) for n in nodes}
        got = set()
        for m in msgs:
            x, _y, z = struct.unpack_from("<3h", m, 19 if m[:2] == b"\xb1\x00" else 18)
            got.add((int(x // 3000), int(z // 3000)))
        self.assertLessEqual(len(squares), len(msgs))
        self.assertEqual(got, squares)


class Emp(Base):
    def test_emp_on_a_cyborg(self):
        self.settings["cyborg_emp_rate"] = 20
        with mock.patch.object(cyborg, "active", lambda: True), \
                mock.patch.object(cyborg, "is_cyborg", lambda k: k == ("pid", 1)):
            for gun in (198, 205, 237):                    # EMP Launcher, EMP MSGL, EMP Grenade
                self.assertEqual(lf._blast_rate(("pid", 1), gun), 20.0)
            self.assertEqual(lf._blast_rate(("pid", 2), 237), 1.0)     # a human
            self.assertEqual(lf._blast_rate(("pid", 1), 220), 1.0)     # a frag
        with mock.patch.object(cyborg, "active", lambda: False):
            self.assertEqual(lf._blast_rate(("pid", 1), 237), 1.0)     # not Cyborg


if __name__ == "__main__":
    unittest.main()
