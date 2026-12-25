# SPDX-License-Identifier: AGPL-3.0-only
"""Friends (Oct 29, the owner). Off unless
match_settings.json "friends": true, until a two-account test (the test
server have it on).

Kept by the main server in data/friends.json; a regional server calls the
functions marked @shared (shared.py), so a friend made on Europe is a
friend on North America too. Each server tells the main one who is on it
and where (note()), so a friend list shows friends online in any region.

What the game sends and reads (ironsight.exe; wstr8 = u8 byte length +
UTF-16LE, str8 = u8 byte length + bytes):

Client to server:
  65 <wstr8 call sign>                    Add Friend (by call sign, a name
                                          menu, the search panel; the game
                                          itself shows "Friend invitation
                                          sent to Agent %s.")
  5f <u16 answer> <u32 id> <wstr8 name>   the answer to a request from id:
                                          0x27da accept, 0x27db decline
                                          (0x140167d70 / 0x140168210)
  60 <u32 id>                             Remove Friend (0x1401e50fb)
  2c <u32 id> <str8 text>                 friend chat (0x14016676d)

Server to client (lobby parser 0x1402df790; the list 0x1400f05a0):
  61 <u16 n> n x friend                   FriendList (cleared first)
       friend = wstr8 name (32 bytes), u32 id, u16 level,
                u64 last seen (unix seconds), wstr8 clan (64 bytes)
  63 <u16 n> n x request                  FriendRequestList
       request = u32 id, wstr8 name, u64 time, wstr8 clan
  64 <u32 id> <u32 state> <u16 level>     ChangeFriendState (0 offline, 1
                                          lobby, 2 matching, 3 playing; 6
                                          reads as 1). Going offline stamps
                                          the last seen time.
  65 <u32 id> <wstr8 name> <u64> <wstr8 clan>  a request came in: the popup
                                          "Agent %s has sent you a Friend
                                          invitation." and the request list
  5f <u16 code> ...                       ResponseAddFriend: 0x27da / 0x27df
                                          add the friend (friend record +
                                          u32 state), 0x27db removes one
                                          (wstr8 name, u32 id); then the
                                          lobby scene (0x1402b91a0) reads
                                          u16 code, wstr8 name, u32 id and
                                          shows its message (0x27df "Agent %s
                                          has accepted your Friend
                                          invitation.", 2 declined, 3 list
                                          full, 0x27dd already asked...)
  60 <u32 id>                             a friend is gone from the list
  2c <u32 id> <str8 text>                 friend chat from id
GameMessage 1f codes: 0x280e + wstr8 "Agent %s is already in your Friend
list.", 0x280f + wstr8 "Agent %s isn't in your Friend list.", 0x280c "You
cannot interact with yourself.", 0x01 "Agent %s doesn't exist."
"""
from __future__ import annotations

import json
import os
import shutil
import struct
import threading
import time

from . import datadir
from . import matchstate
from .shared import shared

STATE_OFFLINE, STATE_LOBBY, STATE_MATCHING, STATE_PLAYING = 0, 1, 2, 3
MAX_FRIENDS = 100
REQUEST_DAYS = 30
NAME_CHARS, CLAN_CHARS = 16, 32
CHAT_BYTES = 200

ACCEPT, DECLINE = 0x27DA, 0x27DB
RESULT_ADDED = 0x27DA          # the answer's sender: the friend goes on the list
RESULT_REMOVED = 0x27DB
RESULT_ACCEPTED = 0x27DF       # the request's sender: "Agent %s has accepted ..."
RESULT_DECLINED = 0x0002
RESULT_FULL = 0x0003
RESULT_PENDING = 0x27DD
MSG_NO_AGENT, MSG_SELF, MSG_ALREADY, MSG_NOT_FRIEND = 0x0001, 0x280C, 0x280E, 0x280F

PATH = datadir.path("friends.json")

_KEPT = matchstate.__dict__.setdefault("FRIEND_STATE", {"lock": threading.RLock(), "doc": None, "path": None})
_lock = _KEPT["lock"]


def wstr8(text: str, chars: int = NAME_CHARS) -> bytes:
    data = (text or "")[:chars].encode("utf-16-le")
    return bytes([len(data)]) + data


