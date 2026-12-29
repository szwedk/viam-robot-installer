# Unitree A2-W

Use **one Viam machine per robot**. Choose the Jetson in the top dock (PC3) or the Intel computer in the body (PC2) as its main part. Use a unique label for each robot, such as `a2w-demo-01`. Keep that label when reconnecting. Each dock has its own SSH key even though the wired address is shared.

## Install on the top dock

1. Have the robot lie down on level ground, then [switch off both batteries](https://docs.mybotshop.de/downloads/A2W_User_Manual.pdf#page=12). Only handle round plugs with power off.
2. Connect the Unitree 8+2 Ethernet adapter to **port 4**, the middle of the three round sockets on the side with two USB-C ports. Connect the other end to the laptop. Leave the dock’s body link and power cables in place. [Dock diagram](https://docs.mybotshop.de/downloads/A2W_User_Manual.pdf#page=34)
3. Power on and allow about two minutes for PC3 to boot. Keep the robot stationary and the laptop on Wi-Fi. Double-click **Install Robot.command** on macOS or run `./install.py --auto-stage` on Linux.
4. Select **Unitree A2-W** if asked, then **A2-W Jetson PC3**. Enter the label, verify the SSH fingerprint and sign in as `unitree`. Confirm the hardware before installation.

The installer checks for a Jetson Orin NX on the wired bridge, verifies the ARM64 download and leaves Viam Agent stopped. It preserves the dock’s network settings and any existing Viam setup. **Stop here for a customer unit.**

## Bring an internal demo online

Connect the dock to approved Wi-Fi using its network settings. Ethernet to your laptop alone does not provide internet. Check [Viam Machines](https://app.viam.com/fleet/machines) for the label before creating a machine. For a new demo, start with an empty configuration. Save the main part’s cloud credentials JSON outside this repository.

Use Python 3.11+ with `viam-sdk` installed on the laptop. Substitute the actual label and private file path. Linking starts the software configured on the machine.

```sh
./install.py a2w --dock --unit a2w-demo-01 --link ~/a2w-demo-01.json
./install.py a2w --dock --unit a2w-demo-01 --verify ~/a2w-demo-01.json
```

Allow time for Viam Server to download before verification. The check matches the installed part ID, confirms the service is enabled and running, then queries Viam for server version and resource status. Remove temporary credentials afterward. If you later add another computer, use [a sub-part with its own credentials](https://docs.viam.com/hardware/multi-machine/add-a-sub-part/).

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
