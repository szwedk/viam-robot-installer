#!/usr/bin/env python3
"""Install Viam Agent on a Unitree development computer over direct Ethernet."""

import argparse
import asyncio
from contextlib import contextmanager
import hashlib
import ipaddress
import json
from pathlib import Path
import re
import shlex
import socket
import subprocess
import sys
import tempfile
import uuid

if __package__:
    from . import pc2
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    import pc2

from products.unitree.ethernet import DOCK
from products.viam_check import machine_file, validate_demo, confirm_in_viam
from products.x2.profile_config import get_agent

URL = f"https://storage.googleapis.com/packages.viam.com/apps/viam-agent/viam-agent-v{pc2.VERSION}-x86_64"
PRODUCTS = Path(__file__).resolve().parent.parent
PROFILE = PRODUCTS / "h2.conf"
MODES = {"portal": "hotspot", "app": "phone"}


def load_profile(path, product="h2"):
    profile = {}
    for line in path.read_text().splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, sep, value = line.partition("=")
        key = key.strip()
        pc2.require(sep and key not in profile, "Expected one KEY=value per line in the Unitree profile.")
        profile[key] = " ".join(shlex.split(value, comments=True))
    pc2.require(profile.get("INSTALLER") == product, f"Choose the {product} profile.")
    if "TARGET" in profile:
        pc2.require(product == "a2w" and profile["TARGET"] == "dock"
                    and profile.get("ROBOT_HOST") == "unitree@" + DOCK
                    and profile.get("PC_CABLE_IP") == "192.168.123.99/24",
                    "Use the A2-W dock profile for PC3 on 192.168.123.164.")
        profile.setdefault("HOTSPOT_PREFIX", "A2W")
    else:
        pc2.require(profile.get("MODE") in MODES, "MODE must be portal or app.")
        pc2.require(profile.get("ROBOT_HOST") in {f"unitree@{ip}" for ip in pc2.ADDRESSES},
                    "ROBOT_HOST must be the wired unitree@PC2 address.")
    pc2.require(profile.get("MODEL") and profile.get("MANUFACTURER"), "Set MODEL and MANUFACTURER.")
    pc2.require(re.fullmatch(r"[A-Za-z0-9_-]{1,25}", profile.get("HOTSPOT_PREFIX", "")),
                "Use 1–25 letters, numbers, hyphens or underscores for HOTSPOT_PREFIX.")
    try:
        if profile.get("FRAGMENT_ID"):
            profile["FRAGMENT_ID"] = str(uuid.UUID(profile["FRAGMENT_ID"]))
    except ValueError:
        raise SystemExit("Set FRAGMENT_ID to a Viam fragment UUID or leave it blank.")
    return profile


def discover(fallback=pc2.ADDRESSES[0]):
    # A scoped link-local address works even when the laptop has no static IPv4.
    try:
        answers = socket.getaddrinfo("unitree-h2-pc2.local", 22, 0, socket.SOCK_STREAM)
    except socket.gaierror:
        answers = []
    links = {socket.getnameinfo(addr, socket.NI_NUMERICHOST | socket.NI_NUMERICSERV)[0]
             for family, _, _, _, addr in answers if family == socket.AF_INET6
             and addr[3] and ipaddress.ip_address(addr[0]).is_link_local}
    if len(links) == 1:
        return links.pop()
    if len(links) > 1:
        raise SystemExit("More than one connection found. Keep only the PC2 cable connected or use --host.")
    return fallback


