#!/usr/bin/env python3
"""Check an AgiBot X2 Ultra over Ethernet and stage Viam Agent for development."""

import argparse
import asyncio
from contextlib import contextmanager
import json
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile

from ethernet import cable
from pc2 import validate_machine
from profile_config import PROFILE, SHA256, VERSION, get_agent, read_profile


@contextmanager
def connection(ip, identity=None, unit=None):
    with tempfile.TemporaryDirectory(prefix="x2-", dir="/tmp") as tmp:
        ssh = ["ssh", "-S", f"{tmp}/ssh", "-o", "ConnectTimeout=8",
               "-o", "ServerAliveInterval=15", "-o", "ClearAllForwardings=yes",
               "-o", "ForwardAgent=no", "-o", "ForwardX11=no",
               "-o", "StrictHostKeyChecking=ask", "-o", "NumberOfPasswordPrompts=1"]
        if unit:
            ssh.extend(["-o", "HostKeyAlias=viam-x2-" + unit])
        if identity:
            ssh.extend(["-i", str(identity.expanduser()), "-o", "IdentitiesOnly=yes"])
        if not sys.stdin.isatty():
            ssh.extend(["-o", "BatchMode=yes"])
        target = "agi@" + ip
        print("Use the X2 development login if prompted. Check the SSH fingerprint on first use.", flush=True)
        result = subprocess.run(ssh + ["-M", "-fN", "-o", "ControlPersist=300", target])
        if result.returncode:
            raise SystemExit("Cannot sign in to PC2. Check the development account or SSH key. Nothing copied.")
        try:
            def remote(action, environment="", data=b""):
                source = Path(__file__).with_name("pc2.py").read_text()
                command = shlex.join(["python3", "-I", "-c", source, ip, action,
                                      SHA256["aarch64"], environment, source if action != "probe" else ""])
                call = ssh + ["-T", "-o", "ProxyCommand=false", target, command]
                if action == "run":
                    return foreground(call, data)
                result = subprocess.run(call, input=data, stdout=subprocess.PIPE, timeout=120)
                if result.returncode:
                    raise SystemExit("PC2 did not complete the request. Run the X2 check before retrying.")
                return json.loads(result.stdout)
            yield remote
        finally:
            subprocess.run(ssh + ["-O", "exit", target], capture_output=True, timeout=10)


def foreground(command, data):
    with subprocess.Popen(command, stdin=subprocess.PIPE, start_new_session=True) as ssh:
        try:
            ssh.stdin.write(len(data).to_bytes(4, "big") + data)
            ssh.stdin.flush()
            print("Development session running. Press Control-C to stop.", flush=True)
            ssh.wait()
        except KeyboardInterrupt:
            print("\nStopping the session…")
        finally:
            ssh.stdin.close()
            try:
                ssh.wait(timeout=18)
            except subprocess.TimeoutExpired:
                ssh.terminate()
                raise SystemExit("Session timed out. Verify PC2 before reconnecting.")
        if ssh.returncode:
            raise SystemExit("Session ended unexpectedly. Verify PC2 before reconnecting.")


def machine_file(path):
    path = path.expanduser()
    if not path.is_file() or path.stat().st_size > 1_048_576:
        raise SystemExit("Choose a Viam machine JSON file up to 1 MiB.")
    return path.read_bytes()


def check_main(unit, machine, part):
    if not part.main_part or (unit and machine.name != unit):
        raise SystemExit("Choose this robot's main part. Add extra computers as sub-parts on the same machine.")


async def confirm_in_viam(data, unit, live):
    try:
        from viam.app.viam_client import ViamClient
        from viam.robot.client import RobotClient
        from viam.rpc.dial import DialOptions
    except ImportError:
        raise SystemExit("Install viam-sdk in a Python environment to check the machine in Viam.")
    cloud = json.loads(data)["cloud"]
    key = cloud.get("api_key")
    if not key:
        raise SystemExit("Verification needs a cloud credentials file with the machine API key.")
    auth = dict(api_key_id=key["id"], api_key=key["key"])
    try:
        app = await ViamClient.create_from_dial_options(DialOptions.with_api_key(**auth))
        try:
            part = await app.app_client.get_robot_part(cloud["id"])
            machine = await app.app_client.get_robot(part.robot)
            check_main(unit, machine, part)
            print(f"Viam machine      {machine.name} / {part.name} (main)")
        finally:
            app.close()
        if live:
            from google.protobuf.json_format import MessageToDict
            robot = await RobotClient.at_address(part.fqdn, RobotClient.Options.with_api_key(**auth))
            try:
                report = MessageToDict(await robot.get_machine_status())
                resources = report.get("resources", [])
                if report.get("state") != "STATE_RUNNING" or any(
                        r.get("state") != "STATE_READY" or r.get("error") for r in resources):
                    raise SystemExit("Viam responded but the machine or its resources are not ready. Check Logs.")
                print(f"Viam live         Server {(await robot.get_version()).version}, "
                      f"{len(resources)} resources ready")
            finally:
                await robot.close()
    except Exception:
        raise SystemExit("Viam verification failed. Check the credentials, internet connection and Viam Logs.")


