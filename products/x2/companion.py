#!/usr/bin/env python3
"""Prepare Viam locally on a dedicated Ubuntu companion, never on the X2."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import uuid

from profile_config import PROFILE, SHA256, VERSION, get_agent, read_profile

AGENT = Path("/opt/viam/bin/viam-agent")
DEFAULTS = Path("/etc/viam-defaults.json")
CREDENTIALS = Path("/etc/viam.json")
OVERRIDE = Path("/etc/systemd/system/viam-agent.service.d/x2-companion.conf")
BASE = "[Service]\nUMask=0077\nExecStart=\nExecStart=/opt/viam/bin/viam-agent --config /etc/viam.json"
WAIT = f"[Unit]\nConditionFileNotEmpty={CREDENTIALS}\n{BASE}\n"
SETUP = BASE + " --enable-networking\n"


def require(ok, message):
    if not ok:
        raise SystemExit(message)


def run(*cmd):
    return subprocess.run(cmd, text=True, capture_output=True, check=True, timeout=45,
                          env={**os.environ, "LC_ALL": "C"}).stdout.strip()


def check_host():
    arch = platform.machine()
    require(platform.system() == "Linux" and arch in SHA256
            and re.search(r'^ID="?ubuntu"?$', Path("/etc/os-release").read_text(), re.M)
            and Path("/proc/1/comm").read_text().strip() == "systemd",
            "Run locally on a separate ARM64 or x86-64 Ubuntu computer with systemd.")
    virt = subprocess.run(["systemd-detect-virt", "--container"], text=True, capture_output=True, timeout=5)
    require(virt.returncode == 1 and virt.stdout.strip() == "none", "Use a full Ubuntu system, outside containers.")
    markers = [platform.node()]
    for path in ("/proc/device-tree/model", "/sys/class/dmi/id/sys_vendor",
                 "/sys/class/dmi/id/product_name"):
        if Path(path).is_file():
            markers.append(Path(path).read_text(errors="ignore"))
    addresses = run("ip", "-4", "-o", "address", "show")
    require(not re.search(r"agibot|^agi[-_]|unitree|genie[-_]?x2", " ".join(markers), re.I)
            and not any(map(os.path.lexists, ("/agibot", "/usr/bin/agirun", "/home/agi", "/etc/agibot", "/opt/agibot")))
            and not re.search(r"\b10\.0\.(?:1|200)\.4[012]/", addresses),
            "Robot computer detected. Run this only on a separate Ubuntu companion.")
    return arch


def prop(key, unit="viam-agent"):
    return run("systemctl", "show", unit, "-p", key, "--value")


def state(arch):
    existing = (CREDENTIALS, DEFAULTS, "/etc/viam.json.old", "/etc/viam-agent.json",
                "/etc/viam-provisioning.json", "/root/.viam/cached_cloud_config", "/usr/local/bin/viam-server")
    if any(map(os.path.lexists, existing)) or prop("LoadState", "viam-server") != "not-found":
        return "existing"
    if prop("LoadState") == "not-found" and not prop("DropInPaths") and not any(map(os.path.lexists, (
            "/opt/viam", OVERRIDE.parent, "/etc/systemd/system/viam-agent.service",
            "/usr/local/lib/systemd/system/viam-agent.service",
            "/etc/systemd/system/multi-user.target.wants/viam-agent.service"))):
        return "new"
    if (prop("DropInPaths") == str(OVERRIDE) and prop("ActiveState") == "inactive"
            and prop("UnitFileState") == "enabled" and "--enable-" not in prop("ExecStart")
            and OVERRIDE.read_text() == WAIT and AGENT.is_file()
            and hashlib.sha256(AGENT.read_bytes()).hexdigest() == SHA256[arch]):
        return "staged"
    return "existing"


def radio(mode):
    require(shutil.which("nmcli"), "Install NetworkManager 1.30 or later for wireless setup.")
    version = re.search(r"(\d+)\.(\d+)", run("nmcli", "--version"))
    require(version and tuple(map(int, version.groups())) >= (1, 30), "Update NetworkManager to 1.30 or later.")
    rows = run("nmcli", "-t", "-f", "DEVICE,TYPE,STATE", "device").splitlines()
    require(not any(":ethernet:" in row and not row.endswith(":unmanaged") for row in rows),
            "Viam may change managed Ethernet. Use an isolated companion or --stage.")
    wifi = [row.split(":")[0] for row in rows if row.endswith(":wifi:disconnected")]
    require(len(wifi) == 1 and sum(":wifi:" in row for row in rows) == 1,
            "Wireless setup needs one disconnected, managed Wi-Fi adapter.")
    if mode == "portal":
        require(shutil.which("dnsmasq") and shutil.which("curl")
                and run("nmcli", "-g", "WIFI-PROPERTIES.AP", "device", "show", wifi[0]) == "yes",
                "Portal setup needs AP mode, dnsmasq and curl.")
    else:
        require(shutil.which("bluetoothctl") and Path("/sys/class/bluetooth/hci0").exists()
                and prop("ActiveState", "bluetooth") == "active",
                "App setup needs a Bluetooth adapter and active BlueZ.")
        status = run("bluetoothctl", "show")
        require("Powered: yes" in status and re.search(r"SupportedInstances:\s+0x0*[1-9a-f]", status, re.I)
                and re.search(r"ActiveInstances:\s+0x0+\b", status),
                "App setup needs a powered, idle Bluetooth adapter with BLE advertising.")
    return wifi[0]


def settings(profile, mode, fragment, interface=None):
    app = mode == "app"
    require(not app or fragment, "App setup needs an X2 fragment ID. Use --fragment-id or choose portal.")
    network = dict(manufacturer=profile["MANUFACTURER"], model=profile["MODEL"],
                   hotspot_ssid=profile["HOTSPOT_PREFIX"] + "-" + secrets.token_hex(3).upper(),
                   disable_wifi_provisioning=app, disable_bt_provisioning=not app,
                   disable_captive_portal_redirect=True, bluetooth_trust_all=False,
                   device_reboot_after_offline_minutes=0)
    if fragment:
        network["fragment_id"] = str(fragment)
    if interface:
        network["hotspot_interface"] = interface
    if not app:
        network["hotspot_password"] = secrets.token_hex(10)
    return {"network_configuration": network}


def write(path, text, replace=False):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w") as stream:
        tmp = Path(stream.name)
        try:
            stream.write(text)
            stream.flush()
            if path == OVERRIDE:
                os.fchmod(stream.fileno(), 0o644)
            os.fsync(stream.fileno())
            if replace:
                tmp.replace(path)
            else:
                os.link(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def stage(arch):
    data = get_agent(arch)
    require(state(arch) == "new", "Existing Viam installation. Nothing replaced.")
    with tempfile.TemporaryDirectory(dir="/opt") as work:
        binary = Path(work) / "viam-agent"
        binary.write_bytes(data)
        binary.chmod(0o700)
        # Install the guard before the upstream installer enables its systemd unit.
        OVERRIDE.parent.mkdir()
        write(OVERRIDE, WAIT)
        run(str(binary), "--install")
    run("systemctl", "daemon-reload")
    require(state(arch) == "staged", "Inspect the Viam service before continuing.")


def start_setup(config):
    net = config["network_configuration"]
    name = net["hotspot_ssid"]
    write(DEFAULTS, json.dumps(config))
    try:
        write(OVERRIDE, SETUP, replace=True)
        run("systemctl", "daemon-reload")
        command = prop("ExecStart")
        require("--enable-networking" in command and "--enable-syscfg" not in command,
                "Unexpected service options.")
        run("systemctl", "start", "viam-agent")
        invocation = prop("InvocationID")
        require(re.fullmatch("[0-9a-f]{32}", invocation), "Could not identify Viam's startup.")
        for _ in range(45):
            logs = run("journalctl", "--no-pager", "-q", f"_SYSTEMD_INVOCATION_ID={invocation}", "-o", "cat")
            require(prop("ActiveState") == "active" and prop("InvocationID") == invocation,
                    "Viam Agent stopped or restarted during setup.")
            if net["disable_wifi_provisioning"] and "BLE provisioning started in" in logs:
                status = run("bluetoothctl", "show")
                if (f"Alias: {name}" in status and re.search(r"ActiveInstances:\s+0x0*[1-9a-f]", status, re.I)):
                    print(f"Add {name} in the Viam app and choose Wi-Fi.")
                    return
            elif not net["disable_wifi_provisioning"] and "Hotspot provisioning set up successfully" in logs:
                page = subprocess.run(["curl", "--disable", "-fsS", "--noproxy", "*", "--max-time", "2",
                                       "-H", "Host: viam.setup", "http://10.42.0.1/"],
                                      capture_output=True, timeout=5)
                if page.returncode == 0 and b"<html" in page.stdout.lower():
                    print(f"Join {name} with password {net['hotspot_password']} and open http://viam.setup.")
                    return
            time.sleep(1)
        raise SystemExit("Could not verify setup. Inspect journalctl -u viam-agent.")
    except BaseException:
        if not os.path.lexists(CREDENTIALS):
            run("systemctl", "stop", "viam-agent")
            write(OVERRIDE, WAIT, replace=True)
            run("systemctl", "daemon-reload")
            DEFAULTS.unlink()
        raise


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", type=Path, default=PROFILE)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--check", action="store_true", help="inspect this companion only (default)")
    action.add_argument("--stage", action="store_true", help="install the stopped agent without managing networks")
    action.add_argument("--setup", action="store_true", help="start wireless provisioning after confirmation")
    action.add_argument("--write-defaults", type=Path, metavar="PATH", help="export private settings offline")
    parser.add_argument("--mode", choices=("app", "portal"))
    parser.add_argument("--fragment-id", type=uuid.UUID, metavar="ID")
    args = parser.parse_args(argv)
    profile = read_profile(args.profile)
    mode = args.mode or profile["MODE"]
    fragment = args.fragment_id or profile["FRAGMENT_ID"]
    if args.write_defaults:
        path = args.write_defaults
        require(not any(p.resolve() in path.resolve().parents for p in (Path("/etc"), Path("/opt/viam"))),
                "Export outside system configuration directories. Use --setup to install.")
        write(path, json.dumps(settings(profile, mode, fragment), indent=2) + "\n")
        print(f"Private settings saved to {path}. Keep this file out of source control.")
        return

    arch = check_host()
    current = state(arch)
    print(f"Ubuntu companion ({arch}) · Viam {current}")
    if not (args.stage or args.setup):
        try:
            print(f"{mode} radio available on {radio(mode)}")
        except SystemExit as error:
            print(f"Wireless setup unavailable. {error}")
        return
    require(current != "existing", "Existing Viam setup detected. Nothing replaced.")
    if current == "staged" and args.stage:
        return
    require(os.geteuid() == 0, "Run with sudo on the dedicated companion.")
    if args.setup:
        config = settings(profile, mode, fragment, radio(mode))
        print("Viam may disconnect Wi-Fi and restart Bluetooth. Nearby devices could claim this companion.")
    require(input("Type COMPANION to confirm this is a separate computer   ").strip() == "COMPANION",
            "Cancelled. No changes made.")
    if current == "new":
        stage(arch)
    if args.setup:
        require(radio(mode) == config["network_configuration"]["hotspot_interface"], "Wi-Fi adapter changed.")
        require(state(arch) == "staged", "Viam files changed. Inspect before continuing.")
        start_setup(config)
    else:
        print(f"Viam Agent {VERSION} installed and waiting. Use --setup to start wireless provisioning.")


if __name__ == "__main__":
    try:
        main()
    except (EOFError, KeyboardInterrupt):
        sys.exit("Cancelled. Run --check for current status.")
    except (OSError, subprocess.SubprocessError) as error:
        sys.exit(f"Companion check or setup failed ({error}). Run --check before retrying.")
