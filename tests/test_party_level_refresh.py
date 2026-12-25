# SPDX-License-Identifier: AGPL-3.0-only
"""A party member's new level reaches the others' party list (Nov 22: the party slot kept the
level from when the party was made). Test server trial "party_level_refresh"."""
import struct
import unittest
from unittest import mock

from sightline_dev import login_flow, parties


class PartyLevelRefresh(unittest.TestCase):
    def setUp(self):
        parties.reset()
        self.addCleanup(parties.reset)
        self.sent = {}
        saved = (login_flow._push_aid, login_flow.match_settings, login_flow.parties_on, login_flow._level_of,
                 login_flow._handle, login_flow.clan_tag)
        self.addCleanup(lambda: (setattr(login_flow, "_push_aid", saved[0]), setattr(login_flow, "match_settings", saved[1]),
                                 setattr(login_flow, "parties_on", saved[2]), setattr(login_flow, "_level_of", saved[3]),
                                 setattr(login_flow, "_handle", saved[4]), setattr(login_flow, "clan_tag", saved[5])))
        login_flow._push_aid = lambda a, msgs: self.sent.setdefault(a, []).extend(msgs)
        login_flow.parties_on = lambda: True
        login_flow._level_of = lambda a: 37
        p = mock.patch.object(login_flow, "_known_level", lambda a: 37)
        p.start()
        self.addCleanup(p.stop)
        login_flow._handle = lambda a: "p%d" % a
        login_flow.clan_tag = lambda a: ""
        self.ms = saved[1]
        parties.invite(901, 902)
        parties.accept(902, 901)

    def _on(self, on, full=False):
        login_flow.match_settings = lambda: dict(self.ms(), party_level_refresh=on, party_member_looks=False,
                                                 party_packets_full=full)

    def test_new_level_to_every_member(self):
        self._on(True)
        login_flow._party_level_refresh(902, 39)
        for a in (901, 902):
            msgs = self.sent[a]
            self.assertEqual(msgs[0][:1], b"\xe7")
            e4 = [m for m in msgs if m[:1] == b"\xe4"]
            self.assertEqual(len(e4), 2)
            lv = {}
            for m in e4:
                o = 1 + 1 + m[1]
                aid = struct.unpack_from("<I", m, o)[0]
                lv[aid] = struct.unpack_from("<H", m, len(m) - 2)[0]
            self.assertEqual(lv, {901: 37, 902: 39})
            self.assertEqual(msgs[-1][:1], b"\xe9")

    def test_off_nothing(self):
        self._on(False)
        login_flow._party_level_refresh(902, 39)
        self.assertEqual(self.sent, {})

    def test_off_but_full_packets_the_member_record_only(self):
        # party_packets_full: the others get the member's f4 with the new level, no list again
        self._on(False, full=True)
        login_flow._party_level_refresh(902, 39)
        self.assertEqual(list(self.sent), [901])
        (m,) = self.sent[901]
        self.assertEqual(m, parties.update_msg("p902", 902, 39, "", state=parties.STATE_LOBBY))

    def test_no_party_nothing(self):
        self._on(True)
        login_flow._party_level_refresh(999, 39)
        self.assertEqual(self.sent, {})



def levels(msgs):
    lv = {}
    for m in msgs:
        if m[:1] == b"\xe4":
            aid = struct.unpack_from("<I", m, 2 + m[1])[0]
            lv[aid] = struct.unpack_from("<H", m, len(m) - 2)[0]
    return lv


class RegionalServer(PartyLevelRefresh):
    """Dec 15 (a player: a party mate stuck at level 1 in the party list, their profile right). On a regional
    server the award runs on the main server, which has no party: the level gained is passed on where the party is;
    a member with no copy of their progress here gets the main server's level instead of 1."""

    def test_award_on_the_main_server_refreshes_the_party_here(self):
        self._on(True)

        class Remote:
            worker_link = False

            def call(self, aid, op, args):
                return {"state": None, "result": {"level_before": 12, "level": 13}}
        with mock.patch.dict(login_flow._KEEP, {"progress_remote": Remote()}), \
                mock.patch.object(login_flow, "WORKER_INDEX", 0):
            login_flow.progress_change(902, "match", {})
        self.assertEqual(levels(self.sent[901]), {901: 37, 902: 13})

    def test_no_level_change_nothing(self):
        self._on(True)

        class Remote:
            worker_link = False

            def call(self, aid, op, args):
                return {"state": None, "result": {"level_before": 12, "level": 12}}
        with mock.patch.dict(login_flow._KEEP, {"progress_remote": Remote()}), \
                mock.patch.object(login_flow, "WORKER_INDEX", 0):
            login_flow.progress_change(902, "match", {})
        self.assertEqual(self.sent, {})

    def test_missing_copy_asks_the_main_server(self):
        self._on(True)
        with mock.patch.object(login_flow, "_known_level", lambda a: None), \
                mock.patch.object(login_flow, "progress_state", lambda a, **k: {"level": 24}), \
                mock.patch.object(login_flow.progress, "wallet", lambda st: {"level": st["level"]}):
            self.assertEqual(login_flow._party_level_of(901), 24)
        with mock.patch.object(login_flow, "_known_level", lambda a: None), \
                mock.patch.object(login_flow, "progress_state", lambda a, **k: None):
            self.assertEqual(login_flow._party_level_of(901), 1)


if __name__ == "__main__":
    unittest.main()