def read_wstr8(p: bytes, o: int) -> tuple[str, int]:
    n = p[o] if o < len(p) else 0
    return p[o + 1:o + 1 + n].decode("utf-16-le", "replace"), o + 1 + n


def str8(text: str, limit: int = CHAT_BYTES) -> bytes:
    data = (text or "").encode("utf-8")[:limit]
    while data:
        try:
            data.decode("utf-8")
            break
        except UnicodeDecodeError:
            data = data[:-1]                 # no half a character at the end
    return bytes([len(data)]) + data


def read_str8(p: bytes, o: int) -> tuple[str, int]:
    n = p[o] if o < len(p) else 0
    return p[o + 1:o + 1 + n].decode("utf-8", "replace"), o + 1 + n


# ---------------------------------------------------------------- storage
# friends: account -> {friend account: since}; requests: to -> {from: time}; who: account -> {name, level, state, region,
# seen}; blocks: account -> {blocked account: since} (BlockUser 74)
PARTS = ("friends", "requests", "who", "blocks")


def _doc(path: str | None = None) -> dict:
    path = path or _KEPT["path"] or PATH
    with _lock:
        if _KEPT["doc"] is None or _KEPT["path"] != path:
            doc = _load(path)
            doc.setdefault("v", 1)
            _KEPT["doc"], _KEPT["path"] = doc, path
        # every time, not only when the file is read: the copy in memory outlives a hot reload, so one from before
        # "blocks" came (Dec 18) had none, and every friends list the regions asked for failed until Dec 22 (KeyError)
        doc = _KEPT["doc"]
        for part in PARTS:
            if not isinstance(doc.get(part), dict):
                doc[part] = {}
        return _KEPT["doc"]


def _load(path: str) -> dict:
    """The file; {} when there is none yet. One that can't be read right now raises (the next call tries again), and a
    broken one is put aside and the last good copy (.bak) used: both used to count as an empty list, and the next save
    wrote that over everyone's friends."""
    for p in (path, path + ".bak"):
        try:
            with open(p, encoding="utf-8") as fh:
                doc = json.load(fh)
            if isinstance(doc, dict):
                return doc
        except FileNotFoundError:
            if p == path and not os.path.exists(path + ".bak"):
                return {}
            continue
        except ValueError:
            pass
        if p == path:
            try:
                os.replace(path, f"{path}.broken-{int(time.time())}")
            except OSError:
                pass
    return {}


BACKUP_EVERY = 3600.0        # s between copies of the file to .bak


def _backup(path: str) -> None:
    bak = path + ".bak"
    try:
        if time.time() - os.path.getmtime(bak) < BACKUP_EVERY:
            return
    except OSError:
        pass
    try:
        shutil.copyfile(path, bak + ".tmp")
        os.replace(bak + ".tmp", bak)
    except OSError:
        pass


def _save() -> None:
    doc, path = _KEPT["doc"], _KEPT["path"] or PATH
    if doc is None:
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=1, sort_keys=True)
    _backup(path)                    # (the last good file, before this one takes its place)
    os.replace(tmp, path)


def use_path(path: str | None) -> None:
    """Point the store at another file (tests); None = data/friends.json."""
    with _lock:
        _KEPT["doc"], _KEPT["path"] = None, path


def _mine(doc: dict, aid) -> dict:
    return doc["friends"].setdefault(str(int(aid)), {})


def _expire(doc: dict, now: float) -> None:
    old = now - REQUEST_DAYS * 86400
    for to, frm in list(doc["requests"].items()):
        for f, t in list(frm.items()):
            if t < old:
                del frm[f]
        if not frm:
            del doc["requests"][to]


def _person(doc: dict, aid) -> dict:
    w = doc["who"].get(str(int(aid))) or {}
    return {"id": int(aid), "name": w.get("name") or "", "level": int(w.get("level") or 1),
            "state": int(w.get("state") or 0), "region": w.get("region") or "",
            "seen": int(w.get("seen") or 0)}


