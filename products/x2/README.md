# AgiBot X2 Ultra

## Install over Ethernet

1. Connect the [PC2 development port](https://x2-aimdk.agibot.com/en/latest/about_agibot_X2/onboard_computer.html). Leave DHCP enabled if the adapter gets a `10.0.200.x` address. On the SDK port set only the wired adapter to `10.0.1.2/24` with no gateway.
2. On a Mac, double-click **Install Robot.command**. On Linux, run `./install.py --auto-stage`. Verify the SSH fingerprint and sign in with the unit’s development login.
3. For a new customer unit, stop at **Stopped and unlinked**. Keep office Wi-Fi and demo credentials off customer robots. Installing again preserves an existing link.

For a batch, use the physical asset label with each command. This keeps SSH fingerprints separate when robots share a cable address.

```sh
./install-over-cable.sh --config products/x2.conf --unit x2-demo-01 --check
./install-over-cable.sh --config products/x2.conf --unit x2-demo-01 --stage
```

Use `--cable-only` for a ping without signing in, `--identity /path/to/key` for an SSH key or `--host` to select `10.0.200.41` or `10.0.1.41`. The installer verifies PC2 and the [Viam Agent checksum](https://storage.googleapis.com/packages.viam.com/apps/viam-subsystems/viam-agent-v1.3.1-aarch64.json) before installing in `~/.viam-x2`. It leaves the system services, radios and motion software alone.

## Keep an internal demo online

**One physical robot gets one Viam machine.** Look up the asset label in [Machines](https://app.viam.com/fleet/machines) first. If it’s new, create an empty machine such as `x2-demo-01`. Use `x2-demo-01-main` for PC2. Reserve `x2-demo-02` for the next robot.

1. Connect the X2 to an approved network through AgiBot’s Wi-Fi settings. The direct Ethernet cable alone may provide no internet.
2. Open **Configure → main part → Details → Cloud credentials**. Save the JSON as a private file outside the checkout. Use only the credentials for this unit. Linking starts the software configured in Viam.
3. In a Python 3.11+ virtual environment on the installer computer, run the commands below. Substitute your label and file path. Wait for **Online** in Viam before verifying.

```sh
python3 -m pip install viam-sdk
./install-over-cable.sh --config products/x2.conf --unit x2-demo-01 --link ~/x2-demo-01.json
./install-over-cable.sh --config products/x2.conf --unit x2-demo-01 --verify ~/x2-demo-01.json
```

With `--unit`, linking checks the Viam machine name and main role before copying credentials. Verification matches the linked part ID, calls the server and checks resource readiness. Keep the credentials private and remove temporary copies after verifying.

For another supported computer on that robot, open the **same machine → Configure → + → Sub-part**. Give it a role such as `x2-demo-01-speech` and install with [its own credentials](https://docs.viam.com/hardware/multi-machine/add-a-sub-part/). Never reuse the main part’s file. Leave PC1 and PC3 under AgiBot control.

## Supported environments

- **PC2 sandbox** on recognized 1.0 and 1.1 firmware supports `--link` when user services persist after logout. Tested on X2 Ultra 1.1.5 with Agent 1.3.1 and Server 1.21.0. The user service `viam-x2.service` starts through `agirun`. Service restart and live status were verified. Recheck Wi-Fi after a full power cycle.
- **AimDK container** is preferred when already running and required on 1.2 or newer. A [container rebuild](https://x2-aimdk.agibot.com/en/latest/quick_start/container_dev.html) can remove the staged files. For a temporary session on a staged unit use `--run ~/x2-demo-01.json` in place of `--link` and keep the terminal open. Control-C ends the session.
- **Customer handoff** uses a fresh unlinked unit. A linked demo keeps credentials and runtime data on PC2 even when stopped. For a reassigned demo, remove the demo service, private files and office Wi-Fi through the supported administrative tools, then verify the robot stays unlinked. Avoid a blanket network reset.

## Separate Ubuntu companion

For standalone wireless provisioning, run these commands **on a dedicated Ubuntu computer** with systemd, Python 3.8+, curl and internet. The installer refuses AgiBot boards. It can install without radios.

```sh
./install.py x2 --companion --check
sudo ./install.py x2 --companion --stage
```

For provisioning use one disconnected Wi-Fi adapter managed by NetworkManager 1.30+. Leave the robot’s Ethernet link unmanaged by NetworkManager. Run setup in a private space because a nearby phone could claim an unlinked device.

- **Wi-Fi portal** requires AP mode and dnsmasq. Run `sudo ./install.py x2 --companion --setup`. Join the displayed network with its unique password and open `http://viam.setup`.
- **Viam app** requires active BlueZ and an idle Bluetooth adapter with BLE advertising. Set `FRAGMENT_ID` in a private profile or use `sudo ./install.py x2 --companion --setup --mode app --fragment-id <UUID>`. Verify the destination organization can access the fragment.

Standalone provisioning can create a separate machine. For a companion attached to an existing X2 machine, follow the sub-part steps above instead.