@contextmanager
def connection(host, unit=None, identity=None, *, dock=False):
    if dock:
        pc2.require(host == DOCK and unit, "Use --dock with the A2-W asset label.")
    else:
        pc2.require(host in pc2.ADDRESSES or (re.fullmatch(r"[a-fA-F0-9:]+%[\w.-]+", host)
                    and ipaddress.ip_address(host.split("%")[0]).is_link_local),
                    "Use the wired PC2 address, such as 192.168.124.162.")
    target_name = "A2-W dock (PC3)" if dock else "PC2"
    print(f"Connecting to {target_name} at {host}…", flush=True)
    print("Use the robot’s unitree password if asked. Typing stays hidden.", flush=True)
    with tempfile.TemporaryDirectory(prefix="pc2-", dir="/tmp") as tmp:
        ssh = ["ssh", "-S", f"{tmp}/ssh", "-o", "ConnectTimeout=6",
               "-o", "ServerAliveInterval=10", "-o", "StrictHostKeyChecking=ask",
               "-o", "ClearAllForwardings=yes", "-o", "ForwardAgent=no", "-o", "ForwardX11=no"]
        ssh.extend(["-o", "NumberOfPasswordPrompts=1"])
        if unit:
            ssh.extend(["-o", "HostKeyAlias=viam-unitree-" + unit + ("-pc3" if dock else "")])
        if identity:
            ssh.extend(["-i", str(identity.expanduser()), "-o", "IdentitiesOnly=yes"])
        target = f"unitree@{host}"
        result = subprocess.run(ssh + ["-M", "-fN", "-o", "ControlPersist=300", target])
        if result.returncode:
            raise SystemExit(f"Cannot sign in. Check the {target_name} port, SSH host key and unitree login.")
        try:
            def remote(command, data=None, interactive=False, check=True):
                flags = ["-t"] if interactive else ["-T"]
                # Do not reconnect to a different robot if the cable moves during setup.
                result = subprocess.run(
                    ssh + ["-o", "ProxyCommand=false", *flags, target, command],
                    input=data if interactive else data or b"",
                    stdout=None if interactive else subprocess.PIPE,
                )
                if check and result.returncode:
                    raise SystemExit(f"{target_name} command failed. Run the installer with --check for the current state.")
                return result.stdout
            yield remote
        finally:
            subprocess.run(ssh + ["-O", "exit", target], capture_output=True)


def agent():
    cache = Path.home() / ".cache" / "viam-h2" / URL.split("/")[-1]
    if cache.is_file():
        cached = cache.read_bytes()
        if hashlib.sha256(cached).hexdigest() == pc2.SHA256:
            return cached
    print(f"Downloading Viam Agent {pc2.VERSION} on this computer…", flush=True)
    result = subprocess.run(["curl", "-fsSL", "--proto", "=https", "--max-time", "120", URL],
                            stdout=subprocess.PIPE)
    pc2.require(result.returncode == 0 and hashlib.sha256(result.stdout).hexdigest() == pc2.SHA256,
                "Could not verify the agent download. Check this computer’s internet connection.")
    cache.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=cache.parent, delete=False) as f:
        f.write(result.stdout)
    Path(f.name).replace(cache)
    return result.stdout


def choose(info, args):
    if args.stage:
        return "stage"
    if args.config:
        return "wired"
    mode = MODES.get(args.mode) or ("phone" if args.fragment else None)
    if not mode:
        options = {}
        if info["state"] == "new":
            options["stage"] = "Install only     Keep Viam stopped and unlinked"
        if info["phone"] and not getattr(args, "dock", False):
            options["phone"] = "Viam app         Set up over Bluetooth with a fragment ID"
        if info["hotspot"] and not getattr(args, "dock", False):
            options["hotspot"] = "Wi-Fi setup      Use a browser without Bluetooth"
        if args.profile["INSTALLER"] != "a2w" or getattr(args, "unit", None):
            options["wired"] = "Machine file     Connect using viam.json"
        elif not options:
            raise SystemExit("Use --unit with the robot label to connect a demo machine file.")
        print()
        for index, (key, label) in enumerate(options.items(), 1):
            preferred = " (profile)" if key == MODES.get(args.profile.get("MODE")) else ""
            print(f"  {index}   {label}{preferred}")
        choice = input("\nChoose a number or press Return to exit   ").strip()
        if not choice:
            return None
        if choice not in {str(i) for i in range(1, len(options) + 1)}:
            raise SystemExit("Choose one of the displayed numbers. No changes made.")
        mode = list(options)[int(choice) - 1]
        if mode == "stage":
            return mode
        if mode == "wired":
            paths = shlex.split(input("Drag viam.json here and press Return   ").strip())
            pc2.require(len(paths) == 1, "Choose one file.")
            args.config = Path(paths[0])
            return mode
    args.fragment = args.fragment or args.profile.get("FRAGMENT_ID")
    if mode == "hotspot":
        pc2.require(info["hotspot"], "Wi-Fi setup needs a managed adapter with AP support on PC2.")
        print("Viam will switch Wi-Fi to a setup hotspot and can change Ethernet autoconnect.")
        if input("Start the hotspot now? [y/N] ").lower().strip() in ("y", "yes"):
            return mode
        raise SystemExit("No changes made.")
    pc2.require(info["phone"], "Phone setup needs one managed Wi-Fi radio and Bluetooth on PC2.")
    if not args.fragment:
        try:
            args.fragment = uuid.UUID(input("Product fragment ID from Viam → Fleet → Fragments   ").strip())
        except ValueError:
            raise SystemExit("Enter a valid fragment ID from Viam. No changes made.")
    print("Viam can disconnect Wi-Fi, change Ethernet autoconnect and restart Bluetooth.")
    print("Anyone nearby could claim an unlinked robot. Setup can reappear when offline.")
    if input("Start phone setup now? [y/N] ").lower().strip() in ("y", "yes"):
        return "phone"
    raise SystemExit("No changes made.")


