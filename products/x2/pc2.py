"""Verify PC2 and manage Viam in the X2 development account."""

import hashlib
import fcntl
import json
import os
from pathlib import Path
import platform
import re
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import uuid


UNIT = "viam-x2.service"
SERVICE = """[Unit]
Description=Viam Agent for X2 PC2

[Service]
UMask=0077
ExecStart=/usr/bin/agirun /usr/bin/env HOME=%h/.viam-x2 VIAM_HOME=%h/.viam-x2/.viam %h/.viam-x2/viam-agent --config %h/.viam-x2/viam.json --defaults %h/.viam-x2/defaults.json --viam-dir %h/.viam-x2/runtime
Restart=always
RestartSec=15
TimeoutStopSec=30

[Install]
WantedBy=default.target
"""


def text(path):
    try:
        return Path(path).read_text(errors="ignore").strip()
    except OSError:
        return ""


def check_board(endpoint):
    # A matching subnet or a Jetson alone cannot identify an X2 development computer.
    required = {"10.0.1.41": "develop0", "10.0.200.41": "ssh0"}
    if endpoint not in required or os.geteuid() == 0 or platform.machine() != "aarch64":
        raise SystemExit("Expected the unprivileged X2 ARM64 development account.")
    local = os.environ.get("SSH_CONNECTION", "").split()
    if len(local) != 4 or local[2] != endpoint:
        raise SystemExit("Could not verify the receiving SSH address.")
    interfaces = json.loads(subprocess.check_output(["ip", "-j", "-4", "addr", "show"], timeout=8))
    if not any(row["ifname"].partition("@")[0] == required[endpoint]
               and any(addr["local"] == endpoint for addr in row["addr_info"]) for row in interfaces):
        raise SystemExit("The connection did not reach an X2 PC2 development port.")
    info = tuple(text("/agibot/data/info/" + key).casefold() for key in ("series", "sku", "soc_index"))
    firmware = text("/agibot/software/firmware_version")
    image = "\n".join(text(f) for f in ("/etc/os-release", "/etc/agibot/version",
                                       "/agibot/data/info/version", "/etc/issue"))
    if any(info):
        if info != ("x2", "x2 ultra", "1"):
            raise SystemExit("Expected an X2 Ultra development computer. No files copied.")
    else:
        # Older images only expose the model in release text or a serial prefix.
        x2 = any(text(f).upper().startswith("X2") for f in ("/agibot/data/info/sn", "/etc/agibot/sn"))
        if not x2 and not re.search(r"\b(?:agibot[ -]?)?x2(?:\b|[-_])", image, re.I):
            raise SystemExit("Could not confirm the X2 model on PC2. No files copied.")
    if any(soc != "1" for soc in re.findall(r"soc(\d+)", firmware + "\n" + image, re.I)):
        raise SystemExit("This is not the development computer.")
    match = re.search(r"soc1-v(\d+\.\d+\.\d+)", firmware or image, re.I)
    return match.group(1) if match else None


def environment(firmware):
    sandbox = firmware and firmware.startswith(("1.0.", "1.1.")) and Path("/usr/bin/agirun").is_file()
    # A container started later must not hide an existing account-level install.
    if os.path.lexists(Path.home() / ".config/systemd/user" / UNIT):
        return "sandbox" if sandbox else None
    if shutil.which("podman"):
        result = subprocess.run(["podman", "inspect", "--type", "container", "--format",
                                 "{{.State.Running}}", "aimdk-dev"], capture_output=True,
                                text=True, timeout=12)
        if result.returncode == 0 and result.stdout.strip() == "true":
            return "aimdk-dev"
    if sandbox:
        return "sandbox"
    return None


def existing_system():
    return any(os.path.lexists(p) for p in ("/etc/viam.json", "/etc/viam-defaults.json",
                                           "/etc/viam-agent.json", "/opt/viam",
                                           "/etc/systemd/system/viam-agent.service"))


