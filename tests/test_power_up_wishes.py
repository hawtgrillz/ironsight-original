# SPDX-License-Identifier: AGPL-3.0-only
"""A tester's second list for the one-weapon modes, Cyborg and Gun Game (Dec 23, evening), each behind a setting that is off in
the original: how the power-ups are taken, used and laid, no grenades, one's own rocket launcher, Cyborg's ten minutes, drone
boxes and last humans, the ladder of Cyborg's guns."""
import json
import random
import struct
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from sightline_dev import cyborg, gungame, gungame_week, live_items as li, login_flow as lf  # noqa: E402
from quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401
from test_one_weapon_modes import BOT, EMPTY, ME, THIRD, Case, gun  # noqa: E402

bots = lf.bots
ROOT = Path(__file__).resolve().parents[1]


def kind_of(msg):
    return struct.unpack_from("<I", msg, 54)[0]


class PowerUps(Case):
    def tick(self, **settings):
        self.settings.update(settings)
        bots._STATE["live_items"] = {"map": 1019, "extra": True, "mark": False}
        self.sent.clear()
        lf._live_items_tick()
        return bots._STATE["live_items"]

    def put(self, item):
        s = bots._STATE["live_items"]
        obj, (i, _old) = next(iter(s["objs"].items()))
        s["objs"][obj] = (i, item)
        return obj

    def test_the_recorded_message_without_a_setting(self):
        self.tick()
        self.assertEqual({m[50:].hex() for m in self.sent}, {"0200000004000000000100000000"})

    def test_walked_over_and_the_look(self):
        self.tick(live_items_touch=True)
        self.assertEqual({kind_of(m) for m in self.sent}, {5})
        for look, size in ((True, 30), (2, 20), (99, 60)):
            self.tick(live_items_look=look)
            self.assertEqual({kind_of(m) for m in self.sent}, {5 | 0x52 << 8 | size << 16})
        self.assertEqual(li.pick_kind(False, True) & 0xFF, 4)

    def test_the_plate_works_at_once_and_goes_in_no_slot(self):
        s = self.tick(live_items_at_once=True)
        obj = self.put(li.PLATE)
        got = lf._live_item_pickup(ME, b"\xb3" + struct.pack("<I", obj))
        self.assertEqual(got, [li.gone_msg(obj), li.used_msg(ME, li.PLATE, True)])
        self.assertEqual((s["held"], s.get("back", {})), ({}, {}))
        self.assertEqual(bots.live_damage(ME, BOT, 60.0), 0.0)
        obj = self.put(li.DAMAGE)
        self.assertEqual(lf._live_item_pickup(ME, b"\xb3" + struct.pack("<I", obj))[0], li.give_msg(ME, li.DAMAGE))

    def test_all_of_them_but_the_stimpack(self):
        self.tick(live_items_at_once="all")
        for item in (li.SCORE, li.AMMO, li.DAMAGE):
            self.assertEqual(lf._live_item_pickup(ME, b"\xb3" + struct.pack("<I", self.put(item)))[1], li.used_msg(ME, item, True))
        self.assertEqual(lf._live_item_pickup(ME, b"\xb3" + struct.pack("<I", self.put(li.STIM)))[0], li.give_msg(ME, li.STIM))

    def test_a_bot_uses_it_once(self):
        s = self.tick(live_items_at_once=True)
        obj = self.put(li.PLATE)
        bots._STATE["bots"][BOT]["pos"] = list(s["spots"][s["objs"][obj][0]][0])
        self.sent.clear()
        lf._live_items_tick()
        self.assertEqual(self.sent.count(li.used_msg(BOT, li.PLATE, True)), 1)
        self.assertFalse([m for m in self.sent if m[:1] == b"\xb5"])

    def test_the_life_ends_and_so_does_all_of_it(self):
        s = self.tick(live_items_at_once="all")
        for item in (li.SCORE, li.AMMO, li.DAMAGE, li.PLATE):
            lf._live_item_pickup(ME, b"\xb3" + struct.pack("<I", self.put(item)))
        s["stim"] = {ME: time.monotonic()}
        bots._PLAYERS[ME]["dead"] = True
        lf._live_items_tick()
        self.assertNotIn(ME, s["fx"])
        self.assertNotIn(ME, s["stim"])
        bots._PLAYERS[ME]["dead"] = False
        lf._live_items_tick()
        self.assertEqual((bots.live_points(ME), bots.live_damage(BOT, ME, 10.0)), (1.0, 10.0))

    def test_where_they_lie(self):
        maps = json.loads((ROOT / "sightline_dev" / "map_nav.json").read_text())
        nodes = [tuple(n[:3]) for n in maps["titan"]["nodes"]]

        def near(spots):
            return sum(sum((p[0] - n[0]) ** 2 + (p[2] - n[2]) ** 2 < 1e6 for n in nodes) for p in spots) / len(spots)
        far, mid = li.spots_for(1001, nodes), li.spots_for(1001, nodes, "middle")
        self.assertEqual((len(far), len(mid)), (13, 13))
        self.assertGreater(near(mid), 1.2 * near(far))
        self.assertEqual(li.spots_for(1019, nodes, "middle"), list(li.SPOTS[1019]))                 # recorded: as recorded
        self.assertEqual(len(li.spots_for(1001, nodes, "middle", 20)), 20)
        more = li.spots_for(1019, nodes, None, 18)
        self.assertEqual((more[:13], len(more)), (list(li.SPOTS[1019]), 18))


