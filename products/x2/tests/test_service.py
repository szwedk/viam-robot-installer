import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import pc2


class ServiceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.addCleanup(os.umask, os.umask(0o022))
        self.home = Path(temp.name).resolve()
        self.folder = self.home / ".viam-x2"
        self.folder.mkdir(mode=0o700)
        self.binary = self.folder / "viam-agent"
        self.binary.write_bytes(b"offline fixture")
        self.binary.chmod(0o700)
        self.checksum = hashlib.sha256(self.binary.read_bytes()).hexdigest()
        self.config = self.folder / "viam.json"
        self.unit = self.home / ".config/systemd/user" / pc2.UNIT
        self.data = json.dumps({"cloud": {
            "id": "00000000-0000-4000-8000-000000000001",
            "app_address": "https://app.viam.com:443",
            "secret": "offline-test-value",
        }}).encode()
        self.linger = "yes"
        self.states = dict(LoadState="not-found", ActiveState="active", UnitFileState="enabled")
        self.commands = []
        self.fail_enable = False
        for mock in (patch("pc2.existing_system", return_value=False),
                     patch("subprocess.check_output", side_effect=self.command),
                     patch("subprocess.run", side_effect=AssertionError("unexpected process"))):
            mock.start()
            self.addCleanup(mock.stop)

    def command(self, argv, **kwargs):
        if argv == ["loginctl", "show-user", str(os.geteuid()), "-p", "Linger", "--value"]:
            return self.linger
        self.assertEqual(argv[:2], ["systemctl", "--user"])
        args = argv[2:]
        if args[0] == "show":
            self.assertEqual(args, ["show", pc2.UNIT, "-p", args[3], "--value"])
            return self.states[args[3]]
        self.commands.append(args)
        if self.fail_enable and args[0] == "enable":
            raise subprocess.CalledProcessError(1, argv)
        return ""

    def link(self):
        return pc2.link(self.folder, self.data, self.checksum)

    def assert_staged(self):
        self.assertFalse(self.config.exists())
        self.assertFalse(self.unit.exists())
        self.assertEqual(pc2.installed(self.folder, self.checksum), "staged")

    def test_link_installs_private_config_and_exact_service_once(self):
        self.assert_staged()
        self.assertTrue(self.link()["active"])
        self.assertEqual(self.commands, [["daemon-reload"], ["enable", "--now", pc2.UNIT]])
        self.assertEqual(self.unit.read_text(), pc2.SERVICE)
        self.assertEqual(self.config.read_bytes(), self.data)
        for file in (self.config, self.unit):
            self.assertEqual(stat.S_IMODE(file.stat().st_mode), 0o600)
        self.assertEqual(pc2.installed(self.folder, self.checksum), "linked")
        self.commands.clear()
        self.data = self.data.replace(b"offline-test-value", b"replacement")
        with self.assertRaises(SystemExit):
            self.link()
        self.assertFalse(self.commands)
        self.assertIn(b"offline-test-value", self.config.read_bytes())

    def test_modified_unit_or_exposed_credentials_are_not_managed(self):
        self.link()
        self.unit.write_text(pc2.SERVICE.replace("Restart=always", "Restart=no"))
        self.assertEqual(pc2.installed(self.folder, self.checksum), "existing")
        self.unit.write_text(pc2.SERVICE)
        self.config.chmod(0o644)
        self.assertEqual(pc2.installed(self.folder, self.checksum), "existing")

    def test_preserves_existing_files_and_loaded_service(self):
        self.unit.parent.mkdir(parents=True)
        for path in (self.unit, self.config):
            with self.subTest(path=path.name):
                path.write_bytes(b"preexisting")
                with self.assertRaises(SystemExit):
                    self.link()
                self.assertEqual(path.read_bytes(), b"preexisting")
                path.unlink()
                self.assert_staged()
        self.states["LoadState"] = "loaded"
        with self.assertRaises(SystemExit):
            self.link()
        self.assert_staged()
        self.assertFalse(self.commands)

    def test_no_linger_or_wrong_binary_prevents_link(self):
        self.linger = "no"
        with self.assertRaises(SystemExit):
            self.link()
        self.assert_staged()
        self.linger = "yes"
        self.binary.write_bytes(b"changed")
        with self.assertRaises(SystemExit):
            self.link()
        self.assertEqual(pc2.installed(self.folder, self.checksum), "existing")
        self.assertFalse(self.config.exists())
        self.assertFalse(self.unit.exists())
        self.assertFalse(self.commands)

    def test_rejects_symlinked_user_service_directory(self):
        other = self.home / "elsewhere"
        other.mkdir()
        self.unit.parent.parent.mkdir(parents=True)
        self.unit.parent.symlink_to(other, target_is_directory=True)
        with self.assertRaises(SystemExit):
            self.link()
        self.assertFalse(list(other.iterdir()))
        self.assert_staged()
        self.assertFalse(self.commands)

    def test_rolls_back_failed_or_inactive_service(self):
        for fail_enable, state in ((True, "active"), (False, "inactive")):
            with self.subTest(fail_enable=fail_enable):
                self.commands.clear()
                self.fail_enable = fail_enable
                self.states["ActiveState"] = state
                with self.assertRaises((SystemExit, subprocess.CalledProcessError)):
                    self.link()
                self.assertIn(["disable", "--now", pc2.UNIT], self.commands)
                self.assert_staged()
