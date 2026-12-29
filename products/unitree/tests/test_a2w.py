import argparse
import io
import json
from contextlib import redirect_stdout
from pathlib import Path
import shlex
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch
import uuid

import install
import pc2
from products.x2 import profile_config

IP = "192.168.123.162"
PROFILE = install.PRODUCTS / "a2w.conf"
PART = str(uuid.uuid4())


def options(**kwargs):
    profile = install.load_profile(PROFILE, "a2w")
    args = dict(check=False, stage=False, fragment=None, config=None, mode=None,
                profile=profile, labels=install.labels(profile), unit="a2w-demo-01")
    return argparse.Namespace(**{**args, **kwargs})


def status(**changes):
    info = dict(hostname="unitree-a2w-pc2", state="new", service="inactive",
                wifi={}, bluetooth="not detected", route=False, phone=None, hotspot=None)
    return json.dumps({**info, **changes}).encode()


class A2W(unittest.TestCase):
    def test_same_wired_address_does_not_identify_the_robot(self):
        for ip in pc2.ADDRESSES:
            def verify(host="unitree-a2w-pc2", product="a2w", arch="x86_64", wireless=False):
                card = dict(link_type="ether", addr_info=[dict(local=ip)], wireless=wireless)
                pc2.verify_pc2(host, arch, "Intel Core i7-1355U", [card], ip, product)

            verify()
            verify("Unitree-A2-W-PC2")
            verify("unitree-a2-pc2")
            for kwargs in (dict(host="unitree-h2-pc2"), dict(product="h2"), dict(arch="aarch64"),
                           dict(host="unitree-a2-pc1"), dict(host="unitree-a2w-pc3"), dict(wireless=True)):
                with self.subTest(kwargs=kwargs), self.assertRaises(SystemExit):
                    verify(**kwargs)

    def test_auto_detect_reads_hostname_and_runs_matching_check_only(self):
        for product, host in (("a2w", "Unitree-A2W-PC2"), ("h2", "unitree-h2-pc2")):
            remote = Mock(side_effect=[host.encode(), status(hostname=host.lower())])
            install.run_profile(remote, IP, options(check=True))
            self.assertEqual(remote.call_count, 2)
            args = shlex.split(remote.call_args.args[0])
            self.assertEqual(args[-2:], [IP, product])
            self.assertNotIn("sudo", args)
        remote = Mock(return_value=b"unrecognized")
        with self.assertRaises(SystemExit):
            install.run_profile(remote, IP, options(stage=True))
        remote.assert_called_once_with("hostname")

    def test_remote_inspection_source_executes_with_real_arguments(self):
        # Execute the exact script sent via SSH against a simulated PC2.
        remote = Mock(return_value=status())
        install.setup(remote, IP, options(check=True))
        command = shlex.split(remote.call_args.args[0])
        self.assertEqual(command[:3], ["/usr/bin/python3", "-I", "-c"])

        def probe(*args, **kwargs):
            args = args[0]
            if args[0] == "ip" and "-j" in args:
                result = json.dumps([dict(ifname="eth0", link_type="ether", addr_info=[dict(local=IP)])])
            elif args[0] == "systemctl" and "LoadState" in args:
                result = "not-found"
            else:
                result = ""
            return Mock(returncode=0, stdout=result)

        output = io.StringIO()
        with patch("sys.argv", ["-c"] + command[4:]), patch("platform.machine", return_value="x86_64"), \
                patch("platform.node", return_value="unitree-a2w-pc2"), patch("shutil.which", return_value=None), \
                patch("pathlib.Path.read_text", return_value="Intel Core i7-1355U"), \
                patch("pathlib.Path.iterdir", return_value=[]), patch("pathlib.Path.exists", return_value=False), \
                patch("os.path.lexists", return_value=False), patch("subprocess.run", side_effect=probe), \
                redirect_stdout(output):
            scope = {"__name__": "__main__"}
            exec(command[3], scope)
        self.assertEqual(scope["OVERRIDE"].name, "a2w.conf")
        self.assertEqual(json.loads(output.getvalue())["state"], "new")

    def test_ambiguous_family_requires_confirmation_before_copy(self):
        remote = Mock(return_value=status(hostname="unitree-a2-pc2"))
        with patch("builtins.input", return_value="no"), patch("install.agent") as download, self.assertRaises(SystemExit):
            install.setup(remote, IP, options(stage=True))
        download.assert_not_called()
        self.assertEqual(remote.call_count, 1)

    def test_stage_no_radios_or_credentials(self):
        remote = Mock(side_effect=[status(), b"/tmp/a2w.1234567890", None, None, None])
        with patch("install.agent", return_value=b"verified-agent"):
            install.setup(remote, IP, options(stage=True))
        self.assertEqual(remote.call_args_list[2].args[1], b"verified-agent")
        self.assertEqual(shlex.split(remote.call_args_list[3].args[0])[-8:],
                         [IP, "a2w", "stage", "/tmp/a2w.1234567890", "", "Unitree", "Unitree A2-W", "A2W"])
        self.assertIn("rmdir", remote.call_args.args[0])

    def test_demo_link_requires_matching_cloud_before_copy(self):
        remote = Mock(return_value=status(state="staged"))
        data = json.dumps(dict(cloud=dict(id=PART, app_address="https://app.viam.com",
                                          api_key=dict(id="test", key="demo")))).encode()
        with patch("install.machine_file", return_value=data), \
                patch("install.confirm_in_viam", new_callable=AsyncMock, side_effect=SystemExit()) as confirm, \
                self.assertRaises(SystemExit):
            install.setup(remote, IP, options(config=Path("demo.json")))
        confirm.assert_awaited_once_with(data, "a2w-demo-01", False)
        self.assertEqual(remote.call_count, 1)

    def test_verify_requires_running_service_and_matching_installed_part(self):
        info = dict(state="machine file present", service="active")
        properties = {"UnitFileState": "enabled", "ExecStart": pc2.EXEC,
                      "ControlGroup": "/system.slice/viam-agent.service"}
        with tempfile.TemporaryDirectory() as tmp, patch("pc2.prop", side_effect=properties.__getitem__), \
                patch("pc2.server_in_group", return_value=True) as running, \
                patch("pc2.CREDENTIALS", Path(tmp) / "file"):
            pc2.CREDENTIALS.write_text(json.dumps(dict(cloud=dict(id=PART))))
            pc2.check_link(info, PART)
            running.return_value = False
            with self.assertRaises(SystemExit):
                pc2.check_link(info, PART)
            running.return_value = True
            with self.assertRaises(SystemExit):
                pc2.check_link(info, str(uuid.uuid4()))
            with self.assertRaises(SystemExit):
                pc2.check_link(dict(info, service="inactive"), PART)

    def test_server_must_be_local_to_the_agent_service(self):
        group = "/system.slice/viam-agent.service"
        with tempfile.TemporaryDirectory() as folder:
            entry = Path(folder) / "345"
            entry.mkdir()
            (entry / "comm").write_text("viam-server\n")
            (entry / "cgroup").write_text("0::/unrelated.service\n")
            self.assertFalse(pc2.server_in_group(group, entry.parent))
            (entry / "cgroup").write_text("0::" + group + "\n")
            self.assertTrue(pc2.server_in_group(group, entry.parent))

    def test_custom_profile_port_is_used(self):
        with tempfile.TemporaryDirectory() as folder:
            copy = Path(folder) / "port6.conf"
            copy.write_text(PROFILE.read_text().replace(".123.", ".124."))
            with patch("sys.argv", ["install.py", "--profile", str(copy), "--check"]), \
                    patch("products.unitree.ethernet.wired_pc2") as cable, \
                    patch("install.connection"), patch("install.setup"):
                install.main("a2w")
                cable.assert_called_once_with("unitree@192.168.124.162")

    def test_link_and_verify_need_a_unit(self):
        for action in ("--link", "--verify", "--config"):
            with patch("sys.argv", ["install.py", action, "test.json"]), \
                    patch("install.connection") as connect, self.assertRaises(SystemExit):
                install.main("a2w")
            connect.assert_not_called()

    def test_dock_ping_never_opens_an_install_session(self):
        dock = "192.168.123.164"
        with patch("sys.argv", ["install.py", "--cable-only", "--host", "unitree@" + dock]), \
                patch("products.unitree.ethernet.matching_links", return_value={("en0", dock)}), \
                patch("subprocess.run", return_value=Mock(returncode=0)) as ping, \
                patch("install.connection") as connect:
            install.main("a2w")
            self.assertEqual(ping.call_args.args[0][:4], ["ping", "-n", "-c", "3"])
            self.assertEqual(ping.call_args.args[0][-1], dock)
            connect.assert_not_called()

    def test_dock_ip_alone_is_never_an_install_target(self):
        for action in ("--stage", "--check"):
            with patch("sys.argv", ["install.py", action, "--host", "192.168.123.164"]), \
                    patch("install.connection") as connect, self.assertRaises(SystemExit):
                install.main("a2w")
            connect.assert_not_called()

    def test_wrong_profile_fails_before_ssh(self):
        with self.assertRaises(SystemExit):
            install.load_profile(install.PROFILE, "a2w")
        with self.assertRaises(SystemExit):
            install.load_profile(PROFILE, "h2")