# ---------------------------------------------------------------- calls
@shared("friends")
def note(aid: int, name: str | None = None, level: int | None = None, state: int | None = None,
         region: str | None = None, now: float | None = None) -> None:
    """What a server knows of a player: call sign, level, where they are."""
    now = time.time() if now is None else now
    with _lock:
        doc = _doc()
        w = doc["who"].setdefault(str(int(aid)), {})
        changed = False
        if state == STATE_OFFLINE and region and w.get("state") and w.get("region") not in (None, "", region):
            region = state = None       # gone from one region, still on another
        for k, v in (("name", name), ("level", level), ("region", region)):
            if v is not None and w.get(k) != v:
                w[k] = v
                changed = True
        if state is not None:
            if w.get("state") != state:
                w["state"] = int(state)
                changed = True
            if state == STATE_OFFLINE:
                w["seen"] = int(now)
                changed = True
        if changed:
            _save()


@shared("friends")
def view(aid: int, now: float | None = None) -> dict:
    """{"friends": [person...], "requests": [person + "t"...]} for the lists."""
    now = time.time() if now is None else now
    with _lock:
        doc = _doc()
        _expire(doc, now)
        friends = [_person(doc, f) for f in sorted(_mine(doc, aid), key=int)]
        reqs = []
        for f, t in sorted((doc["requests"].get(str(int(aid))) or {}).items(), key=lambda kv: kv[1]):
            p = _person(doc, f)
            p["t"] = int(t)
            reqs.append(p)
        blocked = [_person(doc, b) for b in sorted(doc["blocks"].get(str(int(aid))) or {}, key=int)]
        return {"friends": friends, "requests": reqs, "blocks": blocked}


@shared("friends")
def friends_of(aid: int) -> list:
    with _lock:
        return sorted(int(f) for f in _mine(_doc(), aid))


@shared("friends")
def person(aid: int) -> dict:
    with _lock:
        return _person(_doc(), aid)


@shared("friends")
def online_named(name: str) -> dict:
    """The player online on any server with this call sign (case-blind), as
    person(); {} when nobody is (a whisper to another region, Nov 11)."""
    low = str(name or "").strip().lower()
    if not low:
        return {}
    with _lock:
        doc = _doc()
        for key, w in doc["who"].items():
            if int(w.get("state") or 0) and str(w.get("name") or "").strip().lower() == low:
                return _person(doc, key)
    return {}


@shared("friends")
def named(name: str) -> dict:
    """Anyone a server has noted with this call sign (case-blind), online or
    not, as person (an online one first); {} when nobody. View Info on a
    player this server's own accounts don't hold (Nov 22: View Info
    in the Messenger opened an empty card: the friend had only played on
    another region)."""
    low = str(name or "").strip().lower()
    if not low:
        return {}
    with _lock:
        doc = _doc()
        hits = [key for key, w in doc["who"].items() if str(w.get("name") or "").strip().lower() == low]
        if not hits:
            return {}
        hits.sort(key=lambda k: (not int((doc["who"][k] or {}).get("state") or 0), -int((doc["who"][k] or {}).get("seen") or 0)))
        return _person(doc, hits[0])


@shared("friends")
def request(frm: int, to: int, now: float | None = None) -> str:
    """frm asks to: "sent", "accepted" (to had asked frm already: friends
    now), "self", "already", "pending", "full", "their_full"."""
    now = time.time() if now is None else now
    frm, to = int(frm), int(to)
    if frm == to:
        return "self"
    with _lock:
        doc = _doc()
        _expire(doc, now)
        if str(to) in _mine(doc, frm):
            return "already"
        if str(frm) in (doc["requests"].get(str(to)) or {}):
            return "pending"
        if len(_mine(doc, frm)) >= MAX_FRIENDS:
            return "full"
        if str(to) in (doc["requests"].get(str(frm)) or {}):
            if len(_mine(doc, to)) >= MAX_FRIENDS:
                return "their_full"
            _befriend(doc, frm, to, now)
            _save()
            return "accepted"
        doc["requests"].setdefault(str(to), {})[str(frm)] = int(now)
        _save()
        return "sent"


def _befriend(doc: dict, a: int, b: int, now: float) -> None:
    _mine(doc, a)[str(b)] = int(now)
    _mine(doc, b)[str(a)] = int(now)
    for x, y in ((a, b), (b, a)):
        reqs = doc["requests"].get(str(x)) or {}
        reqs.pop(str(y), None)
        if not reqs:
            doc["requests"].pop(str(x), None)


