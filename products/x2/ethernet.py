"""Find the direct X2 cable without sending traffic or changing an address."""
import ipaddress
import json
from pathlib import Path
import re
import subprocess
import sys

if __package__:
    from .profile_config import WIRED
else:
    from profile_config import WIRED


def output(*args):
    result = subprocess.run(args, capture_output=True, text=True, timeout=6)
    return result.stdout if not result.returncode else ""


def mac_links():
    ports = output("networksetup", "-listallhardwareports")
    for label, dev in re.findall(r"Hardware Port: (.+)\nDevice: (\w+)", ports):
        if not re.search(r"ethernet|\blan\b|base-t", label, re.I):
            continue
        info = output("ifconfig", dev)
        if "status: active" not in info:
            continue
        for ip, mask in re.findall(r"inet ([0-9.]+) netmask (0x[0-9a-fA-F]+)", info):
            yield dev, ipaddress.IPv4Interface(f"{ip}/{ipaddress.IPv4Address(int(mask, 16))}")


def linux_links():
    for row in json.loads(output("ip", "-j", "-4", "addr", "show", "up") or "[]"):
        dev = row["ifname"]
        node = Path("/sys/class/net") / dev
        if (row.get("link_type") != "ether" or not (node / "device").exists()
                or (node / "wireless").exists() or (node / "phy80211").exists()):
            continue
        for addr in row["addr_info"]:
            yield dev, ipaddress.IPv4Interface(f"{addr['local']}/{addr['prefixlen']}")


def direct(dev, ip):
    if sys.platform == "darwin":
        route = output("route", "-n", "get", ip)
        return (re.search(r"^\s*interface: " + re.escape(dev) + r"\s*$", route, re.M)
                and "GATEWAY" not in route)
    routes = json.loads(output("ip", "-j", "-4", "route", "get", ip) or "[]")
    return routes and routes[0].get("dev") == dev and "gateway" not in routes[0]


def matching_links(ips):
    links = mac_links() if sys.platform == "darwin" else linux_links()
    return {(dev, ip) for dev, addr in links for ip in ips if addr.network.prefixlen == 24
            and ipaddress.ip_address(ip) in addr.network and str(addr.ip) != ip and direct(dev, ip)}


def cable(requested=None):
    if requested and requested.startswith("agi@"):
        requested = requested[4:]
    if requested and requested not in WIRED:
        raise SystemExit("Only the two wired X2 PC2 addresses are supported.")
    choices = matching_links([requested] if requested else WIRED)
    if not choices:
        raise SystemExit("No direct X2 cable found. Check Ethernet. For the SDK port, set only the "
                         "wired adapter to 10.0.1.2/24 with no gateway.")
    if len(choices) != 1:
        raise SystemExit("Several X2 links found. Keep one development cable connected or use --host.")
    return choices.pop()