def installed(folder, checksum):
    if existing_system():
        return "existing"
    unit = folder.parent / ".config/systemd/user" / UNIT
    if not os.path.lexists(folder):
        return "existing" if os.path.lexists(unit) else "new"
    if folder.is_symlink() or not folder.is_dir() or folder.stat().st_uid != os.geteuid():
        return "existing"
    binary = folder / "viam-agent"
    if (folder.stat().st_mode & 0o077 or binary.is_symlink() or not binary.is_file()
            or not os.access(binary, os.X_OK) or binary.stat().st_size > 100_000_000
            or hashlib.sha256(binary.read_bytes()).hexdigest() != checksum):
        return "existing"
    config = folder / "viam.json"
    if os.path.lexists(config) or os.path.lexists(unit):
        if (unit.is_symlink() or not unit.is_file() or text(unit) != SERVICE.strip()
                or config.is_symlink() or not config.is_file() or config.stat().st_mode & 0o077
                or config.stat().st_uid != os.geteuid() or config.stat().st_size > 1_048_576):
            return "existing"
        validate_machine(config.read_bytes())
        return "linked"
    return "staged" if set(folder.iterdir()) == {binary} else "existing"


def stage(folder, data, checksum):
    if hashlib.sha256(data).hexdigest() != checksum:
        raise SystemExit("Transfer failed checksum verification. Nothing installed.")
    if installed(folder, checksum) != "new":
        raise SystemExit("An existing setup was detected. Nothing replaced.")
    os.umask(0o077)
    folder.mkdir(mode=0o700)
    binary = folder / "viam-agent"
    try:
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            pending = Path(tmp) / "viam-agent"
            pending.write_bytes(data)
            pending.chmod(0o700)
            if hashlib.sha256(pending.read_bytes()).hexdigest() != checksum:
                raise SystemExit("Could not verify the staged agent.")
            version = json.loads(subprocess.check_output([str(pending), "--version"], timeout=15))
            os.link(pending, binary)
        return version["version"]
    except BaseException:
        if not any(folder.iterdir()):
            folder.rmdir()
        raise


def validate_machine(data, persistent=False):
    try:
        config = json.loads(data)
        cloud = config["cloud"]
        fields = [cloud["id"], cloud["app_address"]]
        if "api_key" in cloud:
            fields.extend([cloud["api_key"]["id"], cloud["api_key"]["key"]])
        else:
            fields.append(cloud["secret"])
        if all(isinstance(v, str) and v.strip() for v in fields):
            if persistent and (set(config) != {"cloud"} or cloud["app_address"].rstrip("/")
                               not in ("https://app.viam.com", "https://app.viam.com:443")
                               or str(uuid.UUID(cloud["id"])) != cloud["id"]):
                raise ValueError
            return cloud["id"]
    except (TypeError, KeyError, ValueError):
        pass
    raise SystemExit("Choose a valid machine credentials file downloaded from Viam.")


def user_service(*args):
    return subprocess.check_output(["systemctl", "--user", *args], text=True, timeout=40).strip()


def active():
    return (user_service("show", UNIT, "-p", "ActiveState", "--value") == "active"
            and user_service("show", UNIT, "-p", "UnitFileState", "--value") == "enabled")


def link(folder, data, checksum):
    validate_machine(data, persistent=True)
    if subprocess.check_output(["loginctl", "show-user", str(os.geteuid()), "-p", "Linger", "--value"],
                               text=True, timeout=10).strip() != "yes":
        raise SystemExit("PC2 user services do not persist after logout. Use --run instead.")
    unit = folder.parent / ".config/systemd/user" / UNIT
    config = folder / "viam.json"
    with (folder / "viam-agent").open("rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if (installed(folder, checksum) != "staged"
                or user_service("show", UNIT, "-p", "LoadState", "--value") != "not-found"):
            raise SystemExit("PC2 already has a Viam setup. Nothing replaced.")
        os.umask(0o077)
        if unit.parent.resolve() != unit.parent:
            raise SystemExit("Unexpected user service path. Nothing installed.")
        unit.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            pending = Path(tmp) / "viam.json"
            pending.write_bytes(data)
            os.link(pending, config)
            try:
                with unit.open("x") as output:
                    output.write(SERVICE)
            except BaseException:
                config.unlink()
                raise
        try:
            user_service("daemon-reload")
            user_service("enable", "--now", UNIT)
            if not active():
                raise SystemExit("PC2 did not start the Viam service.")
        except BaseException:
            try:
                user_service("disable", "--now", UNIT)
            finally:
                config.unlink(missing_ok=True)
                unit.unlink(missing_ok=True)
                user_service("daemon-reload")
            raise
    return {"active": True}


