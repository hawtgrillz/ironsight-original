# SPDX-License-Identifier: AGPL-3.0-only
"""The port check of Play alone and Host a server (launcher/src/ironsight_host.py). Play alone must not open a port on
0.0.0.0: Windows' firewall then asks to let others in, for a server that is for this PC only."""

import importlib.util
import os
import socket
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
HOST = Path(os.environ.get("IRONSIGHT_HOST_SCRIPT") or ROOT / "launcher" / "src" / "ironsight_host.py")


@unittest.skipUnless(HOST.is_file(), "the launcher's part isn't here")
class HostPorts(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location("ironsight_host_under_test", HOST)
        self.host = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.host)

    def opened_by(self, address):
        """The addresses check_ports opens. Nothing is really opened: this test must not make the firewall ask either."""
        fake = mock.MagicMock()
        with mock.patch.object(self.host.socket, "socket", return_value=fake), \
                mock.patch.object(self.host, "tcp_open", return_value=False), \
                mock.patch.object(self.host, "quiet_output", return_value=""):
            self.host.check_ports(address)
        return [call.args[0] for call in fake.bind.call_args_list]

    def test_play_alone_opens_this_pc_only(self):
        opened = self.opened_by("127.0.0.1")
        self.assertEqual({where for where, _ in opened}, {"127.0.0.1"})
        self.assertLessEqual(set(self.host.PORTS.values()), {port for _, port in opened})

    def test_host_a_server_tries_both(self):
        opened = self.opened_by("0.0.0.0")
        for port in self.host.PORTS.values():
            self.assertIn(("0.0.0.0", port), opened)
            self.assertIn(("127.0.0.1", port), opened)

    def test_a_port_in_use_on_this_pc_is_found(self):
        for udp, kind in ((False, socket.SOCK_STREAM), (True, socket.SOCK_DGRAM)):
            with self.subTest(udp=udp), socket.socket(socket.AF_INET, kind) as other:
                other.bind(("127.0.0.1", 0))
                if not udp:
                    other.listen(1)
                self.assertEqual(self.host.port_problem(other.getsockname()[1], udp, "127.0.0.1"), "used")

    def test_udp_on_all_addresses_is_found_without_opening_it(self):
        said = ("\r\nActive Connections\r\n\r\n  Proto  Local Address          Foreign Address        State           PID\r\n"
                "  UDP    0.0.0.0:31445          *:*                                    4321\r\n"
                "  UDP    0.0.0.0:131            *:*                                    4\r\n"
                "  UDP    192.168.1.50:31446     *:*                                    4\r\n")
        with mock.patch.object(self.host, "WINDOWS", True), mock.patch.object(self.host, "quiet_output", return_value=said), \
                mock.patch.object(self.host.socket, "socket") as opened:
            self.assertEqual(self.host.port_problem(31445, True, "127.0.0.1"), "used")
            opened.assert_not_called()
            for port in (3144, 1445, 1314, 31446):          # part of another number, or on another address only
                self.assertFalse(self.host.udp_on_all_addresses(port), port)


if __name__ == "__main__":
    unittest.main()