def setup(remote, host, args):
    endpoint = host.split("%")[0]
    dock = getattr(args, "dock", False)
    product = "a2w-dock" if dock else args.profile["INSTALLER"]
    computer = "PC3" if dock else "PC2"
    name = pc2.NAMES[product]
    script = shlex.join(["/usr/bin/python3", "-I", "-c", Path(pc2.__file__).read_text(), endpoint, product])
    info = json.loads(remote(script))
    radios = ", ".join(f"{device} ({status})" for device, status in info["wifi"].items())
    print(f"\n{name}  ·  {'Jetson Orin NX' if dock else 'Intel i7'}  ·  {computer}")
    print("Wi-Fi       ", radios or "No adapter detected")
    print("Bluetooth   ", info["bluetooth"])
    if dock:
        print("Body link   ", info.get("body_link", "PC2 connection unconfirmed."))
    status = {"new": "Not installed", "staged": f"Agent {pc2.VERSION} installed · waiting for setup"}
    print("Viam        ", status.get(info["state"], f"{info['state']} · {info['service']}"))
    if not info["route"]:
        print(f"Internet     No default route. {computer} needs internet to go Live.")
    if not dock and info["state"] in ("new", "staged"):
        print("Viam app    ", "Radios detected" if info["phone"] else "Needs managed Wi-Fi and Bluetooth")
        if info["hotspot"]:
            print("Wi-Fi setup  Available in a browser")
    if info.get("name"):
        print("App name    ", info["name"])
    generic = not dock and info.get("hostname") == "unitree-a2-pc2"
    admin = f"sudo -p '{computer} administrator password: ' " + script + " "
    if generic:
        print("This PC2 reports A2. Check the physical label for the wheeled A2-W variant.")
    if args.check:
        return
    role = {"pc2_subpart": True} if getattr(args, "pc2_subpart", False) else {}
    if getattr(args, "verify", None):
        data = machine_file(args.verify)
        part = validate_demo(data)
        options = shlex.join(["verify", "", part, *args.labels])
        remote(admin + options, interactive=True)
        asyncio.run(asyncio.wait_for(confirm_in_viam(data, args.unit, True, **role), timeout=45))
        return
    if info["state"] not in ("new", "staged"):
        if not (args.stage or args.config or args.fragment or args.mode):
            print("Existing setup left in place.")
            return
        raise SystemExit("Stopped to protect the existing setup. No Viam files were replaced.")
    mode = choose(info, args)
    if not mode:
        print("No changes made.")
        return
    if mode == "stage" and info["state"] == "staged":
        print("Already staged. No changes needed.")
        return
    if (generic or dock) and input("Is the connected robot an A2-W with wheels? [y/N] ").strip().lower() not in ("y", "yes"):
        raise SystemExit("Cancelled. No changes made.")
    payload = {}
    if mode == "wired":
        if product == "a2w" and not getattr(args, "unit", None):
            raise SystemExit("Use --unit with the asset label to link this A2-W.")
        data = machine_file(args.config)
        pc2.validate_config(data)
        if getattr(args, "unit", None):
            validate_demo(data)
            asyncio.run(asyncio.wait_for(confirm_in_viam(data, args.unit, False, **role), timeout=30))
        payload["machine"] = data
        print("This starts the selected machine and its configured software. Use an empty machine for a new robot.")
        if input(f"Connect this {name} to that machine? [y/N] ").strip().lower() not in ("y", "yes"):
            raise SystemExit("No changes made.")
    if info["state"] == "new":
        payload["agent"] = get_agent("aarch64") if dock else agent()
    upload = remote(f"mktemp -d /tmp/{product}.XXXXXXXXXX").decode().strip()
    pc2.require(re.fullmatch(r"/tmp/" + product + r"\.[a-zA-Z0-9]{10}", upload), "Could not prepare the transfer.")
    try:
        print(f"Preparing Viam on {computer}…", flush=True)
        for filename, data in payload.items():
            remote(f"umask 077 && cat > {upload}/{filename}", data)
        options = shlex.join([mode, upload, str(args.fragment or ""), *args.labels])
        remote(admin + options, interactive=True)
    finally:
        remote(f"rm -f {upload}/agent {upload}/machine && rmdir {upload}", check=False)


