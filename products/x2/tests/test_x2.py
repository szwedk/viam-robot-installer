import argparse
from contextlib import redirect_stdout
import hashlib
import io
import ipaddress
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import ethernet
import install
import pc2
import profile_config


def args(**values):
    defaults = dict(check=False, stage=False, run=None)
    return argparse.Namespace(**{**defaults, **values})


def probe(**values):
    defaults = dict(target="aimdk-dev", firmware="1.2.0", existing=False, wifi=True, bluetooth=False)
    return {**defaults, **values}


class X2(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        for context in (redirect_stdout(io.StringIO()),
                        patch("subprocess.run", side_effect=AssertionError("unexpected process")),
                        patch("subprocess.check_output", side_effect=AssertionError("unexpected command"))):
            context.__enter__()
            self.addCleanup(context.__exit__, None, None, None)

    def test_profile_refuses_mixed_models_and_invalid_fragments(self):
        profile = self.work / "x2.conf"
        for edit in (("AgiBot X2", "Unitree H2"), ("10.0.1.41", "10.0.1.40"),
                     ("FRAGMENT_ID=", "FRAGMENT_ID=invalid"), ("MODE=portal", "MODE=app\nMODE=portal")):
            profile.write_text(profile_config.PROFILE.read_text().replace(*edit))
            with self.assertRaises(SystemExit):
                profile_config.read_profile(profile)

    def test_mac_ignores_wifi_and_routed_endpoints(self):
        ports = "Hardware Port: Ethernet\nDevice: en0\n\nHardware Port: Wi-Fi\nDevice: en1\n"
        info = "inet 10.0.200.161 netmask 0xffffff00\nstatus: active\n"
        with patch("ethernet.sys.platform", "darwin"), patch("ethernet.output") as out:
            out.side_effect = [ports, info, "interface: en0\nflags: <UP,HOST>"]
            self.assertEqual(ethernet.cable(), ("en0", "10.0.200.41"))
            for route in ("interface: en1", "interface: en0\nflags: <UP,GATEWAY>"):
                out.side_effect = [ports, info, route]
                with self.assertRaises(SystemExit):
                    ethernet.cable()

    def test_two_cables_must_be_disambiguated(self):
        links = [("eth0", ipaddress.ip_interface("10.0.1.2/24")),
                 ("eth1", ipaddress.ip_interface("10.0.200.123/24"))]
        with patch("ethernet.sys.platform", "linux"), patch("ethernet.linux_links", return_value=links), \
                patch("ethernet.direct", return_value=True):
            with self.assertRaisesRegex(SystemExit, "Several"):
                ethernet.cable()
            self.assertEqual(ethernet.cable("agi@10.0.1.41"), ("eth0", "10.0.1.41"))
        for host in ("10.0.1.40", "10.0.1.42", "192.168.88.88", "-oProxyCommand=bad"):
            with self.assertRaises(SystemExit):
                ethernet.cable(host)

    def test_requires_pc2_interface_and_x2_marker(self):
        ip = "10.0.200.41"
        dev = dict(ifname="ssh0", addr_info=[{"local": ip}])
        files = {"/etc/agibot/sn": "X2TEST", "/etc/os-release": "soc1-v1.0.0"}
        with patch.dict("os.environ", SSH_CONNECTION=f"10.0.200.2 55555 {ip} 22"), \
                patch("platform.machine", return_value="aarch64"), patch("os.geteuid", return_value=1000), \
                patch("subprocess.check_output", side_effect=lambda *a, **k: json.dumps([dev])), \
                patch("pc2.text", side_effect=lambda name: files.get(name, "")):
            self.assertEqual(pc2.check_board(ip), "1.0.0")
            for bad in ("soc0-v1.0.0", "soc2-v1.0.0"):
                files["/etc/os-release"] = bad
                with self.assertRaises(SystemExit):
                    pc2.check_board(ip)
            files.clear()
            with self.assertRaises(SystemExit):
                pc2.check_board(ip)
            dev["ifname"] = "wifi0"
            files["/etc/agibot/sn"] = "X2TEST"
            with self.assertRaises(SystemExit):
                pc2.check_board(ip)

    def test_no_bare_host_fallback_on_new_or_unknown_firmware(self):
        with patch("shutil.which", return_value=None), patch.object(Path, "is_file", return_value=True):
            for version in ("1.2.0", "1.3.0", "2.0.0", None):
                self.assertIsNone(pc2.environment(version))
            self.assertEqual(pc2.environment("1.0.0"), "sandbox")

    def test_probe_and_repeat_stage_do_not_upload(self):
        for options, state in ((args(check=True), "new"), (args(stage=True), "staged")):
            remote = Mock(side_effect=[probe(), {"state": state}])
            install.setup(remote, options)
            self.assertEqual(remote.call_count, 2)

    def test_refuses_unknown_or_occupied_target(self):
        for info in (probe(existing=True), probe(target=None)):
            remote = Mock(return_value=info)
            with self.assertRaises(SystemExit):
                install.setup(remote, args(stage=True))
            remote.assert_called_once_with("probe")
        remote = Mock(side_effect=[probe(), {"state": "existing"}])
        with self.assertRaises(SystemExit):
            install.setup(remote, args(stage=True))

    def test_lost_environment_aborts_before_exec(self):
        with patch("pc2.check_board", return_value="1.2.0"), patch("pc2.environment", return_value=None), \
                patch("os.execvp") as execvp, self.assertRaises(SystemExit):
            pc2.host("10.0.1.41", "stage", "checksum", "aimdk-dev", "")
        execvp.assert_not_called()

    def test_confirm_once_and_verify_after_transfer(self):
        remote = Mock(side_effect=[probe(), {"state": "new"}, {"version": "1.3.1"}, {"state": "staged"}])
        with patch("builtins.input", return_value="y") as prompt, patch("install.get_agent", return_value=b"test"):
            install.setup(remote, args())
            prompt.assert_called_once()
            self.assertEqual(remote.call_args_list[2].args, ("stage", "aimdk-dev", b"test"))
            self.assertEqual(remote.call_args_list[3].args, ("check", "aimdk-dev"))

    def test_failed_hash_and_existing_paths_preserved(self):
        folder = self.work / ".viam-x2"
        checksum = hashlib.sha256(b"sample").hexdigest()
        with patch("pc2.existing_system", return_value=False):
            with self.assertRaisesRegex(SystemExit, "checksum"):
                pc2.stage(folder, b"broken", checksum)
            self.assertFalse(folder.exists())
            folder.symlink_to(self.work)
            with self.assertRaisesRegex(SystemExit, "existing"):
                pc2.stage(folder, b"sample", checksum)
            self.assertTrue(folder.is_symlink())

    def test_machine_validation_rejects_malformed_files_before_transfer(self):
        fields = {"id": "test", "app_address": "https://example.invalid"}
        for bad in (None, [], {}, {"secret": 1}, {"secret": "x", "api_key": {}}, {"secret": "   "}):
            file = self.work / "viam.json"
            file.write_text(json.dumps({"cloud": {**fields, **bad} if isinstance(bad, dict) else bad}))
            remote = Mock(side_effect=[probe(), {"state": "staged"}])
            with self.assertRaises(SystemExit):
                install.setup(remote, args(run=file))
            self.assertEqual(remote.call_count, 2)

    def test_linux_rejects_privileged_host(self):
        with patch("os.geteuid", return_value=0), patch("pc2.text", return_value="0 0 4294967295"), \
                self.assertRaisesRegex(SystemExit, "unprivileged"):
            pc2.inside("check", "digest", "1000")
