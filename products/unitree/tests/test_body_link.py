import json
import subprocess
import unittest
from unittest.mock import Mock, patch

import pc2


DOCK = "192.168.123.164"


def port(name, **changes):
    return {**dict(ifname=name, master="br0", link_type="ether", operstate="UP"), **changes}


class DockBodyLink(unittest.TestCase):
    def inspect(self, *extra, **kwargs):
        interfaces = [dict(ifname="br0", operstate="UP", addr_info=[dict(local=DOCK)]),
                      port("eth12"), *extra]
        with patch("pc2.run", return_value=json.dumps(interfaces)), \
                patch("pc2.radio_status", return_value={"bluetooth": "unavailable"}), \
                patch("pc2.state", return_value="new"), patch("platform.machine", return_value="aarch64"), \
                patch("pathlib.Path.read_text", return_value="NVIDIA Jetson Orin NX"), \
                patch("pc2.is_wifi", side_effect=lambda p: p.name.startswith("wl")), \
                patch("pathlib.Path.exists", autospec=True, side_effect=lambda p: p.parent.name != "veth0"):
            return pc2.inspect(DOCK, "a2w-dock", **kwargs)

    @patch("pc2.subprocess.run")
    def test_single_physical_link_is_inconclusive(self, ping):
        for extra in [port("eth11", operstate="DOWN"), port("eth10", master=None),
                      port("wlan0"), port("veth0"), port("eth12")]:
            with self.subTest(extra=extra):
                self.assertIn("one active Ethernet link", self.inspect(extra)["body_link"])
        ping.assert_not_called()

    @patch("pc2.subprocess.run", return_value=Mock(returncode=0))
    def test_ping_only_on_verified_wired_bridge(self, ping):
        status = self.inspect(port("eth11"))["body_link"]
        self.assertIn("answered a ping", status)
        self.assertIn("unverified", status)
        ping.assert_called_once_with(["ping", "-n", "-I", "br0", "-c", "1", "-W", "1", "192.168.123.162"],
                                     capture_output=True, timeout=2)

    @patch("pc2.subprocess.run")
    def test_no_probe_on_mixed_bridge_or_install_recheck(self, ping):
        self.assertIn("Skipped ping", self.inspect(port("eth11"), port("wlan0"))["body_link"])
        self.assertNotIn("body_link", self.inspect(port("eth11"), check_body=False))
        ping.assert_not_called()

    @patch("pc2.subprocess.run")
    def test_failure_never_blocks_dock(self, ping):
        ping.side_effect = [Mock(returncode=1), FileNotFoundError(), subprocess.TimeoutExpired("ping", 2)]
        for expected in ("No ping reply", "unavailable", "unavailable"):
            info = self.inspect(port("eth11"))
            self.assertEqual(info["state"], "new")
            self.assertIn(expected, info["body_link"])