class NoGrenades(Case):
    def block(self, mode, **settings):
        self.settings.clear()
        self.settings.update(settings)
        d = {"weapons": [gun(1), gun(180, 2001, 5), gun(225), gun(229), gun(197, 2501, 7)] + [EMPTY] * 8, "drones": None}
        return [w[0][0] if w else 0 for w in lf._force_mode_weapon(d, mode)["weapons"][:5]]

    def test_the_modes(self):
        self.assertEqual(self.block(25)[2:4], [226, 230])                    # the original's: throwing knives and smoke
        for mode in lf.NO_GRENADE_MODES:
            for extra in ({}, {"pistol_own_sidearm": True}, {"pistol_own_sidearm": "role"}, {"mode_kit_roles": True},
                          {"mode_kit_roles": True, "shotgun_own_grenades": True}):
                self.assertEqual(self.block(mode, mode_no_grenades=True, **extra)[2:4], [0, 0], (mode, extra))
        self.assertEqual(self.block(25, mode_no_grenades=[70])[2:4], [226, 230])
        self.assertEqual(self.block(62, mode_no_grenades=True)[3], 229)       # Rocket Battle isn't one of them
        self.assertEqual(self.block(1, mode_no_grenades=True)[2:4], [225, 229])

    def test_the_role_that_would_give_them_back_is_not_named(self):
        seen = []
        self.patch(lf.gungame, "with_role", lambda tail, role, hold=0: seen.append((role, hold)) or role)
        self.settings["mode_no_grenades"] = True
        for mode, hold in ((25, 4), (64, 1)):
            self.settings["pistol_own_sidearm"] = "role"
            d = {"weapons": [gun(1), gun(180)] + [EMPTY] * 11, "tail": b"x" * 80, "drones": None}
            self.assertEqual(lf._force_mode_weapon(d, mode)["tail"], b"")
            self.assertEqual(seen[-1], (b"", hold))

    def test_bots(self):
        self.settings["mode_no_grenades"] = True
        d = {"weapons": [gun(180, 2001)] + [EMPTY] * 12, "drones": None}
        self.assertFalse(lf._kit_bot_block(d, 67)["weapons"][3])
        self.assertFalse(lf._bot_role_block(d, 25)["weapons"][2])


class OwnRocket(Case):
    def test_the_players_skin_on_the_modes_launcher(self):
        d = {"weapons": [gun(1), gun(198, 20044, 5)] + [EMPTY] * 11, "drones": None}
        self.assertEqual(lf._force_mode_weapon(d, 62)["weapons"][1][0], (249, 0xFFFF, 0))
        self.settings["rocket_own_skin"] = True
        self.assertEqual(lf._force_mode_weapon(d, 62)["weapons"][1][0], (249, 20044, 0))
        d["weapons"][1] = gun(180, 2001)
        self.assertEqual(lf._force_mode_weapon(d, 62)["weapons"][1][0], (249, 0xFFFF, 0))

    def test_a_bots(self):
        self.settings["rocket_own_skin"] = True
        d = {"weapons": [gun(249)] + [EMPTY] * 12, "drones": None}
        number, item, _uid = lf._bot_role_block(d, 62)["weapons"][1][0]
        self.assertEqual(number, 249)
        self.assertIn(item, lf._rocket_items())


