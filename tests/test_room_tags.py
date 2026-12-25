# SPDX-License-Identifier: AGPL-3.0-only
"""Room list records carry the player's title, emblem and dog tag (Nov 21:
the name card on the map vote is empty). Official records: title, emblem, dog
tag item indexes, then 1200, 1200. match_settings "room_user_tags"."""

from pathlib import Path
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sightline_dev import login_flow  # noqa: E402


def _tail(rec: bytes) -> tuple:
    return struct.unpack_from("<5H", rec, len(rec) - 10)


class RoomTags(unittest.TestCase):
    def setUp(self):
        self.addCleanup(login_flow._account_handle.pop, 4242, None)
        login_flow._account_handle[4242] = "Tagged"

    def test_off_by_default(self):
        with mock.patch.object(login_flow, "match_settings", return_value={}):
            rec = login_flow._room_user("Tagged", 1, 1, 10)
        self.assertEqual(_tail(rec), (0, 0, 0, 0, 0))

    def test_a_players_title_emblem_and_dog_tag(self):
        with mock.patch.object(login_flow, "match_settings", return_value={"room_user_tags": True}), \
                mock.patch.object(login_flow, "custom_item_indexes", return_value=[12109, 14115, 8580]):
            rec = login_flow._room_user("Tagged", 1, 1, 10)
        self.assertEqual(_tail(rec), (14115, 12109, 8580, 1200, 1200))
        self.assertEqual(rec[-11], 0)                     # the u8 before them, as official (556 of 576)

    def test_a_bot_and_an_unknown_name(self):
        with mock.patch.object(login_flow, "match_settings", return_value={"room_user_tags": True}):
            for name in ("[BOT] Ava", "nobody-signed-in"):
                self.assertEqual(_tail(login_flow._room_user(name, 0, 1, 1)), (0, 0, 0, 1200, 1200))

    def test_the_record_length_is_unchanged(self):
        with mock.patch.object(login_flow, "match_settings", return_value={}):
            off = login_flow._room_user("Tagged", 1, 1, 10)
        with mock.patch.object(login_flow, "match_settings", return_value={"room_user_tags": True}), \
                mock.patch.object(login_flow, "custom_item_indexes", return_value=[12001, 14001, 8501]):
            on = login_flow._room_user("Tagged", 1, 1, 10)
        self.assertEqual(len(off), len(on))


if __name__ == "__main__":
    unittest.main()