def setup(remote, args):
    info = remote("probe")
    env = info["target"]
    print("X2 PC2 verified   ARM64")
    print("Firmware         ", info["firmware"] or "unknown")
    print("Wi-Fi            ", "detected" if info["wifi"] else "not visible")
    print("Bluetooth        ", "detected" if info["bluetooth"] else "not visible")
    if info["existing"]:
        raise SystemExit("Existing system Viam setup left untouched.")
    if not env:
        raise SystemExit("No supported development environment detected. Check the aimdk-dev container "
                         "or use an Ubuntu companion. Nothing copied.")
    print("Development      ", env)
    status = remote("check", env)
    state = status["state"]
    print("Viam             ", {"new": "not installed", "staged": f"{VERSION} staged",
                              "linked": f"{VERSION} linked",
                              "existing": "existing files found"}[state])
    if state == "linked":
        print("Agent service    ", "active and enabled" if status["active"] else "inactive or disabled")
        if status.get("part"):
            print("Viam part        ", status["part"])
    if args.check:
        return
    if state == "existing":
        raise SystemExit("Stopped to protect the existing setup.")
    link = getattr(args, "link", None)
    verify = getattr(args, "verify", None)
    unit = getattr(args, "unit", None)
    if verify:
        data = machine_file(verify)
        if (state != "linked" or not status["active"]
                or validate_machine(data, persistent=True) != status["part"]):
            raise SystemExit("Check that PC2 is running and the file belongs to its linked Viam part.")
        asyncio.run(asyncio.wait_for(confirm_in_viam(data, unit, True), timeout=45))
        return
    if args.run or link:
        if link and env != "sandbox":
            raise SystemExit("Automatic startup requires the PC2 sandbox. Use --run in a container.")
        if state != "staged":
            raise SystemExit("Use an unlinked PC2 with the agent staged first.")
        data = machine_file(link or args.run)
        part_id = validate_machine(data, persistent=bool(link))
        print("Use one Viam machine per robot. This starts the software configured on that machine.")
        if link:
            print("Viam part        ", part_id)
            if unit:
                asyncio.run(asyncio.wait_for(confirm_in_viam(data, unit, False), timeout=30))
            if input("Save this private file on PC2 and start Viam at boot? [y/N] ").strip().lower() not in ("y", "yes"):
                raise SystemExit("Cancelled.")
            if not remote("link", env, data)["active"]:
                raise SystemExit("Viam did not start. Run --check to inspect PC2.")
            print("PC2 service enabled and started. Confirm Live in Viam after the server downloads.")
            return
        if input("Start a foreground session? [y/N] ").strip().lower() not in ("y", "yes"):
            raise SystemExit("Cancelled.")
        remote("run", env, data)
        return
    if state in ("staged", "linked"):
        print("Already installed. Nothing changed.")
        return
    if not args.stage and input("Install Viam Agent here and leave it stopped? [y/N] ").strip().lower() not in ("y", "yes"):
        raise SystemExit("Cancelled. Nothing copied.")
    result = remote("stage", env, get_agent("aarch64"))
    if result["version"] != VERSION or remote("check", env)["state"] != "staged":
        raise SystemExit("Could not verify the staged agent. Check PC2.")
    print(f"Viam Agent {VERSION} verified in {env}. Stopped and unlinked.")
    print("For an internal demo use --link with the main part's viam.json. Keep customer units unlinked.")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--profile", "--config", type=Path, default=PROFILE)
    parser.add_argument("--host", help="select a wired PC2 address if two cables are connected")
    parser.add_argument("--unit", help="asset name for SSH host keys and Viam name checks, e.g. x2-demo-01")
    parser.add_argument("--identity", type=Path, help="SSH identity file for PC2")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--check", "--dry-run", action="store_true", help="verify PC2 without installing")
    action.add_argument("--cable-only", action="store_true", help="check the Ethernet link without signing in")
    action.add_argument("--stage", "--yes", action="store_true", help="install only, with no network changes")
    action.add_argument("--run", type=Path, metavar="VIAM.JSON", help="start a foreground development session")
    action.add_argument("--link", type=Path, metavar="VIAM.JSON", help="link a staged sandbox agent and start at boot")
    action.add_argument("--verify", type=Path, metavar="VIAM.JSON", help="check the linked part and live resources using viam-sdk")
    args = parser.parse_args()
    if sum(arg.split("=")[0] in ("--profile", "--config") for arg in sys.argv[1:]) > 1:
        parser.error("Choose only one X2 profile.")
    if args.unit is not None and not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", args.unit):
        parser.error("Use a short lowercase unit name with letters, digits and hyphens.")
    profile = read_profile(args.profile)
    selected = args.host or (profile["ROBOT_HOST"] if args.profile.resolve() != PROFILE else None)
    device, ip = cable(selected)
    print(f"X2 Ethernet      {device} → {ip}", flush=True)
    if args.cable_only:
        reply = subprocess.run(["ping", "-c", "1", "-W", "1500" if sys.platform == "darwin" else "2",
                                ip], capture_output=True, timeout=6)
        if reply.returncode:
            raise SystemExit("No ping reply. Check power and the Ethernet cable.")
        print("Ethernet replied. Sign in with --check to verify PC2.")
        return
    with connection(ip, args.identity, args.unit) as remote:
        setup(remote, args)


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        sys.exit("Cancelled. Run the X2 check to verify status.")
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"Could not complete the X2 operation ({type(error).__name__}). Check Ethernet and SSH.")
