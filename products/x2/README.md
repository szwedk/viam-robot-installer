# AgiBot X2

## On the robot

Use an **X2 Ultra** with access to the development computer (PC2). Keep the robot stationary. AgiBot [documents the supported computers and firmware](https://x2-aimdk.agibot.com/en/latest/quick_start/prerequisites.html). The X2 EDU needs a separate computer. Never install on the motion controller.

1. Connect the development Ethernet cable. On the SDK port, set your wired adapter to `10.0.1.2/24` with no gateway. If the development port already assigned a `10.0.200.x` address, leave DHCP enabled.
2. Double-click **Install Robot.command** on a Mac or run `./install.py --auto-stage` on Linux. Check the SSH fingerprint and use the development login supplied for this unit.
3. Look for **Stopped and unlinked**. The installer checks the ARM64 binary against the [Viam release manifest](https://storage.googleapis.com/packages.viam.com/apps/viam-subsystems/viam-agent-v1.3.1-aarch64.json) and checks its version. It leaves the system services, radios and motion software alone.

| Command from the repository root | Purpose |
| --- | --- |
| `./install.py x2 --cable-only` | Check Ethernet without signing in. A reply alone cannot identify a robot. |
| `./install.py x2 --check` | Verify the model, PC2 interface, firmware, development environment and Viam state. |
| `./install.py x2 --stage` | Install only. Repeating it checks the existing binary. |
| `./install-over-cable.sh --config products/x2.conf` | Check first, then ask before installing. |

The installer detects `10.0.1.41` and `10.0.200.41` from local wired routes. To select a particular port, use `--host` or pass a copy of [x2.conf](../x2.conf) with the matching `ROBOT_HOST`. Use `--identity /path/to/key` for a nondefault SSH key.

The preferred target is the running [AimDK development container](https://x2-aimdk.agibot.com/en/latest/quick_start/container_dev.html). Firmware 1.2 and newer requires it. On recognized 1.0 and 1.1 builds, the installer can use the `agirun` sandbox. If it cannot verify either environment, it stops. A container rebuild may remove the staged binary in `~/.viam-x2`. No startup service is added.

## Demo in Viam

1. In [Viam Machines](https://app.viam.com/fleet/machines), create one empty machine per unit, for example `x2-demo-01`, `x2-demo-02`. Match the name to the physical asset label. The wired IP repeats across units.
2. Save that machine's private `viam.json` outside this repository. Make sure PC2 has internet access.
3. Run `./install.py x2 --run /path/to/viam.json` and confirm. The [foreground agent](https://github.com/viamrobotics/agent/blob/v1.3.1/README.md#devmode) starts the software configured on the machine. Wait for **Live** in Viam. Press Control-C to end the session.

Keep the terminal open for the demo. The session uses a temporary directory for the machine file and runtime. Check the development environment for leftovers after power loss. A live agent alone provides no motion controls.

## Separate Ubuntu companion

For a persistent system service or customer wireless setup, run the following **on a dedicated Ubuntu computer** with systemd, Python 3.8+, curl and internet. The installer refuses AgiBot boards. It can install without radios.

```sh
./install.py x2 --companion --check
sudo ./install.py x2 --companion --stage
```

For provisioning use one disconnected Wi-Fi adapter managed by NetworkManager 1.30+. Leave the robot’s Ethernet link unmanaged by NetworkManager. Run setup in a private space because a nearby phone could claim an unlinked device.

- **Wi-Fi portal** requires AP mode and dnsmasq. Run `sudo ./install.py x2 --companion --setup`. Join the displayed network with its unique password and open `http://viam.setup`.
- **Viam app** requires active BlueZ and an idle Bluetooth adapter with BLE advertising. Set `FRAGMENT_ID` in a private profile or use `sudo ./install.py x2 --companion --setup --mode app --fragment-id <UUID>`. Verify the destination organization can access the fragment.

Companion provisioning links the companion to Viam. It does not install software on the X2.
