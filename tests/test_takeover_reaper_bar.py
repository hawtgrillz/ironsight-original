# SPDX-License-Identifier: AGPL-3.0-only
"""The Metal Reaper's health bar only as it comes (Nov 15): the game
shows it with the trigger the group before the Reaper's sends when cleared,
15 s early. With takeover_reaper_bar_late the marker moves then and that
trigger waits until just before the Reaper comes. takeover.group_done /
later_msgs."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import takeover as tk  # noqa: E402


def name(m):
    return m[2:2 + m[1]] if m[:1] == b"\x98" else None


def body(m):
    return m[2 + m[1] + 4:]


class ReaperBar(unittest.TestCase):
    def setUp(self):
        saved = dict(tk.S)
        self.addCleanup(lambda: (tk.S.clear(), tk.S.update(saved)))
        tk.reset(True, 1022)
        self.assertEqual(tk.groups()[2]["zone"], "c")
        self.assertEqual(tk.groups()[3]["zone"], tk.REAPER_ZONE)

    def test_as_the_game_by_default(self):
        tk.S["group"] = 2
        out = tk.group_done(100.0)
        self.assertEqual([name(m) for m in out], [b"main_t_msg2"])
        self.assertEqual([name(m) for m in tk.later_msgs(100.0 + tk.MSG2_AFTER_S)], [b"main_t_msg2_2"])

    def test_late_the_marker_moves_now_the_bar_as_it_comes(self):
        tk.S["group"] = 2
        out = tk.group_done(100.0, reaper_bar_late=True)
        self.assertEqual(out, [b"\xc4" + tk.start_state()])           # no trigger: no banner, no bar
        self.assertEqual(tk.S["marker"], "e")
        ents = out[0][1 + 8 + 1 + 24 + 1 + 4:]
        self.assertEqual([(ents[i:i + 8], ents[i + 8]) for i in range(0, len(ents), 9)],
                         [(tk.HUD_KEYS["a"], 0), (tk.HUD_KEYS["b"], 0), (tk.HUD_KEYS["c"], 0), (tk.HUD_KEYS["e"], 1)])
        comes = 100.0 + tk.NEXT_AFTER_S
        self.assertEqual(tk.later_msgs(comes - tk.REAPER_BAR_LEAD_S - 0.1), [])
        bar = tk.later_msgs(comes - tk.REAPER_BAR_LEAD_S)
        self.assertEqual([name(m) for m in bar], [b"main_t_msg2"])
        self.assertEqual(body(bar[0]), b"")                            # as the game's own (type none)
        appeared = tk.later_msgs(comes)
        self.assertEqual([name(m) for m in appeared], [b"main_t_msg2_2"])
        self.assertEqual(body(appeared[0]), tk._state(tk.START_TAKE_KEY))
        self.assertEqual(tk.S["later"], [])

    def test_late_leaves_the_other_groups_alone(self):
        tk.S["group"] = 0
        self.assertEqual([name(m) for m in tk.group_done(100.0, reaper_bar_late=True)], [b"main_t_msg0"])
        tk.S["group"] = 3                                             # the Reaper's own: on to zone a
        self.assertEqual([name(m) for m in tk.group_done(200.0, reaper_bar_late=True)], [b"main_t_msg3"])

    def test_old_entries_kept_through_a_reload(self):
        tk.S["later"] = [(50.0, "main_t_msg1_2")]                      # before this change: (time, name)
        self.assertEqual([name(m) for m in tk.later_msgs(51.0)], [b"main_t_msg1_2"])


if __name__ == "__main__":
    unittest.main()