def session(folder):
    """Keep the agent tied to the caller's SSH session, including on disconnect."""
    size = int.from_bytes(sys.stdin.buffer.read(4), "big")
    if not 0 < size <= 1_048_576:
        raise SystemExit("Invalid machine file size.")
    data = sys.stdin.buffer.read(size)
    validate_machine(data)
    with (folder / "viam-agent").open("rb") as lock, tempfile.TemporaryDirectory(dir=folder) as tmp:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("Another X2 session is already running.")
        config = Path(tmp) / "viam.json"
        config.write_bytes(data)
        config.chmod(0o600)
        process = subprocess.Popen([str(folder / "viam-agent"), "--config", str(config),
                                    "--viam-dir", str(Path(tmp) / "runtime"),
                                    "--defaults", str(Path(tmp) / "defaults.json")],
                                   env={**os.environ, "HOME": tmp, "VIAM_HOME": str(Path(tmp) / ".viam")},
                                   cwd=tmp, stdin=subprocess.DEVNULL, start_new_session=True)
        try:
            while process.poll() is None:
                if select.select([sys.stdin], [], [], 1)[0]:
                    break
        finally:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGTERM)
                try:
                    process.wait(timeout=12)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()
        if process.returncode not in (0, -signal.SIGTERM):
            raise SystemExit("Agent stopped unexpectedly.")


def inside(action, checksum, owner):
    # A rootless Podman container may map its UID 0 to the unprivileged SSH user.
    mapping = text("/proc/self/uid_map").split()
    mapped = len(mapping) >= 3 and mapping[:2] == ["0", owner] and int(owner) > 0
    if (os.geteuid() == 0 and not mapped) or platform.machine() != "aarch64":
        raise SystemExit("Expected an unprivileged ARM64 development environment.")
    home = Path.home()
    if not home.is_absolute() or not os.access(home, os.W_OK) or home == Path("/"):
        raise SystemExit("The development home is not writable.")
    folder = home / ".viam-x2"
    state = installed(folder, checksum)
    if action == "check":
        result = {"state": state}
        if state == "linked":
            result.update(active=active(), part=validate_machine((folder / "viam.json").read_bytes(), True))
        print(json.dumps(result))
    elif action == "link":
        if state != "staged":
            raise SystemExit("Stage the agent on an unlinked PC2 first.")
        data = sys.stdin.buffer.read(1_048_577)
        if not 0 < len(data) <= 1_048_576:
            raise SystemExit("Invalid machine file size.")
        print(json.dumps(link(folder, data, checksum)))
    elif action == "stage":
        print(json.dumps({"version": stage(folder, sys.stdin.buffer.read(100_000_001), checksum)}))
    elif action == "run":
        if state != "staged":
            raise SystemExit("Stage the agent first.")
        session(folder)


def host(endpoint, action, checksum, expected, source):
    firmware = check_board(endpoint)
    target = environment(firmware)
    if action == "probe":
        net = Path("/sys/class/net")
        wifi = (net / "wifi0").exists() or any(net.glob("*/phy80211")) or any(net.glob("*/wireless"))
        bt = Path("/sys/class/bluetooth").glob("hci*")
        print(json.dumps(dict(firmware=firmware, target=target, wifi=wifi,
                              bluetooth=any(bt), existing=existing_system())))
        return
    if not target or target != expected or existing_system():
        raise SystemExit("Development environment changed or Viam already exists. Check PC2.")
    if action == "link" and target != "sandbox":
        raise SystemExit("Automatic startup requires the PC2 sandbox.")
    prefix = ["podman", "exec", "-i", "aimdk-dev"] if target == "aimdk-dev" else ["/usr/bin/agirun"]
    command = prefix + ["python3", "-I", "-c", source, "inside", action, checksum, str(os.geteuid())]
    os.execvp(command[0], command)


if __name__ == "__main__":
    try:
        if sys.argv[1] == "inside":
            inside(*sys.argv[2:])
        else:
            host(*sys.argv[1:])
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        sys.exit(f"X2 operation failed ({type(error).__name__}). Recheck the development environment.")
