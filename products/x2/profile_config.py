"""Shared X2 profile and verified Linux downloads."""
import hashlib
from pathlib import Path
import re
import subprocess
import uuid

VERSION = "1.3.1"
SHA256 = {
    "aarch64": "607e8ed29928946ea4672a477f76250326e835b2ae263576df50c2e8c0b40306",
    "x86_64": "b4c4ab106a045b802ec5ca722b78e71acfd1980e410ac18dc33befa4548e0122",
}
PROFILE = Path(__file__).resolve().parents[1] / "x2.conf"
WIRED = {"10.0.1.41": "develop0", "10.0.200.41": "ssh0"}


def read_profile(path):
    fields = {}
    for raw in Path(path).read_text().splitlines():
        line = raw.partition("#")[0].strip()
        if not line:
            continue
        key, sep, value = line.partition("=")
        key = key.strip()
        if not sep or key in fields:
            raise SystemExit("Invalid or duplicate setting in the X2 profile.")
        fields[key] = value.strip().strip('"')
    fixed = dict(INSTALLER="x2", MANUFACTURER="AgiBot", MODEL="AgiBot X2")
    if (set(fields) != set(fixed) | {"ROBOT_HOST", "MODE", "HOTSPOT_PREFIX", "FRAGMENT_ID"}
            or any(fields.get(k) != v for k, v in fixed.items())
            or fields["ROBOT_HOST"] not in {"agi@" + ip for ip in WIRED}
            or fields["MODE"] not in ("portal", "app")
            or not re.fullmatch(r"[a-zA-Z0-9-]{1,20}", fields["HOTSPOT_PREFIX"])):
        raise SystemExit("Check products/x2.conf. Only X2 development Ethernet addresses are allowed.")
    if fields["FRAGMENT_ID"]:
        try:
            fields["FRAGMENT_ID"] = str(uuid.UUID(fields["FRAGMENT_ID"]))
        except ValueError:
            raise SystemExit("Check FRAGMENT_ID in the X2 profile.")
    return fields


def get_agent(arch):
    if arch not in SHA256:
        raise SystemExit("Choose an ARM64 or x86-64 Linux computer.")
    url = f"https://storage.googleapis.com/packages.viam.com/apps/viam-agent/viam-agent-v{VERSION}-{arch}"
    print(f"Downloading Viam Agent {VERSION} for {arch}…", flush=True)
    proc = subprocess.run(["curl", "--disable", "-fsSL", "--proto", "=https", "--max-time", "120", url],
                          stdout=subprocess.PIPE)
    if proc.returncode or hashlib.sha256(proc.stdout).hexdigest() != SHA256[arch]:
        raise SystemExit("Cannot verify the Viam Agent download. Check this computer’s internet access.")
    return proc.stdout
