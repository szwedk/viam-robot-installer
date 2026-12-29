import io
import json
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch

from products.viam_check import confirm_in_viam, machine_file, validate_demo


UNIT = "a2w-demo-01"
PART = "00000000-0000-4000-8000-000000000001"
KEY = {"id": "key-id", "key": "offline-test-value"}
CLOUD = {"id": PART, "app_address": "https://app.viam.com:443", "api_key": KEY}
DATA = json.dumps({"cloud": CLOUD}).encode()


class Credentials(unittest.TestCase):
    def test_file_size(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "viam.json"
            for invalid in (b"", bytes(1_048_577)):
                path.write_bytes(invalid)
                with self.assertRaises(SystemExit):
                    machine_file(path)
            path.write_bytes(DATA)
            self.assertEqual(machine_file(path), DATA)

    def test_cloud_credentials_only(self):
        self.assertEqual(validate_demo(DATA), PART)
        self.assertEqual(validate_demo(json.dumps({"cloud": {
            "id": PART, "app_address": "https://app.viam.com/", "secret": "legacy"}})), PART)
        for bad in ({"app_address": "https://app.viam.com.example.org"},
                    {"app_address": "http://app.viam.com"}, {"app_address": None},
                    {"id": "other"}, {"api_key": None}, {"api_key": {"id": "id", "key": " "}}):
            with self.subTest(bad=bad), self.assertRaises(SystemExit):
                validate_demo(json.dumps({"cloud": {**CLOUD, **bad}}))
        with self.assertRaises(SystemExit):
            validate_demo(json.dumps({"cloud": CLOUD, "processes": []}))


class ViamChecks(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.part = SimpleNamespace(id=PART, name=UNIT + "-main", main_part=True,
                                    robot="robot-id", fqdn="robot.invalid")
        self.app = Mock()
        self.app.app_client.get_robot_part = AsyncMock(return_value=self.part)
        self.app.app_client.get_robot = AsyncMock(return_value=SimpleNamespace(id="robot-id", name=UNIT))
        self.robot = AsyncMock()
        self.robot.get_version.return_value = SimpleNamespace(version="fixture")
        self.dial = AsyncMock(return_value=self.robot)
        modules = {
            "viam.app.viam_client": Mock(ViamClient=Mock(create_from_dial_options=AsyncMock(return_value=self.app))),
            "viam.robot.client": Mock(RobotClient=Mock(at_address=self.dial)),
            "viam.rpc.dial": Mock(),
            "google.protobuf.json_format": SimpleNamespace(MessageToDict=lambda value: value),
        }
        self.output = io.StringIO()
        for ctx in (patch.dict("sys.modules", modules), redirect_stdout(self.output)):
            ctx.__enter__()
            self.addCleanup(ctx.__exit__, None, None, None)

    async def test_preflight_without_robot_connection(self):
        await confirm_in_viam(DATA, UNIT, False)
        self.app.app_client.get_robot_part.assert_awaited_once_with(PART)
        self.app.app_client.get_robot.assert_awaited_once_with(self.part.robot)
        self.app.close.assert_called_once()
        self.dial.assert_not_awaited()

    async def test_refuse_wrong_robot_or_non_main_part(self):
        for unit, main in (("a2w-demo-02", True), (UNIT, False)):
            self.part.main_part = main
            with self.assertRaisesRegex(SystemExit, "main part"):
                await confirm_in_viam(DATA, unit, True)
        self.dial.assert_not_awaited()

    async def test_pc2_subpart_must_match_machine_name_part_id_and_role(self):
        self.part.name = UNIT + "-pc2"
        self.part.main_part = False
        await confirm_in_viam(DATA, UNIT, False, pc2_subpart=True)
        self.assertIn("PC2 sub-part", self.output.getvalue())
        with self.assertRaisesRegex(SystemExit, "main part"):
            await confirm_in_viam(DATA, UNIT, False)
        for field, bad in (("main_part", True), ("name", UNIT + "-other"),
                           ("id", "bad-id"), ("robot", "different-machine")):
            with self.subTest(field=field), patch.object(self.part, field, bad), \
                    self.assertRaisesRegex(SystemExit, "PC2 sub-part"):
                await confirm_in_viam(DATA, UNIT, False, pc2_subpart=True)
        with self.assertRaisesRegex(SystemExit, "PC2 sub-part"):
            await confirm_in_viam(DATA, "a2w-demo-02", False, pc2_subpart=True)
        self.dial.assert_not_awaited()

    async def test_live_checks_status_and_closes_connection(self):
        self.robot.get_machine_status.return_value = {
            "state": "STATE_RUNNING", "resources": [{"state": "STATE_READY"}]}
        await confirm_in_viam(DATA, UNIT, True)
        self.robot.close.assert_awaited_once()
        self.assertIn("1 resource ready", self.output.getvalue())
        self.assertNotIn(KEY["key"], self.output.getvalue())

    async def test_legacy_secret_cannot_query_cloud(self):
        data = json.dumps({"cloud": {"id": PART, "app_address": "https://app.viam.com", "secret": "legacy"}})
        with self.assertRaisesRegex(SystemExit, "API key"):
            await confirm_in_viam(data, UNIT, True)
        self.app.app_client.get_robot_part.assert_not_awaited()
        self.dial.assert_not_awaited()

    async def test_resource_error_prevents_live_result(self):
        self.robot.get_machine_status.return_value = {
            "state": "STATE_RUNNING", "resources": [{"state": "STATE_READY", "error": "offline"}]}
        with self.assertRaisesRegex(SystemExit, "not ready"):
            await confirm_in_viam(DATA, UNIT, True)
        self.robot.close.assert_awaited_once()
        self.assertNotIn("Viam live", self.output.getvalue())
