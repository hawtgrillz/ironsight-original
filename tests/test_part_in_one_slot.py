# SPDX-License-Identifier: AGPL-3.0-only
"""One part in one slot of a gun, in the game too (Dec 23, a player's Combat Crossbow: one scope in its first and third box,
slots 0 and 1; ammunition is always slot 2, a charm 3, a reticle 4: 1,737 guns in the original's own loadouts).
Client (test_loadout_items) keeps what the game keeps: an EquipAttachItem 56 fills the slot it names and empties none."""
import json
import os
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from sightline_dev import login_flow as lf  # noqa: E402
from test_loadout_items import Base, S, attach, equip, login  # noqa: E402

RULES = json.load(open(lf.ATTACH_SLOTS_PATH))
SLOTS = json.load(open(lf.UNLOCK_SLOTS_PATH))["slots"]
ITEMS = [(lf._ITEM_UID_BASE + i, x) for i, x in enumerate(SLOTS) if len(x) == 4]
PARTS = {}
for _uid, _x in ITEMS:
    if _x[0] == lf.ATTACHMENT_TYPE:
        PARTS.setdefault(_x[3], _uid)


def fitting(gun: int) -> list:
    """One item of each part the game's own rules let on this gun (its base index), by kind: [(kind, uid)]. Without the
    reticles: a match takes one off that has no scope to go in (_drop_lone_reticles)."""
    cat, out = RULES["gun_types"].get(str(gun)), []
    for att, uid in sorted(PARTS.items()):
        a = RULES["allow"].get(str(att)) or {}
        if (cat in (a.get("cats") or []) or gun in (a.get("guns") or [])) and gun not in (RULES["deny"].get(str(att)) or []) \
                and RULES["slots"][str(att)] != lf.RETICLE_SLOT:
            out.append((RULES["slots"][str(att)], uid))
    return out


def guns(every=False) -> list:
    """[(item uid, base index)] of the guns that take parts: one item of each, or every skin."""
    out, seen, hidden = [], set(), lf.locked_for(S.account_id)
    for uid, x in ITEMS:
        if uid not in hidden and x[0] == lf.WEAPON_TYPE and x[1] in (0, 1) and (every or x[3] not in seen) and fitting(x[3]) and lf._ref_for(uid):
            seen.add(x[3])
            out.append((uid, x[3]))
    return out