@shared("friends")
def answer(to: int, frm: int, accept: bool, now: float | None = None) -> str:
    """to answers frm's request: "added", "declined", "none" (no such
    request), "full", "their_full"."""
    now = time.time() if now is None else now
    to, frm = int(to), int(frm)
    with _lock:
        doc = _doc()
        reqs = doc["requests"].get(str(to)) or {}
        if str(frm) not in reqs:
            return "already" if accept and str(frm) in _mine(doc, to) else "none"
        if not accept:
            reqs.pop(str(frm), None)
            if not reqs:
                doc["requests"].pop(str(to), None)
            _save()
            return "declined"
        if len(_mine(doc, to)) >= MAX_FRIENDS:
            return "full"
        if len(_mine(doc, frm)) >= MAX_FRIENDS:
            return "their_full"
        _befriend(doc, to, frm, now)
        _save()
        return "added"


@shared("friends")
def remove(aid: int, other: int) -> bool:
    aid, other = int(aid), int(other)
    with _lock:
        doc = _doc()
        had = _mine(doc, aid).pop(str(other), None) is not None
        had = (_mine(doc, other).pop(str(aid), None) is not None) or had
        if had:
            _save()
        return had


# ---------------------------------------------------------------- blocks
# Block / ignore (from ironsight.exe). The game asks with BlockUser 74 00 <wstr8 call sign> (block: the
# Messenger 0x14016a3f0, the "/block" chat command 0x14028f900, a room's or match's player menu 0x140174000 /
# 0x1402023c0) and 74 01 <wstr8 call sign> (unblock: "/unblock", the player menus). Its reply parser
# NetworkManager::on_block_user (0x1402de7d0) keeps the list the Messenger and the player menus use (Block /
# Unblock, "That player is already blocked.", gfx0001239):
#   74 00 <u32 id> <wstr8 name>    SID_InsertBlockUser: on the list, chat line "Agent %s has been blocked."
#   74 01 <u32 id>                 SID_DeleteBlockUser: off the list, "Agent %s has been removed from the blocked list."
#   74 02 {<u32 id> <wstr8 name>}  the whole list, read until the message ends (the lobby, with the friend lists)
# A block is one way and kept by the main server like the friends: the blocked player can't send a friend request
# or a Messenger message to the one who blocked them.
MAX_BLOCKS = 100


@shared("friends")
def block(aid: int, other: int, now: float | None = None) -> str:
    """"ok", "already", "self" or "full"."""
    aid, other = int(aid), int(other)
    if aid == other:
        return "self"
    now = time.time() if now is None else now
    with _lock:
        doc = _doc()
        mine = doc["blocks"].setdefault(str(aid), {})
        if str(other) in mine:
            return "already"
        if len(mine) >= MAX_BLOCKS:
            return "full"
        mine[str(other)] = int(now)
        _save()
        return "ok"


@shared("friends")
def unblock(aid: int, other: int) -> bool:
    with _lock:
        doc = _doc()
        mine = doc["blocks"].get(str(int(aid))) or {}
        had = mine.pop(str(int(other)), None) is not None
        if had:
            if not mine:
                doc["blocks"].pop(str(int(aid)), None)
            _save()
        return had


@shared("friends")
def blocks(aid: int, other: int) -> bool:
    """Has aid blocked other?"""
    with _lock:
        return str(int(other)) in (_doc()["blocks"].get(str(int(aid))) or {})


def block_added_msg(p: dict) -> bytes:
    return b"\x74\x00" + struct.pack("<I", int(p["id"])) + wstr8(p.get("name") or "")


def block_removed_msg(aid: int) -> bytes:
    return b"\x74\x01" + struct.pack("<I", int(aid))


def block_list_msg(people) -> bytes:
    return b"\x74\x02" + b"".join(struct.pack("<I", int(p["id"])) + wstr8(p.get("name") or "") for p in people)


# ---------------------------------------------------------------- mail
# Friend messages for a player on another server (Nov 4: a request
# they accepted never reached the inviter's game on the other region; its
# friend list stayed as it was, their status never changed there and they
# couldn't be removed until the inviter restarted the game). Each server
# pushes to its own players only, so the main server keeps these a short
# while (in memory: a player who is offline gets the lists when they come
# in) and each server collects its players' every few seconds.
MAIL_SECONDS = 120.0
MAIL_MAX = 50
_MAIL = _KEPT.setdefault("mail", {})        # str(account) -> [[time, message hex]]


