from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import pc2


class X2Identity(unittest.TestCase):
    ip = "10.0.200.41"
    info = "/agibot/data/info/"
    firmware = "/agibot/software/firmware_version"

    def setUp(self):
        self.files = {
            self.info + "series": "x2",
            self.info + "sku": "X2 Ultra",
            self.info + "soc_index": "1",
            self.firmware: "release-lx2501_3_t3d5-soc1-v1.1.5",
            "/etc/agibot/version": "soc1-v0.6.10-hotfix_v9",
        }
        self.interface = dict(ifname="ssh0@develop0", addr_info=[{"local": self.ip}])
        for context in (
            patch.dict("os.environ", SSH_CONNECTION=f"10.0.200.2 55555 {self.ip} 22"),
            patch("platform.machine", return_value="aarch64"),
            patch("os.geteuid", return_value=1001),
            patch("subprocess.check_output", side_effect=lambda *a, **k: json.dumps([self.interface])),
            patch("pc2.text", side_effect=lambda name: self.files.get(name, "")),
        ):
            context.start()
            self.addCleanup(context.stop)

    def test_uses_active_firmware_without_serial(self):
        self.assertEqual(pc2.check_board(self.ip), "1.1.5")
        self.files[self.firmware] = "unrecognized"
        self.assertIsNone(pc2.check_board(self.ip))

    def test_rejects_partial_or_conflicting_markers_even_with_legacy_serial(self):
        self.files["/etc/agibot/sn"] = "X2TEST"
        for key, value in ((self.info + "series", "g2"), (self.info + "sku", "X2 EDU"),
                           (self.info + "soc_index", "0"), (self.info + "soc_index", ""),
                           (self.firmware, "release-soc2-v1.1.5"), ("/etc/agibot/version", "soc0-v1.1.5")):
            with self.subTest(key=key, value=value), patch.dict(self.files, {key: value}), \
                    self.assertRaises(SystemExit):
                pc2.check_board(self.ip)

    def test_rejects_other_interfaces(self):
        for name in ("wifi0@ssh0", "ssh01@develop0", "develop0"):
            self.interface["ifname"] = name
            with self.subTest(name=name), self.assertRaises(SystemExit):
                pc2.check_board(self.ip)

    def test_radio_detection(self):
        for marker in ("wifi0", "wlan0/phy80211", "wlan0/wireless", "eth0"):
            with self.subTest(marker=marker), tempfile.TemporaryDirectory() as tmp:
                (Path(tmp) / "net" / marker).mkdir(parents=True)
                (Path(tmp) / "bluetooth" / "hci0").mkdir(parents=True)
                with patch("pc2.Path", side_effect=lambda path: Path(tmp) / Path(path).name), \
                        patch("pc2.existing_system", return_value=False), \
                        patch("pc2.environment", return_value="sandbox"), redirect_stdout(io.StringIO()) as out:
                    pc2.host(self.ip, "probe", "", "", "")
                result = json.loads(out.getvalue())
                self.assertEqual(result["wifi"], marker != "eth0")
                self.assertTrue(result["bluetooth"])
