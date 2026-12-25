# SPDX-License-Identifier: AGPL-3.0-only
"""The unused modes the game still lists, opened raw with !mode (Nov 11): only with
match_settings "raw_modes" on, each on its closest match flow; Quick Play,
Create Match and the Settings dialog keep their stand-ins."""

from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from sightline_dev import custom_rooms as cr  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402

from test_room_join import A, Base  # noqa: E402


class Flows(unittest.TestCase):
    def test_each_raw_mode_has_a_flow(self):
        for m in lf.RAW_TDM_MODES:
            self.assertIn(m, lf.TEST_MODES)
            self.assertNotIn(m, lf.FFA_MODES)
        self.assertIn(45, lf.FFA_MODES)
        self.assertIn(45, lf.TEST_MODES)
        self.assertIn(48, lf.BOMB_MODES)
        self.assertIn(48, lf.SND_MODES)
        self.assertEqual(lf.bd_flag(48), 1)
        for m in (29, 32):
            self.assertIn(m, lf.BOT_MODES)
        self.assertNotIn(35, lf.RAW_MODES)                  # Clan Match: no script left

    def test_rules_under_the_base(self):
        r = lf.mode_rule(48)
        self.assertEqual(r["score"], lf._load_json_cached(lf.MODE_RULES_PATH, {})["5"]["score"])
        self.assertTrue(r["maps"] and 0 not in r["maps"])    # S&D's maps, not the season's 0
        self.assertEqual(r["rule"], "gamemode_rm")          # its own script
        self.assertEqual(lf.mode_rule(45)["score"], lf.mode_rule(2)["score"])   # not 1 kill
        self.assertEqual(lf.mode_rule(45)["maps"], [1021, 1011, 1022])
        self.assertEqual(lf.mode_rule(23)["game_limit_time"], 600000)
        self.assertEqual(lf.mode_rule(29)["maps"][0], 1017)
        self.assertIs(lf.mode_rule(23), lf.mode_rule(23))    # cached
        self.assertEqual(lf.mode_rule(1)["name"], "Team Deathmatch")

    def test_quick_play_and_create_match_keep_the_stand_ins(self):
        self.assertEqual(lf.pick_quick_mode([23]), 1)
        self.assertEqual(lf.pick_quick_mode([29]), 17)
        self.assertEqual(lf.pick_quick_mode([48]), 1)
        self.assertEqual(lf.custom_room_mode({"c": 23}), 1)
        self.assertEqual(lf.custom_room_mode({"c": 45}), 1)
        self.assertEqual(lf.custom_room_mode({"c": 32}), 17)


