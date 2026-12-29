"""Companion tests never contact hardware or start an agent."""

from contextlib import ExitStack, redirect_stdout
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import companion as x2


class Companion(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.mock = stack.enter_context
        self.profile = x2.read_profile(x2.PROFILE)
        self.output = io.StringIO()
        self.mock(redirect_stdout(self.output))
        self.process = self.mock(patch("subprocess.run", side_effect=AssertionError("Unexpected subprocess")))
        self.download = self.mock(patch.object(x2, "get_agent", side_effect=AssertionError("Unexpected download")))
        self.tmp = Path(self.mock(tempfile.TemporaryDirectory()))
        for key in ("DEFAULTS", "CREDENTIALS", "OVERRIDE"):
            self.mock(patch.object(x2, key, self.tmp / key))

    def test_offline_export_is_private_and_exclusive(self):
        path = self.tmp / "settings.json"
        args = ["--write-defaults", str(path)]
        x2.main(args)
        net = json.loads(path.read_text())["network_configuration"]
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertTrue(net["disable_bt_provisioning"])
        self.assertFalse(net["disable_wifi_provisioning"])
        self.assertRegex(net["hotspot_ssid"], r"^X2-[0-9A-F]{6}$")
        self.assertNotIn(net["hotspot_password"], self.output.getvalue())
        with self.assertRaises(FileExistsError):
            x2.main(args)
        self.assertEqual(net, json.loads(path.read_text())["network_configuration"])
        with self.assertRaises(SystemExit):
            x2.main(["--write-defaults", "/etc/viam.json"])

    def test_app_needs_fragment_and_no_wifi_hotspot(self):
        with self.assertRaises(SystemExit):
            x2.settings(self.profile, "app", "")
        fragment = uuid.uuid4()
        net = x2.settings(self.profile, "app", fragment, "wlan0")["network_configuration"]
        self.assertEqual(net["fragment_id"], str(fragment))
        self.assertEqual(net["hotspot_interface"], "wlan0")
        self.assertNotIn("hotspot_password", net)
        self.assertTrue(net["disable_wifi_provisioning"])
        self.assertFalse(net["disable_bt_provisioning"])
        self.assertFalse(net["bluetooth_trust_all"])

    def test_host_guards(self):
        self.mock(patch("platform.system", return_value="Linux"))
        self.mock(patch("platform.node", return_value="lab"))
        cpu = self.mock(patch("platform.machine", return_value="aarch64"))
        self.mock(patch.object(Path, "is_file", return_value=False))
        self.mock(patch.object(Path, "read_text", autospec=True,
                        side_effect=lambda p: "ID=ubuntu" if p.name == "os-release" else "systemd"))
        marker = self.mock(patch("os.path.lexists", return_value=False))
        addresses = self.mock(patch.object(x2, "run", return_value="inet 10.0.1.50/24"))
        self.process.side_effect = None
        self.process.return_value = Mock(returncode=1, stdout="none\n")
        for arch in ("aarch64", "x86_64"):
            cpu.return_value = arch
            self.assertEqual(x2.check_host(), arch)
        self.assertIn("--container", self.process.call_args.args[0])
        for network in (1, 200):
            for node in (40, 41, 42):
                addresses.return_value = f"inet 10.0.{network}.{node}/24"
                with self.assertRaisesRegex(SystemExit, "Robot computer"):
                    x2.check_host()
        addresses.return_value = ""
        for path in ("/agibot", "/usr/bin/agirun"):
            marker.side_effect = lambda p: p == path
            with self.assertRaisesRegex(SystemExit, "Robot computer"):
                x2.check_host()
        marker.side_effect = None
        self.process.return_value = Mock(returncode=0, stdout="docker")
        with self.assertRaisesRegex(SystemExit, "container"):
            x2.check_host()
        cpu.return_value = "i386"
        with self.assertRaisesRegex(SystemExit, "ARM64"):
            x2.check_host()

    def test_radio_rejects_busy_missing_or_unmanaged_links(self):
        self.mock(patch("shutil.which", return_value="/bin/tool"))
        run = self.mock(patch.object(x2, "run"))
        for rows in ["", "wlan0:wifi:connected", "wlan0:wifi:unmanaged",
                     "wlan0:wifi:disconnected\neth0:ethernet:connected",
                     "wlan0:wifi:disconnected\nwlan1:wifi:disconnected"]:
            run.side_effect = ["1.36.6", rows]
            with self.assertRaises(SystemExit):
                x2.radio("portal")
        run.side_effect = ["1.36.6", "wlan0:wifi:disconnected\neth0:ethernet:unmanaged", "yes"]
        self.assertEqual(x2.radio("portal"), "wlan0")

    def test_app_needs_idle_advertising_adapter(self):
        self.mock(patch("shutil.which", return_value="/bin/tool"))
        self.mock(patch.object(Path, "exists", return_value=True))
        self.mock(patch.object(x2, "prop", return_value="active"))
        run = self.mock(patch.object(x2, "run"))
        for active, power in [("01", "yes"), ("00", "no"), ("00", "yes")]:
            run.side_effect = ["1.36.6", "wlan0:wifi:disconnected",
                               f"Powered: {power}\nSupportedInstances: 0x03\nActiveInstances: 0x{active}"]
            if active == "00" and power == "yes":
                self.assertEqual(x2.radio("app"), "wlan0")
            else:
                with self.assertRaisesRegex(SystemExit, "idle Bluetooth"):
                    x2.radio("app")

    def test_default_check_and_existing_install_are_read_only(self):
        self.mock(patch.object(x2, "check_host", return_value="aarch64"))
        self.mock(patch.object(x2, "state", return_value="existing"))
        self.mock(patch.object(x2, "radio", side_effect=SystemExit("no radio")))
        x2.main([])
        for mode in ("--stage", "--setup"):
            with self.assertRaisesRegex(SystemExit, "Nothing replaced"):
                x2.main([mode])
        self.download.assert_not_called()
        self.assertIn("no radio", self.output.getvalue())

    def test_stage_needs_confirmation_but_no_radio(self):
        self.mock(patch.object(x2, "check_host", return_value="aarch64"))
        self.mock(patch.object(x2, "state", return_value="new"))
        self.mock(patch("os.geteuid", return_value=0))
        stage = self.mock(patch.object(x2, "stage"))
        with patch("builtins.input", side_effect=["", "COMPANION"]):
            with self.assertRaises(SystemExit):
                x2.main(["--stage"])
            stage.assert_not_called()
            x2.main(["--stage"])
        stage.assert_called_once_with("aarch64")
        self.assertIn("ConditionFileNotEmpty=/etc/viam.json", x2.WAIT)
        self.assertNotIn("--enable-", x2.WAIT)
        self.assertNotIn("--enable-syscfg", x2.SETUP)

    def test_portal_requires_page_from_current_start(self):
        config = x2.settings(self.profile, "portal", "", "wlan0")
        self.mock(patch.object(x2, "prop", side_effect=["--enable-networking", "a" * 32, "active", "a" * 32]))
        self.mock(patch.object(x2, "run", return_value="Hotspot provisioning set up successfully"))
        self.process.side_effect = None
        self.process.return_value = Mock(returncode=0, stdout=b"<html>setup</html>")
        x2.start_setup(config)
        self.assertEqual(x2.OVERRIDE.read_text(), x2.SETUP)
        self.assertEqual(json.loads(x2.DEFAULTS.read_text()), config)
        self.assertIn(config["network_configuration"]["hotspot_ssid"], self.output.getvalue())

    def test_restarted_service_cannot_pass_using_stale_logs(self):
        config = x2.settings(self.profile, "portal", "", "wlan0")
        props = ["--enable-networking", "a" * 32, "active", "b" * 32]
        self.mock(patch.object(x2, "prop", side_effect=props))
        run = self.mock(patch.object(x2, "run", return_value="Hotspot provisioning set up successfully"))
        with self.assertRaisesRegex(SystemExit, "restarted"):
            x2.start_setup(config)
        run.assert_any_call("journalctl", "--no-pager", "-q", "_SYSTEMD_INVOCATION_ID=" + "a" * 32, "-o", "cat")
        run.assert_any_call("systemctl", "stop", "viam-agent")
        self.assertFalse(x2.DEFAULTS.exists())
        self.assertEqual(x2.OVERRIDE.read_text(), x2.WAIT)


if __name__ == "__main__":
    unittest.main()