@shared("friends")
def post(items, now: float | None = None) -> int:
    """items: [[account, message as hex], ...] to keep for that account."""
    now = time.time() if now is None else now
    n = 0
    with _lock:
        for to, msg in items or ():
            try:
                bytes.fromhex(str(msg))
                key = str(int(to))
            except (TypeError, ValueError):
                continue
            box = _MAIL.setdefault(key, [])
            box.append([now, str(msg)])
            del box[:-MAIL_MAX]
            n += 1
    return n


@shared("friends")
def collect(aids, now: float | None = None) -> dict:
    """The kept messages (hex, oldest first) of these accounts: {account: [...]}.
    Taken once; old ones are dropped."""
    now = time.time() if now is None else now
    out = {}
    with _lock:
        for key in list(_MAIL):
            box = [m for m in _MAIL[key] if now - m[0] <= MAIL_SECONDS]
            if box:
                _MAIL[key] = box
            else:
                del _MAIL[key]
        for a in aids or ():
            try:
                key = str(int(a))
            except (TypeError, ValueError):
                continue
            box = _MAIL.pop(key, None)
            if box:
                out[key] = [m[1] for m in box]
    return out


# ---------------------------------------------------------------- messages
def friend_record(p: dict, clan: str = "") -> bytes:
    return (wstr8(p.get("name") or "Agent") + struct.pack("<IHQ", int(p["id"]), max(1, int(p.get("level") or 1)),
                                                         int(p.get("seen") or 0))
            + wstr8(clan, CLAN_CHARS))


def list_msg(people, clan_of=lambda aid: "") -> bytes:
    """FriendList 61 (the game clears its list first)."""
    people = list(people)[:MAX_FRIENDS]
    return b"\x61" + struct.pack("<H", len(people)) + b"".join(friend_record(p, clan_of(p["id"])) for p in people)


def requests_msg(reqs, clan_of=lambda aid: "") -> bytes:
    reqs = list(reqs)[:MAX_FRIENDS]
    return b"\x63" + struct.pack("<H", len(reqs)) + b"".join(
        struct.pack("<I", int(r["id"])) + wstr8(r.get("name") or "Agent") + struct.pack("<Q", int(r.get("t") or 0))
        + wstr8(clan_of(r["id"]), CLAN_CHARS) for r in reqs)


def state_msg(aid: int, state: int, level: int = 1) -> bytes:
    return b"\x64" + struct.pack("<IIH", int(aid), int(state), max(1, int(level or 1)))


def incoming_msg(p: dict, now: float, clan: str = "") -> bytes:
    """RequestAddFriend 65: the popup and the request list."""
    return (b"\x65" + struct.pack("<I", int(p["id"])) + wstr8(p.get("name") or "Agent")
            + struct.pack("<Q", int(now)) + wstr8(clan, CLAN_CHARS))


def added_msg(p: dict, state: int, clan: str = "", code: int = RESULT_ADDED) -> bytes:
    """ResponseAddFriend 5f: the friend goes on the list; then the scene's
    part (u16 code, wstr8 name, u32 id) for its message. The game's lobby
    parser reads the record and the scene reads on from where it stopped,
    and if it started over instead it would read the same code, name and id
    from the record: right either way."""
    name = p.get("name") or "Agent"
    return (b"\x5f" + struct.pack("<H", code) + friend_record(p, clan) + struct.pack("<I", int(state))
            + struct.pack("<H", code) + wstr8(name) + struct.pack("<I", int(p["id"])))


def removed_msg(aid: int) -> bytes:
    """DeleteFriend 60: off the list."""
    return b"\x60" + struct.pack("<I", int(aid))


def chat_msg(frm: int, text: str) -> bytes:
    return b"\x2c" + struct.pack("<I", int(frm)) + str8(text)


def game_message(code: int, name: str | None = None) -> bytes:
    return b"\x1f" + struct.pack("<H", code) + (wstr8(name) if name is not None else b"")