class ChatRaw(Base):
    settings = dict(Base.settings, raw_modes=True)

    def say(self, aid, text):
        t = text.encode("utf-16le")
        return lf.chat_command(self.s[aid], b"\x2b\x00" + bytes([len(t)]) + t + b"\x00\x00",
                               lambda s: lf._account_handle.get(s.account_id, "Player"))

    def test_takeover_on_one_of_its_maps(self):
        self.make()                                          # Rust: not a Takeover map
        out = self.say(A, "!mode takeover")
        room = cr.room_of(A)
        self.assertEqual(room["mode"], 23)
        self.assertIn(room["map"], [1004, 1005, 1006, 1008, 1009, 1011, 1013, 1014, 1015, 1016, 1017, 1020, 1024, 1025])
        self.assertEqual(lf._match_mode[self.s[A].launch_id], 23)
        self.assertIn("Resource Takeover".encode("utf-16le"), b"".join(out))
        self.assertIn("Team Deathmatch".encode("utf-16le"), out[-1])

    def test_ranked_is_search_and_destroy_on_a_bomb_map(self):
        self.make()
        self.say(A, "!mode ranked")
        room = cr.room_of(A)
        self.assertEqual(room["mode"], 48)
        self.assertTrue(lf.map_fits_mode(48, room["map"]))
        self.assertEqual(room["score"], lf.mode_rule(5)["score"])

    def test_br_solo_and_the_missions(self):
        self.make()
        self.say(A, "!mode brsolo")
        self.assertEqual(cr.room_of(A)["mode"], 45)
        self.assertIn(cr.room_of(A)["map"], (1021, 1011, 1022))
        self.say(A, "!mode Mission: EMP")
        self.assertEqual((cr.room_of(A)["mode"], cr.room_of(A)["map"]), (29, 1017))
        self.say(A, "!mode demolition")
        self.assertEqual((cr.room_of(A)["mode"], cr.room_of(A)["map"]), (32, 1006))

    def test_the_list_shows_them_and_the_lines_fit(self):
        out = self.say(A, "!mode")
        self.assertIn("takeover".encode("utf-16le"), b"".join(out))
        self.make()
        for word in ("!mode", "!mode nothing", "!mode cyborg", "!mode emp", "!mode brsolo"):
            for line in self.say(A, word):
                if line[:1] == b"\x39":
                    continue
                self.assertLessEqual(len(line), 400)
        for m in lf.RAW_MODES:
            text = ("Test: your game runs its own rules and HUD, the server plays it as "
                    f"{lf.RAW_FLOW_NAMES[m]}; objectives aren't built.")
            self.assertLessEqual(len(text), 127, m)
        self.assertLessEqual(len("Unused modes (test, objectives not built): !mode " + ", ".join(lf.RAW_CHAT_MODES) + "."), 127)

    def test_the_list_splits_built_modes(self):
        self.settings = dict(self.settings, cyborg_infection=True, takeover_waves=True)
        out = b"".join(self.say(A, "!mode"))
        self.assertIn("Modes with their own rules: !mode takeover, cyborg".encode("utf-16le"), out)
        self.assertNotIn("objectives not built): !mode takeover".encode("utf-16le"), out)

    def test_built_rules_say_so(self):
        # (Dec 9) Cyborg with its rules on said "objectives aren't built"
        self.make()
        texts = lambda word: b"".join(self.say(A, word))
        u = lambda text: text.encode("utf-16le")
        self.assertIn(u("objectives aren't built"), texts("!mode cyborg"))
        self.settings = dict(self.settings, cyborg_infection=True)
        t = texts("!mode cyborg")
        self.assertNotIn(u("objectives aren't built"), t)
        self.assertIn(u("Cyborg's own rules"), t)
        self.assertIn(u("Search and Destroy's rules"), texts("!mode ranked"))
        for m, line in lf.RAW_RULES_TEXT.items():
            self.assertLessEqual(len(f"The server runs {line}."), 127, m)

    def test_the_settings_dialog_gets_the_stand_in(self):
        self.make()
        room = cr.room_of(A)
        name = "Room".encode("utf-16le")
        p = (b"\x39\x00" + bytes([23, len(name)]) + name + struct.pack("<IBI", 1004, room["max"], 100)
             + b"\x00" + struct.pack("<I", room["sub_type"]) + b"\x00")
        lf.room_setting(self.s[A], p)
        self.assertEqual(cr.room_of(A)["mode"], 1)


class ChatRawOff(Base):
    def say(self, aid, text):
        t = text.encode("utf-16le")
        return lf.chat_command(self.s[aid], b"\x2b\x00" + bytes([len(t)]) + t + b"\x00\x00",
                               lambda s: lf._account_handle.get(s.account_id, "Player"))

    def test_off_by_default(self):
        self.make()
        out = self.say(A, "!mode takeover")
        self.assertEqual(cr.room_of(A)["mode"], 1)
        self.assertNotIn("takeover".encode("utf-16le"), b"".join(out))
        out = self.say(A, "!mode boxing")
        self.assertEqual(cr.room_of(A)["mode"], 1)
        self.assertNotIn("boxing".encode("utf-16le"), b"".join(out))


class Cut(unittest.TestCase):
    def test_flows_and_rules(self):
        for m in (4, 10, 42, 47, 51):
            self.assertIn(m, lf.TEST_MODES)
            self.assertNotIn(m, lf.FFA_MODES)
        for m in (7, 27, 52):
            self.assertIn(m, lf.ELIM_MODES)
            self.assertEqual(lf.bd_flag(m), 1)
        self.assertIn(44, lf.BOMB_MODES)
        self.assertIn(10, lf.NO_DRONE_MODES)
        self.assertNotIn(4, lf.NO_DRONE_MODES)
        for m in lf.CUT_MODES:
            r = lf.mode_rule(m)
            self.assertTrue(r.get("name") and r.get("maps") and r.get("score"), m)
            self.assertEqual(lf.custom_room_mode({"c": m}), 1)      # never from Create Match
            self.assertEqual(lf.pick_quick_mode([m]), 1)
        self.assertEqual(lf.mode_rule(44)["round_time"], 150000)
        self.assertEqual(lf.mode_rule(51)["game_limit_time"], 120000)
        self.assertEqual(lf.BOT_WEAPON_PROFILE[7], "sniper")
        self.assertEqual(lf.BOT_WEAPON_PROFILE[52], "melee")

    def test_kits(self):
        w = [[(101, 5, 77), 1, [None] * 5], [(180, 6, 78), 1, [None] * 5], [(224, 7, 79), 0, []],
             [(229, 8, 80), 0, []], [(197, 9, 81), 0, []]] + [None] * 4 + [[(0, 0xFFFF, 0), 0, []]] + [None] * 3
        box = lf._role_block({"weapons": w}, 52)["weapons"]
        self.assertEqual(box[4], [(0, 0xFFFF, 0), 0, []])    # boxing_player: the FIST, nothing else
        self.assertEqual([x for i, x in enumerate(box) if x and i not in (4, 9)], [])
        ffw = lf._role_block({"weapons": w}, 47)["weapons"]   # fire_fly_war_player
        self.assertEqual({i: x[0][0] for i, x in enumerate(ffw) if x and i != 9}, {1: 184, 3: 217, 4: 197})
        own_python = list(w)
        own_python[1] = [(184, 12, 99), 1, [None] * 5]
        self.assertEqual(lf._role_block({"weapons": own_python}, 47)["weapons"][1], own_python[1])
        self.assertEqual(lf.ROLE_SLOTS[47], (b"fire_fly_war_player", 1))
        sni = lf._force_mode_weapon({"weapons": list(w)}, 7)["weapons"]
        self.assertEqual(sni[0][0][0], lf.SNIPER_DEFAULT_GUN)  # an SMG isn't a bolt-action rifle


