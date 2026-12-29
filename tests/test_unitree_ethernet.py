import builtins
import ipaddress
import subprocess
import unittest
from unittest.mock import patch

from products.unitree import ethernet


class UnitreeCable(unittest.TestCase):
    def setUp(self):
        def fake(obj, attr, **kwargs):
            mock = patch.object(obj, attr, **kwargs)
            self.addCleanup(mock.stop)
            return mock.start()

        self.host, self.alt = ethernet.PC2
        self.dev, self.name = "en7", "USB Ethernet"
        self.dhcp = ("DHCP Configuration\nIP address: 169.254.12.34\n"
                     "Subnet mask: 255.255.0.0\nRouter: (null)\nClient ID: \n")
        self.info = self.dhcp
        self.changes = []
        self.link = (self.dev, ipaddress.IPv4Interface("169.254.12.34/16"))
        fake(ethernet.sys, "platform", new="darwin")
        self.terminal = fake(ethernet.sys, "stdin")
        self.terminal.isatty.return_value = True
        self.routes = fake(ethernet, "matching_links", return_value=set())
        self.links = fake(ethernet, "mac_links", return_value=[self.link])
        self.direct = fake(ethernet, "direct", return_value=True)
        fake(ethernet, "output", side_effect=self.settings)
        fake(ethernet.time, "sleep")
        self.prompt = fake(builtins, "input", return_value="y")
        self.commands = fake(ethernet.subprocess, "run", side_effect=self.execute)
        self.online = self.host

    def settings(self, *command):
        if command == ("networksetup", "-listnetworkserviceorder"):
            return ("(1) Wi-Fi\n(Hardware Port: Wi-Fi, Device: en0)\n"
                    "(2) USB Ethernet\n(Hardware Port: USB LAN, Device: en7)\n")
        self.assertEqual(command, ("networksetup", "-getinfo", self.name))
        return self.info

    def execute(self, command, **kwargs):
        if command[0] == "ping":
            self.assertEqual(command[:3], ["ping", "-b", self.dev])
            self.assertIn(command[-1], (*ethernet.PC2, ethernet.DOCK))
            return subprocess.CompletedProcess(command, int(command[-1] != self.online))
        self.assertEqual(command[0], "networksetup")
        self.assertEqual(command[2], self.name)
        if command[1] == "-setmanual":
            self.assertEqual(command[4:], ["255.255.255.0", ""])
            self.changes.append(command[3])
            self.info = (f"Manual Configuration\nIP address: {command[3]}\n"
                         "Subnet mask: 255.255.255.0\nRouter: (null)\n")
        else:
            self.assertEqual(command[1], "-setdhcp")
            self.info = self.dhcp
            self.changes.append("dhcp")

    def test_dock_uses_only_control_network_then_restores(self):
        self.online = ethernet.DOCK
        with ethernet.wired_dock() as ip:
            self.assertEqual(ip, "192.168.123.164")
            self.assertEqual(self.changes, ["192.168.123.99"])
        self.assertEqual(self.changes[-1], "dhcp")

    def test_direct_needs_no_network_changes(self):
        self.routes.return_value = {(self.dev, self.alt)}
        with ethernet.wired_pc2("unitree@" + self.alt) as ip:
            self.assertEqual(ip, self.alt)
        self.routes.assert_called_once_with((self.alt,))
        self.commands.assert_not_called()
        self.prompt.assert_not_called()

    def test_refuse_invalid_or_ambiguous(self):
        for target in ("192.168.123.161", "192.168.123.164", "other@" + self.host, ""):
            with self.assertRaises(SystemExit), ethernet.wired_pc2(target):
                self.fail()
        self.routes.assert_not_called()
        self.routes.return_value = {(self.dev, self.host), ("en8", self.alt)}
        with self.assertRaises(SystemExit), ethernet.wired_pc2():
            self.fail()
        self.commands.assert_not_called()

    def test_only_one_self_assigned_dhcp_link(self):
        for info in ("", self.dhcp.replace("DHCP", "Manual"), self.dhcp.replace("ID: ", "ID: app")):
            self.info = info
            with self.assertRaises(SystemExit), ethernet.wired_pc2():
                self.fail()
        self.info = self.dhcp
        for links in ([], [self.link, self.link], [(self.dev, ipaddress.IPv4Interface("10.0.0.2/24"))]):
            self.links.return_value = links
            with self.assertRaises(SystemExit), ethernet.wired_pc2():
                self.fail()
        self.prompt.assert_not_called()
        self.commands.assert_not_called()

    def test_no_consent_or_no_terminal(self):
        self.prompt.return_value = ""
        with self.assertRaises(SystemExit), ethernet.wired_pc2():
            self.fail()
        self.terminal.isatty.return_value = False
        with self.assertRaises(SystemExit), ethernet.wired_pc2():
            self.fail()
        self.prompt.assert_called_once()
        self.commands.assert_not_called()

    def test_second_network_responds_then_restore(self):
        self.online = self.alt
        with ethernet.wired_pc2() as ip:
            self.assertEqual(ip, self.alt)
            self.assertEqual(self.changes, ["192.168.123.99", "192.168.124.99"])
        self.assertEqual(self.changes[-1], "dhcp")

    def test_restore_after_cancel_or_failed_route(self):
        with self.assertRaises(KeyboardInterrupt), ethernet.wired_pc2(self.host):
            raise KeyboardInterrupt
        self.assertEqual(self.changes, ["192.168.123.99", "dhcp"])
        self.commands.reset_mock()
        self.direct.return_value = False
        with self.assertRaises(SystemExit), ethernet.wired_pc2(self.alt):
            self.fail()
        self.assertEqual(self.changes[-2:], ["192.168.124.99", "dhcp"])
        self.assertFalse(any(c.args[0][0] == "ping" for c in self.commands.call_args_list))

    def test_failed_second_switch_restores_first_address(self):
        def fail_second(command, **kwargs):
            if "192.168.124.99" in command:
                raise subprocess.CalledProcessError(1, command)
            return self.execute(command, **kwargs)
        self.commands.side_effect = fail_second
        self.online = None
        with self.assertRaises(subprocess.CalledProcessError), ethernet.wired_pc2():
            self.fail()
        self.assertEqual(self.changes, ["192.168.123.99", "dhcp"])

    def test_leave_unexpected_settings_alone(self):
        with ethernet.wired_pc2():
            self.info = self.info.replace("192.168.123.99", "192.168.123.80")
        self.assertEqual(self.changes, ["192.168.123.99"])