class Dock(unittest.TestCase):
    def test_dedicated_profile_always_selects_pc3(self):
        path = install.PRODUCTS / "a2w" / "dock.conf"
        integration = ["install.py", "--profile", str(path), "--unit", "a2w-demo-01"]
        with patch("sys.argv", [*integration, "--check"]), \
                patch("products.unitree.ethernet.matching_links", return_value={("en0", install.DOCK)}), \
                patch("install.connection") as connect, patch("install.setup") as setup:
            install.main("a2w")
            connect.assert_called_once_with(install.DOCK, "a2w-demo-01", None, dock=True)
            self.assertTrue(setup.call_args.args[2].dock)
        for invalid in (["--host", IP], ["--pc2-subpart", "--link", "unused.json"], ["--mode", "portal"]):
            with self.subTest(invalid=invalid), patch("sys.argv", integration + invalid), \
                    patch("install.connection") as connect, self.assertRaises(SystemExit):
                install.main("a2w")
            connect.assert_not_called()
        for before, after in (("123.164", "123.162"), ("123.99", "123.164"), ("TARGET=dock", "TARGET=auto")):
            with self.subTest(before=before), patch.object(Path, "read_text", return_value=path.read_text().replace(before, after)), \
                    self.assertRaises(SystemExit):
                install.load_profile(path, "a2w")

    def test_subpart_is_opt_in_and_pc2_only(self):
        args = ["install.py", "--pc2-subpart"]
        for invalid in (["--check"], ["--stage"], ["--link", "part.json"],
                        ["--unit", "unit", "--dock", "--link", "part.json"]):
            with self.subTest(invalid=invalid), patch("sys.argv", args + invalid), \
                    patch("install.connection") as connect, self.assertRaises(SystemExit):
                install.main("a2w")
            connect.assert_not_called()
        data = json.dumps(dict(cloud=dict(id=PART, app_address="https://app.viam.com",
                                          api_key=dict(id="fixture", key="demo")))).encode()
        for check in (False, True):
            remote = Mock(return_value=status(state="machine file present" if check else "staged"))
            opts = options(pc2_subpart=True, **{"verify" if check else "config": Path("part.json")})
            with patch("install.machine_file", return_value=data), \
                    patch("install.confirm_in_viam", new_callable=AsyncMock, side_effect=SystemExit()) as confirm, \
                    self.assertRaises(SystemExit):
                install.setup(remote, IP, opts)
            confirm.assert_awaited_once_with(data, opts.unit, check, pc2_subpart=True)
            self.assertEqual(remote.call_count, 2 if check else 1)

    def test_dock_menu_without_wireless_defaults(self):
        profile = install.load_profile(install.PRODUCTS / "a2w/dock.conf", "a2w")
        args = options(dock=True, profile=profile)
        with patch("builtins.input", return_value="1"):
            self.assertEqual(install.choose(json.loads(status()), args), "stage")
        with patch("builtins.input", side_effect=["1", "my-demo.json"]):
            self.assertEqual(install.choose(json.loads(status(state="staged")), args), "wired")
            self.assertEqual(args.config, Path("my-demo.json"))

    def test_dock_requires_asset_label_and_preserves_network(self):
        for args in (["--check"], ["--stage"], ["--unit", "a", "--mode", "portal"],
                     ["--unit", "a", "--fragment", PART], ["--unit", "a", "--host", IP],
                     ["--unit", "a", "--write-defaults", "unused"]):
            with self.subTest(args=args), patch("sys.argv", ["install.py", "--dock", *args]), \
                    patch("sys.stdin.isatty", return_value=False), patch("install.connection") as connect, \
                    self.assertRaises(SystemExit):
                install.main("a2w")
            connect.assert_not_called()
        with patch("os.geteuid", return_value=0), patch("pc2.inspect") as inspect:
            for mode in ("hotspot", "phone"):
                with self.assertRaises(SystemExit):
                    pc2.install(install.DOCK, "a2w-dock", mode, "", "", "", "", "")
            inspect.assert_not_called()

    def test_dock_uses_direct_link_and_separate_host_key(self):
        with patch("sys.argv", ["install.py", "--dock", "--check"]), \
                patch("sys.stdin.isatty", return_value=True), patch("builtins.input", return_value="a2w-demo-01"), \
                patch("products.unitree.ethernet.matching_links", return_value={("en0", install.DOCK)}) as link, \
                patch("subprocess.run", return_value=Mock(returncode=0, stdout=status())) as ssh:
            install.main("a2w")
        link.assert_called_once_with((install.DOCK,))
        self.assertEqual(ssh.call_count, 3)
        for call in ssh.call_args_list:
            self.assertIn("HostKeyAlias=viam-unitree-a2w-demo-01-pc3", call.args[0])
            self.assertIn("unitree@" + install.DOCK, call.args[0])
        command = shlex.split(ssh.call_args_list[1].args[0][-1])
        self.assertEqual(command[-2:], [install.DOCK, "a2w-dock"])
        self.assertNotIn("sudo", command)

    def test_dock_checks_jetson_bridge_and_physical_wired_member(self):
        bridge = dict(ifname="br0", operstate="UP", addr_info=[dict(local=install.DOCK)])
        port = dict(ifname="eth12", master="br0", link_type="ether", wireless=False, operstate="UP")
        model = "NVIDIA Jetson Orin NX Engineering Reference Developer Kit Super\0"
        def verify(arch="aarch64", board=model, endpoint=install.DOCK, **member):
            pc2.verify_dock(arch, board, [bridge, {**port, **member}], endpoint)
        with patch("pathlib.Path.exists", return_value=True) as physical:
            verify()
            for changes in (dict(arch="x86_64"), dict(board="Jetson Nano"), dict(endpoint=IP),
                            dict(wireless=True), dict(operstate="DOWN"), dict(master="other")):
                with self.subTest(changes=changes), self.assertRaises(SystemExit):
                    verify(**changes)
            physical.return_value = False
            with self.assertRaises(SystemExit):
                verify()
            physical.return_value = True
            bridge["addr_info"] = [dict(local=IP)]
            with self.assertRaises(SystemExit):
                verify()

    def test_stage_dock_uses_pinned_arm_agent(self):
        self.assertEqual((pc2.VERSION, pc2.DOCK_SHA256),
                         (profile_config.VERSION, profile_config.SHA256["aarch64"]))
        remote = Mock(side_effect=[status(hostname="tegra-ubuntu"), b"/tmp/a2w-dock.1234567890", None, None, None])
        with patch("builtins.input", return_value="yes"), patch("install.agent") as intel, \
                patch("install.get_agent", return_value=b"arm64") as download:
            install.setup(remote, install.DOCK, options(dock=True, stage=True))
        intel.assert_not_called()
        download.assert_called_once_with("aarch64")
        self.assertEqual(remote.call_args_list[2].args[1], b"arm64")
        command = shlex.split(remote.call_args_list[3].args[0])
        self.assertEqual(command[-8:-5], [install.DOCK, "a2w-dock", "stage"])
        scope = {"__name__": "__main__"}
        with patch("sys.argv", ["-c", *command[-8:]]), patch("os.geteuid", return_value=1), \
                self.assertRaisesRegex(SystemExit, "Administrator"):
            exec(command[command.index("-c") + 1], scope)
        self.assertEqual(scope["OVERRIDE"].name, "a2w-dock.conf")
        self.assertEqual(scope["SHA256"], pc2.DOCK_SHA256)

    def test_dock_declines_wrong_robot_and_protects_existing_setup(self):
        for state in ("machine file present", "existing Viam setup", "new"):
            remote = Mock(return_value=status(state=state))
            with patch("builtins.input", return_value="n"), patch("install.get_agent") as download, \
                    self.assertRaises(SystemExit):
                install.setup(remote, install.DOCK, options(dock=True, stage=True))
            download.assert_not_called()
            self.assertEqual(remote.call_count, 1)

    def test_dock_link_and_verify_use_main_part_checks(self):
        data = json.dumps(dict(cloud=dict(id=PART, app_address="https://app.viam.com",
                                          api_key=dict(id="test", key="demo")))).encode()
        for verify in (False, True):
            remote = Mock(side_effect=[status(state="machine file present"), None] if verify else
                          [status(state="staged"), b"/tmp/a2w-dock.1234567890", None, None, None])
            args = options(dock=True, **{"verify" if verify else "config": Path("demo.json")})
            with patch("builtins.input", return_value="yes"), patch("install.machine_file", return_value=data), \
                    patch("install.confirm_in_viam", new_callable=AsyncMock) as confirm:
                install.setup(remote, install.DOCK, args)
            confirm.assert_awaited_once_with(data, args.unit, verify)
            command = shlex.split(remote.call_args_list[1 if verify else 3].args[0])
            self.assertEqual(command[-8:-5], [install.DOCK, "a2w-dock", "verify" if verify else "wired"])