class ChatCut(Base):
    settings = dict(Base.settings, restored_modes=True)

    def say(self, aid, text):
        t = text.encode("utf-16le")
        return lf.chat_command(self.s[aid], b"\x2b\x00" + bytes([len(t)]) + t + b"\x00\x00",
                               lambda s: lf._account_handle.get(s.account_id, "Player"))

    def test_boxing_and_massive_snd(self):
        self.make()
        out = self.say(A, "!mode boxing")
        self.assertEqual(cr.room_of(A)["mode"], 52)
        self.assertEqual(cr.room_of(A)["score"], 5)
        self.assertIn("Boxing".encode("utf-16le"), b"".join(out))
        self.say(A, "!mode Sentinel Hunt")
        self.assertEqual(cr.room_of(A)["mode"], 51)
        self.say(A, "!mode massivetdm")                      # level_info.xml: MTDM on Downtown only
        self.assertEqual((cr.room_of(A)["mode"], cr.room_of(A)["map"]), (42, 1021))
        self.say(A, "!mode firefly")
        self.assertIn(cr.room_of(A)["map"], (1005, 1007))
        self.say(A, "!mode massivesnd")
        self.assertEqual(cr.room_of(A)["mode"], 44)
        self.assertTrue(lf.map_fits_mode(44, cr.room_of(A)["map"]))

    def test_listed_and_short(self):
        out = self.say(A, "!mode")
        self.assertIn("boxing".encode("utf-16le"), b"".join(out))
        self.assertNotIn("takeover".encode("utf-16le"), b"".join(out))     # raw_modes is another setting
        self.assertLessEqual(len("Cut modes (test): !mode " + ", ".join(lf.CUT_CHAT_MODES) + "."), 127)

    def test_raw_names_stay_off(self):
        self.make()
        self.say(A, "!mode takeover")
        self.assertEqual(cr.room_of(A)["mode"], 1)


class ChatDemolition(Base):
    """The 2019 Demolition: !mode demolition2019 with "demolition_mode"
    on (for the launcher that lists mode 72)."""
    settings = dict(Base.settings, demolition_mode=True)

    def say(self, aid, text):
        t = text.encode("utf-16le")
        return lf.chat_command(self.s[aid], b"\x2b\x00" + bytes([len(t)]) + t + b"\x00\x00",
                               lambda s: lf._account_handle.get(s.account_id, "Player"))

    def test_on_a_secure_point_map_with_its_goal(self):
        self.make()
        out = self.say(A, "!mode demolition2019")
        room = cr.room_of(A)
        self.assertEqual(room["mode"], 72)
        self.assertEqual(room["score"], 500)
        self.assertIn(room["map"], lf.mode_rule(14)["maps"])
        self.assertTrue(lf.map_fits_mode(72, room["map"]))
        self.assertEqual(lf._match_mode[self.s[A].launch_id], 72)
        self.assertIn("Demolition (2019)".encode("utf-16le"), b"".join(out))
        self.assertIn(72, lf.SCP_MODES)
        self.assertIn(72, lf.HIDDEN_MODES)

    def test_listed(self):
        out = self.say(A, "!mode")
        self.assertIn("demolition2019".encode("utf-16le"), b"".join(out))


class ChatDemolitionOff(Base):
    def say(self, aid, text):
        t = text.encode("utf-16le")
        return lf.chat_command(self.s[aid], b"\x2b\x00" + bytes([len(t)]) + t + b"\x00\x00",
                               lambda s: lf._account_handle.get(s.account_id, "Player"))

    def test_off_by_default(self):
        self.make()
        out = self.say(A, "!mode demolition2019")
        self.assertEqual(cr.room_of(A)["mode"], 1)
        self.assertNotIn("demolition".encode("utf-16le"), b"".join(out))


if __name__ == "__main__":
    unittest.main()
