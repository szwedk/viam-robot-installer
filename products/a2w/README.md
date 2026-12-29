# Unitree A2-W

Use **one Viam machine per robot**. For a robot with a Jetson dock, use PC3 as the main part and add the Intel body computer (PC2) as a sub-part. Use the robot’s label, such as `a2w-demo-01`, every time you connect. The installer stores a separate SSH fingerprint for each dock.

## Install on the top dock

1. Have the robot lie down on level ground, then [switch off both batteries](https://docs.mybotshop.de/downloads/A2W_User_Manual.pdf#page=12). Only handle round plugs with power off.
2. Connect the Unitree 8+2 Ethernet adapter to **port 4**, the middle of the three round sockets on the side with two USB-C ports. Connect the other end to the laptop. Leave the dock’s body link and power cables in place. [Dock diagram](https://docs.mybotshop.de/downloads/A2W_User_Manual.pdf#page=34)
3. Power on and allow about two minutes for PC3 to boot. Keep the robot stationary and the laptop on Wi-Fi. Double-click **Install Robot.command** on macOS or run `./install.py --auto-stage` on Linux.
4. Select **Unitree A2-W** if asked, then **A2-W Jetson PC3**. Enter the label, verify the SSH fingerprint and sign in as `unitree`. Confirm the hardware before installation.

The installer verifies the Jetson Orin NX and the ARM64 download. It leaves a new agent stopped and unlinked, preserves network settings and protects existing installs. **Stop here for a customer unit.**

To skip the computer menu, use the [dock profile](dock.conf) from the repository root.

```sh
./install-over-cable.sh --config products/a2w/dock.conf --stage
```

## Bring an internal demo online

Connect the dock to approved Wi-Fi using its network settings. Ethernet to your laptop alone does not provide internet. Check [Viam Machines](https://app.viam.com/fleet/machines) for the label before creating a machine. For a new demo, start with an empty configuration. Save the main part’s cloud credentials JSON outside this repository.

Use Python 3.11+ with `viam-sdk` installed on the laptop. Substitute the actual label and private file path. Linking starts the software configured on the machine.

```sh
./install.py a2w --dock --unit a2w-demo-01 --link ~/a2w-demo-01.json
./install.py a2w --dock --unit a2w-demo-01 --verify ~/a2w-demo-01.json
```

Allow time for Viam Server to download before verification. The check matches the installed part ID, confirms the service is enabled and running, then queries Viam for server version and resource status. Remove temporary credentials afterward.

## Add PC2 to the same machine

Run `./install.py a2w --dock --unit a2w-demo-01 --check` to check the dock and its body link. If only one Ethernet link is active, the installer cannot confirm a path to PC2. Check the short jumper between dock port 5 and body port 7 with the robot fully off. A ping alone cannot verify PC2 or its Viam service.

In Viam, open the existing machine and [add a sub-part](https://docs.viam.com/hardware/multi-machine/add-a-sub-part/) named `<unit>-pc2`. Save that part’s own cloud credentials separately. Viam can show **Mixed** until the new part connects.

Connect directly to the Intel computer using the table below. These commands require internet on PC2 for Viam to come online. Use the same unit label for both computers.

```sh
./install.py a2w --unit a2w-demo-01 --check
./install.py a2w --unit a2w-demo-01 --pc2-subpart --link ~/a2w-demo-01-pc2.json
./install.py a2w --unit a2w-demo-01 --pc2-subpart --verify ~/a2w-demo-01-pc2.json
```

The sub-part check rejects the main part’s file and files from a different unit. We verified the dock install and both cloud roles. The Intel install still needs a hardware test.

## Check a connection

| Computer | Ethernet port | Computer address | Laptop address |
| --- | --- | --- | --- |
| Jetson PC3 | Dock 4 | `192.168.123.164` | `192.168.123.99/24` |
| Intel PC2 | Body 7 | `192.168.123.162` | `192.168.123.99/24` |
| Intel PC2 | Body 6 | `192.168.124.162` | `192.168.124.99/24` |

Leave the wired gateway blank. On a Mac with a self-assigned Ethernet address, the installer can temporarily set the address and restore DHCP. If the Mac reports no link, wait for boot before troubleshooting. Verify cabling only with the robot powered off.

```sh
./install.py a2w --dock --cable-only
./install.py a2w --dock --unit a2w-demo-01 --check
./install.py a2w --dock --unit a2w-demo-01 --stage
```

For [Intel PC2](https://support.unitree.com/home/en/A2_SDK_Development_Guide/develop_module), use a [body port](https://docs.mybotshop.de/downloads/A2W_User_Manual.pdf#page=8) and omit `--dock`. If PC3 responds but PC2 does not, a successful dock install only confirms the Jetson. Check the dock-to-body link separately before using body sensors or controls.
