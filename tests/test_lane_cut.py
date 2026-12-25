# SPDX-License-Identifier: AGPL-3.0-only
"""lanes.cut ends a lane connection without dropping its TLS layer. Python's
SSLSocket.shutdown does drop it, and the connection's reader then took the
ciphertext still in the socket for game frames: tcp_bad_frame "declared
payload exceeds limit" (bytes 17 03 03 ..., a TLS record header) for every
player cut by a send error, a full backlog or a ban (Oct 30)."""

from __future__ import annotations

from pathlib import Path
import socket
import ssl
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sightline_dev import lanes  # noqa: E402
from sightline_dev.certs import ensure_certificate  # noqa: E402


def tls_pair(root: Path):
    cert, key, _ = ensure_certificate(root, "cut", ("127.0.0.1",))
    sctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    sctx.load_cert_chain(str(cert), str(key))
    cctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    cctx.check_hostname = False
    cctx.verify_mode = ssl.CERT_NONE
    lst = socket.create_server(("127.0.0.1", 0))
    got = {}

    def accept():
        conn, _ = lst.accept()
        got["s"] = sctx.wrap_socket(conn, server_side=True)

    t = threading.Thread(target=accept)
    t.start()
    c = cctx.wrap_socket(socket.create_connection(lst.getsockname(), timeout=5), server_hostname="x")
    t.join(5)
    lst.close()
    return got["s"], c


class LaneCut(unittest.TestCase):
    def test_reader_never_sees_ciphertext_after_cut(self):
        with tempfile.TemporaryDirectory() as tmp:
            srv, cli = tls_pair(Path(tmp))
            try:
                cli.sendall(b"\x00\x05\x00\x10hello" * 50)
                time.sleep(0.2)                   # in the server's socket, not yet read
                lanes.cut(srv)
                srv.settimeout(2)
                data = b""
                try:
                    while True:
                        chunk = srv.recv(65536)
                        if not chunk:
                            break
                        data += chunk
                except (ssl.SSLError, OSError):
                    pass
                self.assertFalse(data.startswith(b"\x17\x03\x03"), data[:8].hex())
                self.assertTrue(set(data[i:i + 9] for i in range(0, len(data) - 8, 9)) <= {b"\x00\x05\x00\x10hello"})
            finally:
                cli.close()
                srv.close()

    def test_fake_socket_still_cut(self):
        hit = []

        class Fake:
            def shutdown(self, how):
                hit.append(how)

        lanes.cut(Fake())
        self.assertEqual(hit, [socket.SHUT_RDWR])


if __name__ == "__main__":
    unittest.main()