def run_profile(remote, host, args, product=None):
    if product is None:
        hostname = remote("hostname").decode().strip().lower()
        product = pc2.HOSTS.get(hostname)
        pc2.require(product, "Unrecognized PC2. Check the robot label and its development Ethernet port.")
        args.profile = load_profile(PRODUCTS / (product + ".conf"), product)
        pc2.require(args.profile.get("TARGET") != "dock", "Use the A2-W dock launcher for this profile.")
        args.labels = labels(args.profile)
    setup(remote, host, args)


def labels(profile):
    return [profile[key] for key in ("MANUFACTURER", "MODEL", "HOTSPOT_PREFIX")]


def main(product="h2"):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--profile", type=Path, help="Unitree product profile")
    parser.add_argument("--host", help="wired IP address of the selected computer")
    parser.add_argument("--unit", help="asset label for SSH and Viam, e.g. a2w-demo-01")
    parser.add_argument("--identity", type=Path, help="SSH identity file")
    if product == "a2w":
        parser.add_argument("--dock", action="store_true", help="use the Jetson dock (PC3) instead of Intel PC2")
        parser.add_argument("--pc2-subpart", action="store_true",
                            help="use the existing <unit>-pc2 sub-part on Intel PC2 with --link or --verify")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--check", "--dry-run", action="store_true", help="check the device without making changes")
    action.add_argument("--stage", action="store_true", help="install and wait for setup without changing networking")
    cable_help = "ping PC2 without signing in"
    if product == "a2w":
        cable_help += ", or use --dock to ping PC3"
    action.add_argument("--cable-only", action="store_true", help=cable_help)
    action.add_argument("--verify", type=Path, metavar="FILE", help="verify the installed part and live Viam status")
    action.add_argument("--link", type=Path, metavar="FILE", help="link a demo using --unit and its Viam credentials")
    action.add_argument("--config", type=Path, metavar="FILE", help="connect using an existing viam.json")
    action.add_argument("--write-defaults", type=Path, metavar="FILE", help="save local defaults without connecting")
    parser.add_argument("--mode", choices=MODES, help="select wireless setup instead of showing the menu")
    parser.add_argument("--fragment", type=uuid.UUID, metavar="ID", help="override the saved fragment (defaults to app)")
    args = parser.parse_args()
    custom_profile = args.profile and product and args.profile.resolve() != PRODUCTS / (product + ".conf")
    if product is None:
        if not (args.check or args.stage) or args.profile or not args.host:
            parser.error("Use the root installer for automatic PC2 detection.")
    else:
        args.profile = load_profile(args.profile or PRODUCTS / (product + ".conf"), product)
        args.labels = labels(args.profile)
        if args.profile.get("TARGET") == "dock":
            args.dock = True
    if product == "a2w" and args.pc2_subpart and (args.dock or not (args.link or args.verify)):
        parser.error("--pc2-subpart needs Intel PC2, --unit and either --link or --verify.")
    if product == "a2w" and args.dock:
        if args.host not in (None, DOCK, "unitree@" + DOCK):
            parser.error(f"--dock only supports {DOCK}.")
        if args.mode or args.fragment or args.write_defaults:
            parser.error("The dock supports staging and machine files only. Network settings are preserved.")
        if not args.cable_only and not args.unit:
            if sys.stdin.isatty():
                args.unit = input("A2-W asset label (e.g. a2w-demo-01)   ").strip()
            if not args.unit:
                parser.error("Use --unit with the A2-W asset label for PC3.")
    if args.unit is not None and not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", args.unit):
        parser.error("Use a short lowercase unit name with letters, digits and hyphens.")
    if (args.verify or args.link) and not args.unit:
        parser.error("--link and --verify require --unit to match the Viam machine name.")
    if product == "a2w" and args.config and not args.unit:
        parser.error("Link an A2-W with --unit and its own machine file.")
    if args.link:
        args.config = args.link
    if (args.check or args.stage or args.config or args.cable_only or args.verify) and (args.mode or args.fragment):
        parser.error("--mode and --fragment are only for wireless setup or --write-defaults")
    if args.write_defaults:
        mode = args.mode or ("app" if args.fragment else args.profile["MODE"])
        fragment = str(args.fragment or args.profile.get("FRAGMENT_ID") or "")
        settings = pc2.settings_for(None, fragment, mode == "app", *args.labels)
        try:
            pc2.write(args.write_defaults.expanduser(), (json.dumps(settings, indent=2) + "\n").encode())
        except FileExistsError:
            raise SystemExit("Choose a new file for --write-defaults. Nothing was replaced.")
        return

    def ping(host, label):
        wait = "1500" if sys.platform == "darwin" else "2"
        result = subprocess.run(["ping", "-n", "-c", "3", "-W", wait, host],
                                capture_output=True, timeout=10)
        pc2.require(result.returncode == 0, f"No {label} reply. Check power and the Ethernet cable.")
        check = "--dock --check" if host == DOCK else "--check"
        print(f"{label} address {host} replied. Use {check} to verify the computer before installation.")

    if product == "a2w" and (args.dock or (args.cable_only and args.host in (DOCK, "unitree@" + DOCK))):
        from products.unitree.ethernet import wired_dock
        with wired_dock() as host:
            if args.cable_only:
                return ping(host, "A2-W dock")
            with connection(host, args.unit, args.identity, dock=True) as remote:
                return setup(remote, host, args)

    def dispatch(host):
        if args.cable_only:
            return ping(host, "PC2")
        options = (args.unit, args.identity) if args.unit or args.identity else ()
        with connection(host, *options) as remote:
            run_profile(remote, host, args, product)

    if product != "h2" or args.cable_only:
        from products.unitree.ethernet import wired_pc2
        requested = args.host or (args.profile["ROBOT_HOST"] if custom_profile else None)
        with wired_pc2(requested) as host:
            dispatch(host)
    else:
        host = args.host or discover(args.profile["ROBOT_HOST"].split("@")[1])
        dispatch(host[8:] if host.startswith("unitree@") else host)


def cli(product):
    try:
        main(product)
    except (KeyboardInterrupt, EOFError):
        sys.exit("Cancelled. Run --check to see the current state.")
    except (OSError, ValueError, asyncio.TimeoutError, subprocess.SubprocessError) as error:
        sys.exit(f"Could not complete setup ({type(error).__name__}). Check the file path and Ethernet connection.")


if __name__ == "__main__":
    cli(None)
