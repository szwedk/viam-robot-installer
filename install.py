#!/usr/bin/env python3
"""Choose a robot and run its own installer."""

import os
from pathlib import Path
import subprocess
import sys

from products.unitree.pc2 import ADDRESSES
from products.x2.ethernet import matching_links
from products.x2.profile_config import WIRED

ROOT = Path(__file__).resolve().parent
PRODUCTS = ROOT / "products"
MODELS = {"h2": "Unitree H2", "x2": "AgiBot X2", "a2w": "Unitree A2-W"}


def choose():
    print("\nViam Robot Installer\n")
    for n, label in enumerate(MODELS.values(), 1):
        print(f"  {n}   {label}")
    number = input("\nChoose a robot or press Return to exit   ").strip()
    if not number:
        raise SystemExit(0)
    if number not in [str(i) for i in range(1, len(MODELS) + 1)]:
        raise SystemExit("Choose one of the displayed robots.")
    return list(MODELS)[int(number) - 1]


def choose_dock():
    print("\n  1   Intel PC2 in the body\n  2   A2-W Jetson PC3 in the top dock")
    choice = input("\nChoose the computer to use or press Return to exit   ").strip()
    if not choice:
        raise SystemExit(0)
    if choice not in ("1", "2"):
        raise SystemExit("Choose 1 or 2.")
    return choice == "2"


def automatic(check):
    action = "--check" if check else "--stage"
    targets = {**dict.fromkeys(ADDRESSES, "unitree"), **dict.fromkeys(WIRED, "x2")}
    matches = matching_links(targets)
    if len(matches) > 1:
        raise SystemExit("Several robot cables detected. Connect one robot at a time.")
    if not matches:
        print("Select a robot to check its Ethernet connection.")
        model = choose()
        if model == "a2w" and choose_dock():
            return ["a2w", "--dock", action]
        return [model, action]
    dev, ip = next(iter(matches))
    model = targets[ip]
    # The subnet alone identifies neither the robot nor its intended main computer.
    if ip == "192.168.123.162" and sys.stdin.isatty() and choose_dock():
        return ["a2w", "--dock", action]
    print(f"Checking {MODELS.get(model, 'Unitree PC2')} on {dev} at {ip}.", flush=True)
    return [model, "--host", ip, action]


def command(argv):
    args = list(argv)
    profile = None
    if args in (["--auto-stage"], ["--auto-check"]):
        args = automatic(args[0] == "--auto-check")
        if args[0] == "unitree":
            # H2 and A2-W share both PC2 addresses. Identify the host after SSH.
            return [sys.executable, str(PRODUCTS / "unitree" / "install.py"), *args[1:]]
    if args and args[0] in ("-h", "--help"):
        print("Usage: ./install.py [h2 | x2 | a2w] [--check | --stage]\n"
              "       ./install.py --auto-check | --auto-stage\n"
              "       ./install.py a2w --dock --unit LABEL --check\n"
              "       ./install.py x2 --companion --help\n"
              "       ./install-over-cable.sh --config products/<model>.conf [options]\n"
              "Run without arguments for a menu. Use <model> --help for its options.")
        return
    if args and args[0] == "--profile":
        if len(args) < 2:
            raise SystemExit("Choose a profile from products/.")
        profile = Path(args[1]).resolve()
        args = args[2:]
        installers = [s.partition("=")[2].partition("#")[0].strip() for s in
                      profile.read_text().splitlines() if s.strip().startswith("INSTALLER=")]
        if len(installers) != 1 or installers[0] not in MODELS:
            raise SystemExit("Unknown robot profile. Select a profile in products/.")
        model = installers[0]
    elif args and args[0] in MODELS:
        model = args.pop(0)
    elif not args:
        model = choose()
    elif args[0] in ("--check", "--stage", "--host", "--config", "--fragment"):
        # Preserve the original standalone H2 command line.
        model = "h2"
    else:
        raise SystemExit("Choose h2, x2 or a2w. Run ./install.py --help for examples.")
    script = "install.py"
    if model == "a2w" and not profile and not args and sys.stdin.isatty() and choose_dock():
        args.append("--dock")
    if model == "x2" and args and args[0] == "--companion":
        script = "companion.py"
        args.pop(0)
    if any(a.split("=")[0] == "--profile" for a in args):
        raise SystemExit("Choose one robot profile.")
    return [sys.executable, str(PRODUCTS / model / script),
            "--profile", str(profile or PRODUCTS / (model + ".conf")), *args]


if __name__ == "__main__":
    try:
        cmd = command(sys.argv[1:])
        if cmd:
            os.execv(cmd[0], cmd)
    except (KeyboardInterrupt, EOFError):
        sys.exit("\nCancelled.")
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"Cannot open the installer or profile. {error}")
