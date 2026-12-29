import argparse
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, call, patch

import install


class LinkTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.file = Path(temp.name) / "viam.json"
        self.data = json.dumps({"cloud": {
            "id": "00000000-0000-4000-8000-000000000001",
            "app_address": "https://app.viam.com:443",
            "secret": "offline-test-value",
        }}).encode()
        self.file.write_bytes(self.data)
        self.file.chmod(0o600)
        self.options = argparse.Namespace(check=False, run=None, stage=False, link=self.file)
        self.output = io.StringIO()
        for ctx in (redirect_stdout(self.output),
                    patch("subprocess.run", side_effect=AssertionError("unexpected process")),
                    patch("subprocess.check_output", side_effect=AssertionError("unexpected command"))):
            ctx.__enter__()
            self.addCleanup(ctx.__exit__, None, None, None)

    def remote(self, state="staged", target="sandbox", active=True):
        info = dict(target=target, firmware="1.1.5", existing=False, wifi=True, bluetooth=True)
        return Mock(side_effect=[info, {"state": state, "active": state == "linked"},
                                 {"active": active}])

    def test_link_confirms_once_and_sends_machine_file_only_to_sandbox(self):
        remote = self.remote()
        with patch("builtins.input", return_value="y") as prompt:
            install.setup(remote, self.options)
        prompt.assert_called_once()
        self.assertEqual(remote.call_args_list, [
            call("probe"), call("check", "sandbox"), call("link", "sandbox", self.data)])
        self.assertNotIn("offline-test-value", self.output.getvalue())

    def test_link_refuses_unstaged_occupied_or_container_target(self):
        for state, target in (("new", "sandbox"), ("existing", "sandbox"),
                              ("linked", "sandbox"), ("staged", "aimdk-dev")):
            with self.subTest(state=state, target=target):
                remote = self.remote(state, target)
                with patch("builtins.input", return_value="y"), self.assertRaises(SystemExit):
                    install.setup(remote, self.options)
                self.assertTrue(all(c.args[0] in ("probe", "check") for c in remote.call_args_list))

    def test_cancel_or_invalid_credentials_prevent_upload(self):
        for data, answer in ((self.data, ""), (self.data, "n"), (b"{", "y"), (b'{"cloud": {}}', "y")):
            with self.subTest(answer=answer, size=len(data)):
                self.file.write_bytes(data)
                remote = self.remote()
                with patch("builtins.input", return_value=answer), self.assertRaises(SystemExit):
                    install.setup(remote, self.options)
                self.assertEqual(remote.call_args_list, [call("probe"), call("check", "sandbox")])

    def test_link_fails_when_service_is_inactive(self):
        remote = self.remote(active=False)
        with patch("builtins.input", return_value="yes"), self.assertRaises(SystemExit):
            install.setup(remote, self.options)
        self.assertEqual(remote.call_args_list[-1], call("link", "sandbox", self.data))

    def test_check_and_repeat_stage_preserve_linked_machine(self):
        for action in ("check", "stage"):
            with self.subTest(action=action):
                remote = self.remote("linked")
                options = argparse.Namespace(check=action == "check", stage=action == "stage",
                                             run=None, link=None)
                with patch("builtins.input", side_effect=AssertionError("unexpected prompt")):
                    install.setup(remote, options)
                self.assertEqual(remote.call_args_list, [call("probe"), call("check", "sandbox")])

    def test_wrong_robot_or_secondary_part_rejected(self):
        machine = argparse.Namespace(name="x2-demo-02")
        for unit, main in (("x2-demo-01", True), ("x2-demo-02", False), (None, False)):
            with self.assertRaises(SystemExit):
                install.check_main(unit, machine, argparse.Namespace(main_part=main))
        install.check_main("x2-demo-02", machine, argparse.Namespace(main_part=True))

    def test_named_link_checks_cloud_before_copy(self):
        remote = self.remote()
        self.options.unit = "x2-demo-01"
        with patch("install.confirm_in_viam", new_callable=AsyncMock) as check:
            check.side_effect = SystemExit("wrong part")
            with self.assertRaisesRegex(SystemExit, "wrong part"):
                install.setup(remote, self.options)
            check.assert_awaited_once_with(self.data, self.options.unit, False)
        self.assertEqual(remote.call_count, 2)

    def test_verify_requires_local_part_match_and_active_service(self):
        self.options.link = None
        self.options.verify = self.file
        expected = json.loads(self.data)["cloud"]["id"]
        info = dict(target="sandbox", firmware="1.1.5", existing=False, wifi=True, bluetooth=True)
        for part, active in ((expected, False), ("other", True), (expected, True)):
            remote = Mock(side_effect=[info, dict(state="linked", active=active, part=part)])
            with patch("install.confirm_in_viam", new_callable=AsyncMock) as verify:
                if active and part == expected:
                    install.setup(remote, self.options)
                    verify.assert_awaited_once_with(self.data, None, True)
                else:
                    with self.assertRaises(SystemExit):
                        install.setup(remote, self.options)
                    verify.assert_not_awaited()
            self.assertEqual(remote.call_count, 2)

    def test_link_rejects_non_viam_or_embedded_machine_settings(self):
        for edit in ("components", "app_address", "id"):
            obj = json.loads(self.data)
            if edit == "components":
                obj[edit] = []
            else:
                obj["cloud"][edit] = "other"
            self.file.write_text(json.dumps(obj))
            remote = self.remote()
            with self.assertRaises(SystemExit):
                install.setup(remote, self.options)
            self.assertEqual(remote.call_count, 2)