class CyborgWishes(Case):
    def setUp(self):
        super().setUp()
        saved = dict(cyborg.S)
        self.addCleanup(lambda: (cyborg.S.clear(), cyborg.S.update(saved)))
        cyborg.reset(True)

    def test_ten_minutes(self):
        self.patch(lf, "room_time", lambda key: None)
        self.assertEqual(lf.bot_match_ms(54), 300000)
        self.settings["cyborg_minutes"] = 10
        self.assertEqual((lf.bot_match_ms(54), lf.bot_match_ms(1)), (600000, lf.mode_rule(1)["game_limit_time"]))

    def test_drone_boxes_in_place_of_drones(self):
        self.patch(bots, "_NAV", {"nodes": [[i * 100.0, 0.0, 0.0] for i in range(40)]})
        self.patch(lf, "_cyborg_loot_points", lambda: [[i * 100.0, 0.0, 0.0] for i in range(40)])
        self.assertEqual(lf._cyborg_human_drones(), [tuple(r) for r in cyborg.HUMAN_DRONES])
        self.assertEqual(lf._cyborg_lay_boxes(12, random), 0)
        self.settings["cyborg_drone_boxes"] = True
        self.assertEqual(lf._cyborg_human_drones(), [None] * 3)
        self.sent.clear()
        self.assertEqual(lf._cyborg_lay_boxes(12, random), 6)
        items = [struct.unpack_from("<H", m, 2)[0] for m in self.sent]
        self.assertTrue(set(items) <= set(lf.TBR_DRONE_ITEMS))
        got = lf._tbr_drone_give(ME, items[0])
        self.assertEqual(got[0][:1], b"\xfc")
        self.settings["cyborg_drone_boxes"] = 9
        self.assertEqual(lf._cyborg_lay_boxes(12, random), 9)

    def stick(self, humans, cyborgs):
        return lf._cyborg_stick(humans, cyborgs)

    def test_they_stick_to_the_last_humans(self):
        them = bots._STATE["bots"]
        them[BOT].update(team=cyborg.HUMAN, pos=[0.0, 0.0, 0.0])
        ents = list(range(THIRD, THIRD + 9))
        for i, e in enumerate(ents):
            them[e] = {"hp": 80.0, "team": cyborg.CYBORG, "pos": [5000.0, 0.0, 100.0 * i], "name": str(i), "path": [1, 2]}
        humans = [("player", ME, ("pid", 9)), ("bot", BOT, ("ent", BOT))]
        cy = [("bot", e, ("ent", e)) for e in ents]
        self.assertEqual(self.stick(humans, cy), 0)
        self.settings["cyborg_bots_stick"] = True
        self.assertEqual(self.stick(humans, cy[:3]), 0)                      # 2 of 5
        self.assertEqual(self.stick(humans, cy), 10)                         # 2 of 11
        self.assertEqual(them[BOT]["focus"], [0.0, 0.0, 900.0])              # the human bot to the player
        self.assertEqual(them[ents[0]]["focus"], [0.0, 0.0, 0.0])            # a cyborg to the nearest human
        self.assertEqual(them[ents[0]]["path"], [])
        them[ents[0]]["path"] = [3]
        self.stick(humans, cy)
        self.assertEqual(them[ents[0]]["path"], [3])                         # nobody moved: it goes on
        self.settings["cyborg_bots_stick"] = False
        self.stick(humans, cy)
        self.assertFalse([b for b in them.values() if b.get("focus")])

    def test_a_human_bot_holds_the_plain_gun_it_drops(self):
        d = {"weapons": [[(29, 20999, 5), 1, [(3, 3007, 1)] + [None] * 4]] + [gun(180), gun(225), gun(229), gun(197)] + [EMPTY] * 8,
             "drones": [(1, 2, 3)] * 3}
        w = lf._cyborg_plain_block(d)
        self.assertEqual((w["weapons"][0][0][0], w["weapons"][0][2], w["weapons"][0][0][2]), (29, [None] * 5, 0))
        self.assertNotEqual(w["weapons"][0][0][1], 20999)
        self.assertEqual((w["weapons"][1:4], w["drones"]), ([None] * 3, [None] * 3))
        self.assertEqual(w["weapons"][4], d["weapons"][4])


class CyborgLadder(unittest.TestCase):
    def setUp(self):
        saved = dict(gungame.S)
        self.addCleanup(lambda: (gungame.S.clear(), gungame.S.update(saved)))
        self.pool = gungame_week.load_pool()
        self.k = gungame_week.cyborg_list(self.pool)

    def lists(self, **kw):
        out = set()
        for i in range(80):
            gungame.start(rng=random.Random(i), weekly=True, **kw)
            out.add(gungame.S["set"])
        return out

    def test_the_weekly_ladders_stay_as_they_are(self):
        old = {k: v for k, v in self.pool.items() if k not in ("cyborg", "cyborg_list")}
        week = "2026-12-21"
        for k in range(gungame_week.LISTS):
            same = gungame_week.draw(self.pool, week, k) == gungame_week.draw(old, week, k)
            self.assertEqual(same, k != self.k)
        own = {e["base"] for kind in ("primary", "sidearm") for e in self.pool["cyborg"][kind]}
        ladder = gungame_week.draw(self.pool, week, self.k)
        self.assertEqual(len(ladder), 18)
        self.assertTrue({e["base"] for e in ladder[:-1]} <= own)
        self.assertEqual(ladder[-1]["slot"], 4)

    def test_when_it_is_played(self):
        self.assertEqual(self.lists(each_match=True), set(range(6)) - {self.k})
        self.assertEqual(self.lists(each_match=True, cyborg=True), set(range(6)))
        self.assertEqual(self.lists(cyborg="only"), {self.k})
        self.assertEqual(self.lists(), {0})

    def test_every_gun_can_be_given(self):
        for e in self.pool["cyborg"]["primary"] + self.pool["cyborg"]["sidearm"]:
            self.assertIn(e["base"], bots.GUNS)
            self.assertNotEqual(str(bots.GUNS[e["base"]].get("type")), "emp")
            self.assertNotIn(e["item"], lf.LOCKED_ITEMS)
            self.assertGreater(e["mag"], 0)


if __name__ == "__main__":
    unittest.main()
