#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Replace one file inside an Ironsight .wpg (RPKG v1) archive, in place.

    python3 wpg_patch.py ui.wpg "ui\\img\\intro_title.jpg" new_title.jpg
    python3 wpg_patch.py ui.wpg "ui\\img\\intro_title.jpg" --restore
    python3 wpg_patch.py script.wpg "script\\operation_info.xml" --slot new.slot <sha256>

The game's loader (ironsight.exe 0x1403B4630) refuses an archive unless its
entries lie back to back in index order, right after the index, and the last
one ends exactly at the end of the file (each offset must equal the running
total of the sizes before it; the total must equal the file size). So the
new content goes into the entry's own slot, the same number of bytes: a
zlib stream made exactly that long (the content's compressed blocks, then
empty stored blocks as padding), behind the u32 uncompressed size, as the
game stores compressed entries (flag 0x1). Nothing else in the file changes.

The game's own bytes of that slot are kept next to the archive
(<archive>.orig-<hash of the name>) and --restore writes them back. An
archive patched the old way (content appended at the end, the entry pointed
at it, a JSON trailer: the 2026.10.26.1 test launcher, which the game
refused to load) is put back first. Running it again with the same file
changes nothing.

--slot writes a ready-made slot (the entry's exact bytes, built ahead for
an encrypted entry, flags 0x3, which this script doesn't encrypt), only over
the game's own bytes: <sha256> is theirs, and a slot that is neither those
nor the new bytes is left alone (another game version). A slot an earlier
--slot wrote (its saved original is the game's own bytes) takes the new one
too. Used for the battle passes' dates in script\\operation_info.xml
(2026.10.26.7), the store prices (2026.10.26.8) and the lobby's top bar
(2026.10.26.9). A slot of another length rebuilds the archive with the
entry grown (battle passes 1-3, 2026.10.26.12); --restore puts the
game's bytes back the same way.

    python3 wpg_patch.py script.wpg "script\\item_list.xml" --slot new.slot <sha256> <known>
    python3 wpg_patch.py <game>\\data --restore-others Prepare-IronsightGame.ps1      (see restore_others)

<known> (optional, comma-separated SHA-256s): the slots earlier launchers
wrote there. A slot holding one of them takes the new one even when the
saved original is missing or isn't the game's bytes (Nov 6, a player: their
saved originals didn't match, so every update replacing an earlier one
stopped at 2026.10.29.3 / 2026.11.04.2 and their game never got the new
guns). A bad saved original is moved aside (<side>.bad), and when the slot
holds the game's own bytes, they are saved again.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import struct
import sys
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import wpg_extract  # noqa: E402

ENTRY = wpg_extract.ENTRY_SIZE
TRAILER = b"RVLPATCH"          # the old (refused) layout: marker + u32 json length + json, at the very end
EMPTY_STORED = b"\x00\x00\x00\xff\xff"     # a non-final stored block of 0 bytes (byte aligned)
FINAL_EMPTY = b"\x01\x00\x00\xff\xff"      # the final stored block, 0 bytes


def _find(fh, name: str):
    fh.seek(0)
    head = fh.read(140)
    if head[:4] != b"RPKG":
        raise ValueError("not an RPKG archive")
    count = struct.unpack_from("<I", head, 136)[0]
    index = fh.read(count * ENTRY)
    for i in range(count):
        o = i * ENTRY
        n = index[o:o + 128].split(b"\0")[0].decode("latin-1")
        if n.lower() == name.lower():
            off, size, flags = struct.unpack_from("<III", index, o + 128)
            return 140 + o, off, size, flags
    raise KeyError(name)


def check_layout(path: str) -> None:
    """Raise ValueError unless the archive passes the game's own check."""
    with open(path, "rb") as fh:
        head = fh.read(140)
        count = struct.unpack_from("<I", head, 136)[0]
        index = fh.read(count * ENTRY)
        fh.seek(0, os.SEEK_END)
        end = fh.tell()
    at = (count + 1) * ENTRY
    for i in range(count):
        name = index[i * ENTRY:i * ENTRY + 128].split(b"\0")[0]
        off, size, flags = struct.unpack_from("<III", index, i * ENTRY + 128)
        if not name or off != at or size > 0x6400000 or flags & ~3:
            raise ValueError(f"entry {i} out of place (offset {off}, expected {at})")
        at += size
    if at != end:
        raise ValueError(f"the entries end at {at}, the file at {end}")


def _side_path(path: str, name: str) -> str:
    return path + ".orig-" + hashlib.sha256(name.lower().encode("latin-1")).hexdigest()[:12]


def _flush(fh) -> None:
    """On the disk now, not in Windows' memory: a power cut after this keeps it."""
    fh.flush()
    os.fsync(fh.fileno())


def _drop(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass


def save_side(side: str, body: bytes) -> None:
    """Keep the game's own bytes beside the archive, whole and on the disk, before anything in the archive changes. A full
    disk or a power cut here leaves the archive as it was, and no half file."""
    tmp = side + ".tmp"
    try:
        with open(tmp, "wb") as out:
            out.write(body)
            _flush(out)
        os.replace(tmp, side)
    except BaseException:
        _drop(tmp)
        raise


def _whole(body: bytes, flags: int) -> bool:
    """Could these saved bytes be an entry stored with these flags? A half or empty file is not."""
    try:
        if flags & 0x2:                          # encrypted: u32 length, then whole 16-byte blocks that hold it
            return len(body) > 4 and 0 < struct.unpack_from("<I", body)[0] <= len(body) - 4
        if flags & 0x1:
            wpg_extract.unpack(body, flags)
        return len(body) > 0
    except (ValueError, struct.error, zlib.error):
        return False


def _undo_old(fh) -> bool:
    """Put back an archive patched the old way (appended content + trailer)."""
    fh.seek(0, os.SEEK_END)
    end = fh.tell()
    if end < 12:
        return False
    fh.seek(end - 12)
    tail = fh.read(12)
    if tail[:8] != TRAILER:
        return False
    n = struct.unpack_from("<I", tail, 8)[0]
    fh.seek(end - 12 - n)
    saved = json.loads(fh.read(n).decode("utf-8"))
    length = saved.pop("_length", None)
    for key, orig in saved.items():
        pos, _off, _size, _flags = _find(fh, key)
        fh.seek(pos + 128)
        fh.write(struct.pack("<III", *orig))
    fh.seek(length if length is not None else end - 12 - n)
    fh.truncate()
    return True


def _pad_group(n: int) -> bytes:
    """n empty fixed-Huffman blocks (10 bits each: BFINAL 0, BTYPE 01, the
    7-bit end-of-block code) and an empty non-final stored block, from a byte
    boundary back to one: ceil((10 n + 3) / 8) + 4 bytes (5, 6, 7, 9, ...)."""
    bits = [0, 1, 0] + [0] * 7
    stream = bits * n + [0, 0, 0]
    stream += [0] * (-len(stream) % 8)
    out = bytearray()
    for i in range(0, len(stream), 8):
        out.append(sum(b << k for k, b in enumerate(stream[i:i + 8])))
    return bytes(out) + b"\x00\x00\xff\xff"


PAD_GROUPS = {len(_pad_group(n)) % 5: _pad_group(n) for n in (3, 2, 1, 0)}     # residue -> group
PAD_GROUPS.setdefault(3, _pad_group(1) + _pad_group(2))                          # 6 + 7 bytes


def fit(content: bytes, length: int) -> bytes:
    """`content` as the game stores a compressed entry (u32 size + zlib
    stream), exactly `length` bytes long. ValueError if it can't fit."""
    co = zlib.compressobj(9, zlib.DEFLATED, -15)
    body = co.compress(content) + co.flush(zlib.Z_SYNC_FLUSH)        # ends byte aligned
    fixed = 4 + 2 + len(body) + len(FINAL_EMPTY) + 4
    pad = length - fixed
    group = PAD_GROUPS[pad % 5]
    if pad < len(group):
        raise ValueError(f"the new file needs {fixed + len(group)} bytes, the slot has {length}")
    rest = pad - len(group)
    stream = (b"\x78\xda" + body + group + EMPTY_STORED * (rest // len(EMPTY_STORED)) + FINAL_EMPTY
              + struct.pack(">I", zlib.adler32(content) & 0xFFFFFFFF))
    out = struct.pack("<I", len(content)) + stream
    if len(out) != length or zlib.decompress(stream) != content:
        raise ValueError("could not make the slot length")
    return out


def patch(path: str, name: str, content: bytes) -> bool:
    """Put `content` in the entry's slot. True if the file changed."""
    with open(path, "r+b") as fh:
        changed = _undo_old(fh)
        pos, off, size, flags = _find(fh, name)
        if flags != 0x1:
            raise ValueError(f"{name} is stored with flags {flags}, only plain compressed entries are supported")
        fh.seek(off)
        current = fh.read(size)
        if wpg_extract.unpack(current, flags) == content:
            return changed                                 # already this file
        blob = fit(content, size)
        side = _side_path(path, name)
        if not os.path.exists(side):
            save_side(side, current)                       # the game's own bytes, once
        fh.seek(off)
        fh.write(blob)
        _flush(fh)
    check_layout(path)
    return True


def _rebuild(path: str, name: str, body: bytes) -> None:
    """Write the archive again with this entry's bytes, whatever their
    length: every entry stays back to back after the index, as the game's
    loader checks, and the offsets after it move. Written to a new file and
    swapped in, so a failure leaves the archive as it was."""
    with open(path, "rb") as fh:
        data = fh.read()
    count = struct.unpack_from("<I", data, 136)[0]
    index = bytearray(data[140:140 + count * ENTRY])
    parts, at, found = [], (count + 1) * ENTRY, False
    for i in range(count):
        o = i * ENTRY
        n = index[o:o + 128].split(b"\0")[0].decode("latin-1")
        off, size, _flags = struct.unpack_from("<III", index, o + 128)
        part = body if n.lower() == name.lower() else data[off:off + size]
        found = found or n.lower() == name.lower()
        struct.pack_into("<II", index, o + 128, at, len(part))
        parts.append(part)
        at += len(part)
    if not found:
        raise KeyError(name)
    tmp = path + ".rebuild.tmp"
    try:
        with open(tmp, "wb") as out:
            out.write(data[:140])
            out.write(bytes(index))
            for part in parts:
                out.write(part)
            _flush(out)
        check_layout(tmp)
        os.replace(tmp, path)
    except BaseException:
        _drop(tmp)                                         # a full disk: don't leave half an archive on it
        raise


def _set_side_aside(side: str) -> None:
    """Keep a saved original that isn't the game's bytes as <side>.bad
    (never deleted; a later one gets a number)."""
    dest, n = side + ".bad", 1
    while os.path.exists(dest):
        n += 1
        dest = f"{side}.bad{n}"
    os.replace(side, dest)


def patch_slot(path: str, name: str, new_slot: bytes, expect_sha256: str, known=()) -> bool:
    """Write a ready-made slot over the game's own bytes. True if the file
    changed; ValueError if the slot holds something else. A slot of another
    length (an entry that had to grow: the battle pass steps with passes
    1-3 added, Oct 26) rebuilds the archive around it. known: SHA-256s of
    slots earlier launchers wrote there, replaced even without a good saved
    original (see the module notes)."""
    want = expect_sha256.strip().lower()
    known = {k.strip().lower() for k in known if k and k.strip()}
    with open(path, "r+b") as fh:
        changed = _undo_old(fh)
        _pos, off, size, _flags = _find(fh, name)
        fh.seek(off)
        current = fh.read(size)
        if current == new_slot:
            return changed                                 # already patched
        side = _side_path(path, name)
        saved = None
        if os.path.exists(side):
            with open(side, "rb") as src:
                saved = src.read()
        saved_ok = saved is not None and hashlib.sha256(saved).hexdigest().lower() == want
        current_sha = hashlib.sha256(current).hexdigest().lower()
        if current_sha == want:
            if saved is not None and not saved_ok:
                _set_side_aside(side)                       # the game's bytes are here: save them again
            if not saved_ok:
                save_side(side, current)                    # the game's own bytes, once
        elif not saved_ok:
            # an earlier patch of ours (2026.10.26.8's store prices under
            # 2026.10.26.9's) normally comes with the game's bytes saved
            # (Oct 26); without them, only a slot we know we wrote
            if current_sha not in known:
                raise ValueError(f"{name} is not the version this patch was made for")
            if saved is not None:
                _set_side_aside(side)
        if len(new_slot) == size:
            fh.seek(off)
            fh.write(new_slot)
            _flush(fh)
            grow = False
        else:
            grow = True
    if grow:
        _rebuild(path, name, new_slot)
    check_layout(path)
    return True


def restore(path: str, name: str) -> bool:
    """Write the game's own bytes back into the slot. True if it changed. The saved copy goes only once they are on the
    disk; one that is not a whole entry is set aside (.bad) and the archive stays as it is."""
    side = _side_path(path, name)
    orig = None
    with open(path, "r+b") as fh:
        changed = _undo_old(fh)
        pos, off, size, flags = _find(fh, name)
        if os.path.exists(side):
            with open(side, "rb") as src:
                orig = src.read()
            if not _whole(orig, flags):
                _set_side_aside(side)
                raise ValueError(f"{name}: the saved original is damaged, nothing was changed")
            if len(orig) == size:
                fh.seek(off)
                fh.write(orig)
                _flush(fh)
                changed = True
    if orig is not None and len(orig) != size:
        _rebuild(path, name, orig)                           # an entry that had grown
        changed = True
    if os.path.exists(side):
        os.remove(side)
    return changed


def restore_others(data: str, keep) -> list:
    """Every archive in the folder `data`: the entries with saved bytes beside the archive get them back, but not the
    ones in `keep` ({(archive file name, entry)}, lower case: the caller's own files, which patch_slot replaces itself).
    Returns the lines to say."""
    said = []
    for file in sorted(os.listdir(data)):
        path = os.path.join(data, file)
        if not file.lower().endswith(".wpg") or not os.path.isfile(path):
            continue
        sides = {f for f in os.listdir(data) if f.lower().startswith(file.lower() + ".orig-") and "." not in f[len(file) + 6:]}
        if not sides:
            continue
        try:
            with open(path, "rb") as fh:
                head = fh.read(140)
                if head[:4] != b"RPKG":
                    continue
                index = fh.read(struct.unpack_from("<I", head, 136)[0] * ENTRY)
            names = [index[o:o + 128].split(b"\0")[0].decode("latin-1") for o in range(0, len(index), ENTRY)]
            for name in names:
                if os.path.basename(_side_path(path, name)) in sides and (file.lower(), name.lower()) not in keep:
                    try:
                        restore(path, name)
                        said.append(f"{name}: the game's own again")
                    except ValueError as exc:              # this one only; the others still come back
                        said.append(f"{name}: not changed ({exc})")
        except (OSError, ValueError, KeyError, struct.error) as exc:
            said.append(f"{file}: not changed ({type(exc).__name__}: {exc})")
    return said


def slots_of(prepare: str) -> set:
    """{(archive file name, entry)} of the files that Prepare script puts in ($gameSlots), lower case."""
    with open(prepare, encoding="utf-8-sig") as fh:
        text = fh.read().replace("\r\n", "\n")
    a = text.index("$gameSlots = @(\n")
    out = set()
    for m in re.finditer(r"@\{\n(.*?)\n\s*\}", text[a:text.index("\n)\n", a) + 2], re.S):
        f = dict(re.findall(r"^\s*(\w+) = '([^']*)'$", m.group(1), re.M))
        out.add((f["Archive"].split("\\")[-1].lower(), f["Entry"].lower()))
    if not out:
        raise ValueError("no files of this launcher found in " + os.path.basename(prepare))
    return out


def main() -> int:
    if len(sys.argv) == 4 and sys.argv[2] == "--restore-others":
        lines = restore_others(sys.argv[1], slots_of(sys.argv[3]))
        print("\n".join(lines) if lines else "nothing to restore")
        return 0
    if len(sys.argv) in (6, 7) and sys.argv[3] == "--slot":
        path, name, slot_path, expect = sys.argv[1], sys.argv[2], sys.argv[4], sys.argv[5]
        known = sys.argv[6].split(",") if len(sys.argv) == 7 else ()
        with open(slot_path, "rb") as fh:
            print("patched" if patch_slot(path, name, fh.read(), expect, known) else "already patched")
        return 0
    if len(sys.argv) != 4:
        print(__doc__)
        return 2
    path, name, what = sys.argv[1:4]
    if what == "--restore":
        print("restored" if restore(path, name) else "nothing to restore")
    else:
        with open(what, "rb") as fh:
            print("patched" if patch(path, name, fh.read()) else "already patched")
    return 0


def run() -> int:
    """main(), with an error on one line (stderr) instead of a traceback:
    the launcher's log shows only the first line of what goes to stderr, so
    every failure read "Traceback (most recent call last):" (Nov 6, a player)."""
    try:
        return main()
    except Exception as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(run())
