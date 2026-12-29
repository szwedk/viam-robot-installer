import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import install


ROOT = Path(__file__).resolve().parents[1]
CABLE = "./install-over-cable.sh"


class Launcher(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        # Allow only the launchers' local dependencies, excluding SSH, ping and curl.
        (self.work / "python3").symlink_to(sys.executable)
        (self.work / "dirname").symlink_to(shutil.which("dirname"))

    def cli(self, *args, success=True):
        result = subprocess.run(args, cwd=ROOT, capture_output=True, text=True, timeout=10,
                                stdin=subprocess.DEVNULL, env={**os.environ, "PATH": str(self.work),
                                                               "PYTHONDONTWRITEBYTECODE": "1"})
        self.assertEqual(result.returncode == 0, success, result.stderr)
        return result.stdout if success else result.stderr

    def test_help(self):
        self.assertTrue(self.cli("./install.py", "--help"))
        self.assertIn("--config", self.cli("./install.py", "h2", "--help"))
        self.assertIn("--run", self.cli(CABLE, "--config", "products/x2.conf", "--help"))
        self.assertIn("--write-defaults", self.cli("./install.py", "x2", "--companion", "--help"))

    @patch("sys.stdin.isatty", return_value=False)
    def test_automatic_mode_selects_one_direct_cable(self, _):
        for model, ip in (("x2", "10.0.200.41"), ("x2", "10.0.1.41"), ("unitree", "192.168.124.162"),
                          ("unitree", "192.168.123.162")):
            with self.subTest(model=model, ip=ip), patch("install.matching_links", return_value={("en0", ip)}):
                for action in ("stage", "check"):
                    cmd = install.command(["--auto-" + action])
                    self.assertEqual(Path(cmd[1]).parent.name, model)
                    self.assertEqual(cmd[-3:], ["--host", ip, "--" + action])
        with patch("install.matching_links", return_value={("en0", "10.0.1.41"), ("en1", "192.168.124.162")}), \
                self.assertRaises(SystemExit):
            install.command(["--auto-stage"])

    def test_dock_requires_explicit_selection(self):
        with patch("sys.stdin.isatty", return_value=True), \
                patch("install.matching_links", return_value={("en0", "192.168.123.162")}), \
                patch("builtins.input", side_effect=["1", "2", "3", "2", ""]):
            self.assertEqual(install.command(["--auto-stage"])[-3:], ["--host", "192.168.123.162", "--stage"])
            self.assertEqual(install.command(["--auto-check"])[-2:], ["--dock", "--check"])
            self.assertEqual(install.command([])[-1], "--dock")
            with self.assertRaises(SystemExit):
                install.command(["--auto-stage"])

    def test_no_guess_when_link_is_unknown(self):
        with patch("install.matching_links", return_value=set()), patch("builtins.input", return_value=""), \
                self.assertRaises(SystemExit) as exit:
            install.command(["--auto-stage"])
        self.assertEqual(exit.exception.code, 0)

    def test_offline_defaults(self):
        for model, name, flags in [("h2", "Unitree H2", []), ("a2w", "Unitree A2-W", []), ("x2", "AgiBot X2", ["--companion"])]:
            for command in [("./install.py", model), (CABLE, "--config", f"products/{model}.conf")]:
                with self.subTest(command=command):
                    output = self.work / f"{model} settings.json"
                    self.cli(*command, *flags, "--write-defaults", output)
                    net = json.loads(output.read_text())["network_configuration"]
                    self.assertEqual(net["model"], name)
                    self.assertTrue(net["hotspot_ssid"].startswith(model.upper() + "-"))
                    self.assertEqual(output.stat().st_mode & 0o777, 0o600)
                    output.unlink()

    def test_unknown_profile(self):
        profile = self.work / "unknown.conf"
        profile.write_text("INSTALLER=other\n")
        error = self.cli(CABLE, "--config", profile, "--help", success=False)
        self.assertIn("profile", error.lower())

    def test_x2_refuses_pc1(self):
        error = self.cli("./install.py", "x2", "--check", "--host", "agi@10.0.1.40", success=False)
        self.assertIn("PC2", error)
