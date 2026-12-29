import argparse
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import shlex
import socket
import tempfile
import unittest
from unittest.mock import Mock, patch
import uuid

import install
import pc2


def options(**args):
    defaults = dict(check=False, stage=False, fragment=None, config=None,
                    mode=None, profile=install.load_profile(install.PROFILE))
    return argparse.Namespace(**{**defaults, **args})


class Installer(unittest.TestCase):
    def invoke(self, *args):
        with patch("sys.argv", ["install.py", *map(str, args)]), \
                patch("socket.getaddrinfo", side_effect=AssertionError("Unexpected discovery")), \
                patch("subprocess.run", side_effect=AssertionError("Unexpected subprocess")), \
                redirect_stdout(io.StringIO()):
            install.main()

    def test_local_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            first, second = Path(tmp) / "first", Path(tmp) / "second"
            for path in (first, second):
                self.invoke("--write-defaults", path)
            net, other = [json.loads(p.read_text())["network_configuration"] for p in (first, second)]
            self.assertEqual(first.stat().st_mode & 0o777, 0o600)
            self.assertEqual((net["manufacturer"], net["model"]), ("Unitree", "Unitree H2"))
            self.assertRegex(net["hotspot_ssid"], r"^H2-[A-F0-9]{6}$")
            self.assertNotEqual(net["hotspot_password"], other["hotspot_password"])
            self.assertTrue(net["disable_bt_provisioning"])
            self.assertFalse(net["disable_wifi_provisioning"])
            self.assertNotIn("fragment_id", net)
            self.assertNotIn("hotspot_interface", net)
            with self.assertRaises(SystemExit):
                self.invoke("--write-defaults", first)
            self.assertEqual(json.loads(first.read_text())["network_configuration"], net)

    def test_saved_fragment_and_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            profile = Path(tmp) / "profile.conf"
            saved, override = str(uuid.uuid4()), str(uuid.uuid4())
            profile.write_text(install.PROFILE.read_text().replace("FRAGMENT_ID=", "FRAGMENT_ID=" + saved))
            for name, args, fragment, phone in [
                    ("portal", [], saved, False),
                    ("phone", ["--mode", "app"], saved, True),
                    ("override", ["--fragment", override], override, True)]:
                path = Path(tmp) / name
                self.invoke("--profile", profile, "--write-defaults", path, *args)
                net = json.loads(path.read_text())["network_configuration"]
                self.assertEqual(net["fragment_id"], fragment)
                self.assertEqual(net["disable_wifi_provisioning"], phone)
                self.assertEqual(net["disable_bt_provisioning"], not phone)

    def test_dry_run_and_machine_file(self):
        with patch("install.connection") as connect, patch("install.setup") as setup:
            self.invoke("--host", "unitree@" + pc2.ADDRESSES[0], "--dry-run")
            connect.assert_called_once_with(pc2.ADDRESSES[0])
            self.assertTrue(setup.call_args.args[2].check)
            self.invoke("--host", pc2.ADDRESSES[0], "--config", "viam.json")
            self.assertEqual(setup.call_args.args[2].config, Path("viam.json"))

    def test_saved_fragment_sent_to_pc2_only_for_wireless_setup(self):
        with tempfile.TemporaryDirectory() as tmp, patch("install.connection") as connect:
            profile = Path(tmp) / "profile.conf"
            fragment = str(uuid.uuid4())
            profile.write_text(install.PROFILE.read_text().replace("FRAGMENT_ID=", "FRAGMENT_ID=" + fragment))
            info = dict(state="staged", service="inactive", wifi={}, bluetooth="present",
                        route=True, phone="wlan0", hotspot="wlan0")
            for mode, choice in [("phone", "1"), ("hotspot", "2")]:
                remote = Mock(side_effect=[json.dumps(info), b"/tmp/h2.1234567890", None, None])
                connect.return_value.__enter__.return_value = remote
                with patch("builtins.input", side_effect=[choice, "yes"]):
                    self.invoke("--profile", profile, "--host", pc2.ADDRESSES[0])
                command = shlex.split(remote.call_args_list[2].args[0])
                self.assertEqual(command[-6:], [mode, "/tmp/h2.1234567890", fragment,
                                                "Unitree", "Unitree H2", "H2"])

    def test_scoped_ethernet_discovery(self):
        answer = (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("fe80::1", 22, 0, 7))
        with patch("socket.getaddrinfo", return_value=[answer]), \
                patch("socket.getnameinfo", return_value=("fe80::1%en0", "22")):
            self.assertEqual(install.discover(), "fe80::1%en0")

    def test_pc2_only(self):
        host = "unitree-H2-pc2"
        dev = dict(link_type="ether", addr_info=[dict(local="fe80::1"), dict(local=pc2.ADDRESSES[0])])

        def verify(name=host, arch="x86_64", cpu="Intel Core i7-1355U", endpoint="fe80::1"):
            pc2.verify_pc2(name, arch, cpu, [dev], endpoint)

        verify()
        for kw in [dict(name="unitree-H2-pc1"), dict(arch="aarch64"), dict(cpu="Intel Core i5-1235U"),
                   dict(endpoint="fe80::2")]:
            with self.subTest(kw), self.assertRaises(SystemExit):
                verify(**kw)
        dev["wireless"] = True
        with self.assertRaises(SystemExit):
            verify()

    def test_untrusted_host(self):
        with self.assertRaises(SystemExit), install.connection("-oProxyCommand=bad"):
            self.fail("SSH should not start")

    def test_machine_file_forms(self):
        fields = dict(id="test", app_address="https://example.invalid")
        for credentials in [dict(secret="x"), dict(api_key=dict(id="id", key="x"))]:
            pc2.validate_config(json.dumps(dict(cloud={**fields, **credentials})))
        for bad in ["{}", "invalid", '{"cloud":{}}', json.dumps(dict(cloud=fields)),
                    json.dumps(dict(cloud={**fields, "secret": "x", "api_key": {}}))]:
            with self.assertRaises(SystemExit):
                pc2.validate_config(bad)

    def test_no_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "file"
            pc2.write(path, b"first")
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            with self.assertRaises(FileExistsError):
                pc2.write(path, b"second")
            self.assertEqual(path.read_bytes(), b"first")
            self.assertEqual(list(path.parent.iterdir()), [path])

    def test_protect_existing_config_and_check_only(self):
        for state, args in [("machine file present", options(stage=True)),
                            ("existing Viam setup", options(config=Path("absent"))),
                            ("new", options(check=True)), ("staged", options(stage=True))]:
            info = dict(state=state, service="inactive", wifi={}, bluetooth="not detected",
                        route=False, phone=None, hotspot=None)
            remote = Mock(return_value=json.dumps(info))
            with self.subTest(state), redirect_stdout(io.StringIO()), patch("install.agent") as fetch:
                if state in ("new", "staged"):
                    install.setup(remote, pc2.ADDRESSES[0], args)
                else:
                    with self.assertRaises(SystemExit):
                        install.setup(remote, pc2.ADDRESSES[0], args)
                self.assertEqual(remote.call_count, 1)
                fetch.assert_not_called()

    def test_no_radio_required_to_stage(self):
        info = dict(state="new", phone=None, hotspot=None)
        with patch("builtins.input", return_value="1"), redirect_stdout(io.StringIO()):
            self.assertEqual(install.choose(info, options()), "stage")
        with self.assertRaises(SystemExit):
            install.choose(info, options(fragment=uuid.uuid4()))

    def test_reject_bad_download_before_writes(self):
        with self.assertRaises(SystemExit):
            pc2.stage(b"corrupt")

    def test_waiting_service(self):
        self.assertIn("ConditionFileNotEmpty=/etc/viam.json", pc2.WAIT)
        self.assertNotIn("--enable-", pc2.WAIT)
        self.assertNotIn("--enable-syscfg", pc2.NETWORK)

    def test_separate_radio_modes(self):
        fragment = str(uuid.uuid4())
        phone = pc2.settings_for("wlan0", fragment, True)["network_configuration"]
        self.assertEqual(phone["fragment_id"], fragment)
        self.assertNotIn("hotspot_password", phone)
        self.assertTrue(phone["disable_wifi_provisioning"])
        self.assertFalse(phone["bluetooth_trust_all"])
        portal = pc2.settings_for("wlan0", "", False)["network_configuration"]
        self.assertTrue(portal["disable_bt_provisioning"])
        self.assertTrue(len(portal["hotspot_password"]) >= 12)
        self.assertNotEqual(portal["hotspot_ssid"], phone["hotspot_ssid"])

    def test_stale_alias_is_not_an_advertisement(self):
        with patch("pc2.run", return_value="Alias: H2-ABCDEF\nActiveInstances: 0x00 (0)"):
            self.assertIsNone(pc2.advertising_name())


if __name__ == "__main__":
    unittest.main()
