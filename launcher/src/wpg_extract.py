# SPDX-License-Identifier: AGPL-3.0-only
"""How the game's archives (data\\*.wpg) are laid out, as far as this launcher needs it (wpg_patch.py).

"RPKG", a number (1), the archive's name (128 bytes), the number of entries; then for each entry its name (128 bytes), where
it lies, its size and its kind: 1 packed (its size, then zlib), 2 encrypted, 3 both. Encrypted entries are only moved and
compared here, never opened: the launcher brings its versions of them ready-made.
"""
import struct
import zlib

ENTRY_SIZE = 140
PACKED, ENCRYPTED = 1, 2


def entries(data: bytes):
    """(name, where, size, kind) of each entry."""
    if data[:4] != b"RPKG":
        raise ValueError("not an RPKG archive")
    for n in range(struct.unpack_from("<I", data, 136)[0]):
        name, where, size, kind = struct.unpack_from("<128sIII", data, ENTRY_SIZE * (n + 1))
        yield name.split(b"\0")[0].decode("latin-1"), where, size, kind


def unpack(raw: bytes, kind: int) -> bytes:
    """The content of an entry that isn't encrypted."""
    if kind & ENCRYPTED:
        raise ValueError("an encrypted entry isn't opened here")
    if not kind & PACKED:
        return raw
    content = zlib.decompress(raw[4:])
    if len(content) != struct.unpack_from("<I", raw)[0]:
        raise ValueError("a packed entry is of another size than it says")
    return content
