"""Read and verify Viam demo credentials on the installer computer."""

import json
import os
import uuid


def machine_file(path):
    path = path.expanduser()
    if path.is_file():
        with path.open("rb") as source:
            data = source.read(1_048_577)
        if 0 < len(data) <= 1_048_576:
            return data
    raise SystemExit("Choose a Viam machine JSON file up to 1 MiB.")


def _cloud(data):
    # Demo installs take only the cloud credentials, never local components or processes.
    try:
        config = json.loads(data)
        cloud = config["cloud"]
        if set(config) != {"cloud"} or cloud["app_address"].rstrip("/") not in (
                "https://app.viam.com", "https://app.viam.com:443"):
            raise ValueError
        part_id = cloud["id"]
        if not isinstance(part_id, str) or str(uuid.UUID(part_id)) != part_id:
            raise ValueError
        if "api_key" in cloud:
            fields = (cloud["api_key"]["id"], cloud["api_key"]["key"])
        else:
            fields = (cloud["secret"],)
        if all(isinstance(v, str) and v.strip() for v in fields):
            return cloud
    except (TypeError, KeyError, ValueError, AttributeError):
        pass
    raise SystemExit("Choose a valid machine credentials file downloaded from Viam.")


def validate_demo(data):
    return _cloud(data)["id"]


def check_main(unit, machine, part):
    if not part.main_part or (unit and machine.name != unit):
        raise SystemExit("Choose this robot's main part. Add extra computers as sub-parts on the same machine.")


async def confirm_in_viam(data, unit, live, *, pc2_subpart=False):
    cloud = _cloud(data)
    key = cloud.get("api_key")
    if not key:
        raise SystemExit("Verification needs a cloud credentials file with the machine API key.")
    # The SDK logs warnings when it closes a healthy WebRTC session.
    os.environ.setdefault("RUST_LOG", "error")
    try:
        from viam.app.viam_client import ViamClient
        from viam.robot.client import RobotClient
        from viam.rpc.dial import DialOptions
    except ImportError:
        raise SystemExit("Install viam-sdk in a Python environment to check the machine in Viam.")
    auth = dict(api_key_id=key["id"], api_key=key["key"])
    try:
        app = await ViamClient.create_from_dial_options(DialOptions.with_api_key(**auth))
        try:
            part = await app.app_client.get_robot_part(cloud["id"])
            machine = await app.app_client.get_robot(part.robot)
            if pc2_subpart:
                if (not unit or machine.name != unit or part.main_part or part.name != f"{unit}-pc2"
                        or part.robot != machine.id or part.id != cloud["id"]):
                    raise SystemExit("Choose the PC2 sub-part of this robot, named <unit>-pc2.")
            else:
                check_main(unit, machine, part)
            role = "PC2 sub-part" if pc2_subpart else "main"
            print(f"Viam machine      {machine.name} / {part.name} ({role})")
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
                      f"{len(resources)} resource{'s' if len(resources) != 1 else ''} ready")
            finally:
                await robot.close()
    except Exception:
        raise SystemExit("Viam verification failed. Check the credentials, internet connection and Viam Logs.")