class OnePartOneSlotInTheGame(Base):
    def setUp(self):
        super().setUp()
        self.ms = {"progression": False}
        real = lf.match_settings
        p = mock.patch.object(lf, "match_settings", lambda: dict(real(), equip_settle_seconds=0, **self.ms))
        p.start()
        self.addCleanup(p.stop)

    def save(self, rows):
        json.dump({str(S.account_id): rows}, open(lf.EQUIP_PATH, "w"))

    def in_match(self, lo, gun):
        lf._set_active_loadout(S.account_id, lo)
        d = lf.apply_equips({"char": None, "weapons": [None] * 13, "emotes": [None] * 4, "gear": [None] * 10,
                             "drones": [None] * 3, "x1": [None] * 3}, S.account_id)
        return {i: r[2] for w in d["weapons"] if w and w[0] and w[0][2] == gun for i, r in enumerate(w[2]) if r}

    def same(self, c, lo, gun, want, note):
        self.assertEqual(c.parts(lo, gun), want, note)                          # what the game shows
        self.assertEqual(login(S.account_id).parts(lo, gun), want, note)        # ... after the next sign-in
        self.assertEqual(self.in_match(lo, gun), want, note)                    # ... and in a match

    def test_every_gun_a_part_put_in_another_slot(self):
        every = bool(os.environ.get("EVERY_SKIN"))
        done = 0
        for gun, base in guns(every):
            fits = fitting(base)
            own = {{10: 2, 11: 3, 12: 4}[k]: u for k, u in reversed(fits) if k in (10, 11, 12)}      # ammunition, charm
            fits = [f for f in fits if f[0] not in (10, 11, 12)]
            if not fits:
                continue
            part, other = fits[0], next((f for f in fits if f[0] != fits[0][0]), None)
            twin = next((f for f in fits if f[0] == part[0] and f[1] != part[1]), None)
            self.save({})
            c = login(S.account_id).feed(lf.equip_item(S(), equip(gun, 1)))
            c.feed(lf.equip_item(S(), equip(gun, 4)))
            for lo in (4, 1):                                                   # with the same gun in an earlier loadout, and without
                for at, uid in own.items():
                    c.feed(lf.equip_item(S(), attach(uid, lo, at, gun)))
                c.feed(lf.equip_item(S(), attach(part[1], lo, 0, gun)))
                want = {**own, 1: part[1]}
                c.feed(lf.equip_item(S(), attach(part[1], lo, 1, gun)))         # the same one, in the third box
                self.same(c, lo, gun, want, (base, lo))
                if twin is not None:
                    c.feed(lf.equip_item(S(), attach(twin[1], lo, 0, gun)))     # another of the kind: in the first one's place
                    self.same(c, lo, gun, {**want, 1: twin[1]}, (base, lo, "twin"))
                if other is not None:                                           # a second part, then the two change places
                    c.feed(lf.equip_item(S(), attach(part[1], lo, 1, gun)))
                    c.feed(lf.equip_item(S(), attach(other[1], lo, 0, gun)))
                    self.same(c, lo, gun, {**want, 0: other[1]}, (base, lo, "two"))
                    c.feed(lf.equip_item(S(), attach(part[1], lo, 0, gun)))     # it takes the other's place
                    self.same(c, lo, gun, {**own, 0: part[1]}, (base, lo, "over"))
                    c.feed(lf.equip_item(S(), attach(other[1], lo, 1, gun)))
                    self.same(c, lo, gun, {**own, 0: part[1], 1: other[1]}, (base, lo, "changed"))
            done += 1
        self.assertGreater(done, 70)                                            # (seven more take only ammunition or a charm)

    def test_every_gun_a_saved_double_is_one_after_the_sign_in(self):
        for gun, base in guns():
            fits = fitting(base)
            part = fits[0][1]
            twin = next((u for k, u in fits if k == fits[0][0] and u != part), part)
            frame = lambda at, uid: lf._attach_reply(gun, at, uid).hex()        # noqa: E731
            put = {"1:0:0": lf._equip_reply(0, 1, 0xFF, gun).hex()}
            for rows, want in (({f"att:1:{gun:x}:0": frame(0, part), f"att:1:{gun:x}:1": frame(1, part)}, {1: part}),
                               ({f"att:1:{gun:x}:0": frame(0, part), f"att:1:{gun:x}:1": frame(1, twin)}, {1: twin}),
                               ({f"att:{gun:x}:1": frame(1, twin), f"att:1:{gun:x}:0": frame(0, part)}, {0: part}),
                               ({f"att:{gun:x}:1": frame(1, part)}, {1: part})):
                self.save(dict(put, **rows))
                self.same(login(S.account_id), 1, gun, want, (base, list(rows)))

    def test_the_file_is_put_right_with_the_next_change_and_an_old_shared_part_comes_off(self):
        gun, base = next(g for g in guns() if g[1] == 194)                       # the Combat Crossbow
        scope, bipod = next(u for k, u in fitting(base) if k == 3), next(u for k, u in fitting(base) if k == 4)
        self.save({"1:0:1": lf._equip_reply(0, 1, 0xFF, gun).hex(), f"att:{gun:x}:1": lf._attach_reply(gun, 1, scope).hex(),
                   f"att:1:{gun:x}:0": lf._attach_reply(gun, 0, scope).hex()})
        c = login(S.account_id)
        c.feed(lf.equip_item(S(), attach(bipod, 1, 1, gun)))
        self.same(c, 1, gun, {0: scope, 1: bipod}, "")
        rows = json.load(open(lf.EQUIP_PATH))[str(S.account_id)]
        self.assertFalse([k for k in rows if k.startswith("att:") and k.count(":") == 2])
        self.assertEqual(sorted(k for k in rows if k.startswith("att:1:")), [f"att:1:{gun:x}:0", f"att:1:{gun:x}:1"])
        lf.remove_equip(S(), b"\x57\x01" + struct.pack("<QBB", scope, 1, 0))
        self.assertEqual(login(S.account_id).parts(1, gun), {1: bipod})

    def test_within_a_burst_the_slot_empties_at_its_end(self):
        gun, base = next(g for g in guns() if g[1] == 194)
        scope = next(u for k, u in fitting(base) if k == 3)
        self.save({})
        c = login(S.account_id).feed(lf.equip_item(S(), equip(gun, 1)))
        c.feed(lf.equip_item(S(), attach(scope, 1, 0, gun)))
        with mock.patch.object(lf, "_equip_burst", lambda aid, now=None: True), mock.patch.object(lf, "_settle_later", lambda *a: None):
            c.feed(lf.equip_item(S(), attach(scope, 1, 1, gun)))
            self.assertEqual(c.parts(1, gun), {0: scope, 1: scope})
        with mock.patch.object(lf, "_push_aid", lambda aid, frames: c.feed(frames)):
            lf._equip_settle(S.account_id)
        self.same(c, 1, gun, {1: scope}, "")

    def test_the_fault_with_the_setting_off(self):
        self.ms["part_in_one_slot"] = False
        gun, base = next(g for g in guns() if g[1] == 194)
        scope = next(u for k, u in fitting(base) if k == 3)
        self.save({})
        c = login(S.account_id).feed(lf.equip_item(S(), equip(gun, 1)))
        c.feed(lf.equip_item(S(), attach(scope, 1, 0, gun)))
        c.feed(lf.equip_item(S(), attach(scope, 1, 1, gun)))
        self.assertEqual(c.parts(1, gun), {0: scope, 1: scope})                 # the player's picture
        self.assertEqual(login(S.account_id).parts(1, gun), {1: scope})


if __name__ == "__main__":
    unittest.main()
