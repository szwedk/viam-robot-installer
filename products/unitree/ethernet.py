"""Choose a direct Unitree PC2 cable, optionally borrowing a self-assigned Mac link."""

from contextlib import contextmanager
import re
import subprocess
import sys
import time

from products.x2.ethernet import direct, mac_links, matching_links, output

PC2 = ("192.168.123.162", "192.168.124.162")
DOCK = "192.168.123.164"
NO_CABLE = ("Power off before changing round connectors. Check the PC2 cable. Set only the wired adapter to 192.168.123.99/24 "
            "or 192.168.124.99/24 with no gateway, then retry.")


def _service(dev):
    order = output("networksetup", "-listnetworkserviceorder")
    names = re.findall(r"^\(\d+\) (.+)\n\(Hardware Port: .+, Device: "
                       + re.escape(dev) + r"\)$", order, re.M)
    return names[0] if len(names) == 1 else None


def _configuration(service):
    info = output("networksetup", "-getinfo", service).splitlines()
    fields = dict(line.split(":", 1) for line in info if ":" in line)
    return info[0] if info else "", {key: value.strip() for key, value in fields.items()}


def _candidate():
    links = list(mac_links())
    if len(links) != 1 or not links[0][1].ip.is_link_local:
        return None
    dev, address = links[0]
    service = _service(dev)
    if service:
        mode, fields = _configuration(service)
        if (mode == "DHCP Configuration" and fields.get("Client ID") == ""
                and fields.get("IP address") == str(address.ip) and fields.get("Router") == "(null)"):
            return dev, service
    return None


def _temporary(dev, service, addresses):
    if _service(dev) != service:
        return False
    mode, fields = _configuration(service)
    return (mode == "Manual Configuration" and fields.get("IP address") in addresses
            and fields.get("Subnet mask") == "255.255.255.0" and fields.get("Router") == "(null)")


def _responds(dev, host):
    for _ in range(12):
        if direct(dev, host):
            reply = subprocess.run(["ping", "-b", dev, "-n", "-c", "2", "-t", "3", host],
                                   capture_output=True, timeout=5)
            return reply.returncode == 0
        time.sleep(0.25)
    return False


def wired_pc2(requested=None):
    """Only the Intel developer computer can be an installation target."""
    if requested is not None:
        if requested.startswith("unitree@"):
            requested = requested.split("@", 1)[1]
        if requested not in PC2:
            raise SystemExit("Use the wired PC2 address 192.168.123.162 or 192.168.124.162.")
    return _wired((requested,) if requested else PC2, "PC2")


def wired_dock():
    """Direct Ethernet for the optional A2-W dock connectivity check."""
    return _wired((DOCK,), "A2-W dock")


@contextmanager
def _wired(hosts, label):
    matches = matching_links(hosts)
    if len(matches) > 1:
        raise SystemExit(f"Several {label} links found. Connect one robot at a time or use --host.")
    if matches:
        yield matches.pop()[1]
        return

    cable = _candidate() if sys.platform == "darwin" and sys.stdin.isatty() else None
    if not cable:
        if hosts == (DOCK,):
            raise SystemExit("No direct A2-W dock link. With power off, connect dock port 4. "
                             "Power on and use 192.168.123.99/24 on Ethernet with no gateway.")
        raise SystemExit(NO_CABLE)
    dev, service = cable
    addresses = [host.rsplit(".", 1)[0] + ".99" for host in hosts]
    print(f"{service} ({dev}) has a self-assigned address. Checking {label}.")
    prompt = f"Temporarily use {' then '.join(addresses)} on {service} and restore DHCP afterward? [y/N] "
    if input(prompt).strip().lower() not in ("yes", "y"):
        raise SystemExit("Ethernet left unchanged.")
    if _candidate() != cable:
        raise SystemExit("Ethernet changed. Check the cable and retry.")

    attempted = []
    try:
        for host, address in zip(hosts, addresses):
            if attempted and not _temporary(dev, service, attempted):
                raise SystemExit("Ethernet changed during setup.")
            attempted.append(address)
            subprocess.run(["networksetup", "-setmanual", service, address, "255.255.255.0", ""],
                           check=True, timeout=10)
            if not _temporary(dev, service, [address]):
                raise SystemExit(f"Could not set {service} to {address}.")
            attempted = [address]
            if _responds(dev, host) and _temporary(dev, service, attempted) and direct(dev, host):
                yield host
                return
        raise SystemExit(f"{label} did not reply. Power off before changing round connectors.")
    finally:
        if _temporary(dev, service, attempted):
            subprocess.run(["networksetup", "-setdhcp", service], check=True, timeout=10)
            if _configuration(service)[0] != "DHCP Configuration":
                raise SystemExit(f"Check {service}. Could not confirm DHCP was restored.")
            print(f"Restored DHCP on {service}.")
        else:
            print(f"{service} settings changed. Check DHCP manually.", file=sys.stderr)
