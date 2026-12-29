# Unitree A2-W

**Switch the A2-W off before connecting or removing a round plug.** Connect the Unitree 8+2 Ethernet adapter to one of the ports below, then power on. Keep the quadruped stationary during setup.

| Connection | PC2 address | Laptop address if needed |
| --- | --- | --- |
| [Top dock 4](https://docs.mybotshop.de/downloads/A2W_User_Manual.pdf#page=34) · middle round socket beside USB-C | 192.168.123.162 | 192.168.123.99/24 |
| [Body 6](https://docs.mybotshop.de/downloads/A2W_User_Manual.pdf#page=8) · Ethernet 2 | 192.168.124.162 | 192.168.124.99/24 |
| [Body 7](https://docs.mybotshop.de/downloads/A2W_User_Manual.pdf#page=8) · Ethernet 1 | 192.168.123.162 | 192.168.123.99/24 |

Both PC2 addresses lead to the same [Intel Core i7 development computer](https://support.unitree.com/home/en/A2_SDK_Development_Guide/develop_module). Leave dock port 5 connected to body port 7. Keep Wi-Fi as the laptop’s internet connection and leave the Ethernet gateway blank.

The dock has its own computer at `192.168.123.164`. Run `./install.py a2w --cable-only --host 192.168.123.164` to test it. If only the dock responds, check the dock-to-body connection with power off. Installation targets PC2.

## Install

Double-click **Install Robot.command** from the repository root. Choose **Unitree A2-W** if prompted. On a Mac with a self-assigned Ethernet address, the installer can temporarily set the wired address and restore DHCP afterward. Linux users can set the wired address from the table.

Check the SSH fingerprint before signing in as `unitree`. If the hostname only identifies an A2, confirm the physical label says A2-W. For multiple robots, use the label on each one with `--unit` so that SSH remembers each fingerprint separately.

```sh
./install.py a2w --cable-only
./install.py a2w --unit a2w-demo-01 --check
./install.py a2w --unit a2w-demo-01 --stage
```

A ping confirms connectivity. The signed-in check verifies the PC2 hostname, CPU and wired interface, then reports Wi-Fi, Bluetooth and existing Viam files. Staging installs the checksum-verified agent and leaves it stopped. Repeating it preserves existing links.

## Internal demo

1. Connect PC2 to the internet using a network approved for this robot. The laptop’s cable alone does not share internet.
2. Look up the asset label in [Viam Machines](https://app.viam.com/fleet/machines). Create one empty machine only if it is new. Use PC2 as the main part and save its cloud credentials JSON outside this repository.
3. With `viam-sdk` installed in a Python 3.11+ environment on the laptop, run the following commands. Use the same label throughout. Allow time for Viam Server to download before verifying.

```sh
./install.py a2w --unit a2w-demo-01 --link ~/a2w-demo-01.json
./install.py a2w --unit a2w-demo-01 --verify ~/a2w-demo-01.json
```

Linking checks the machine name and main part before copying credentials. Verification checks the installed part ID, the service and the live Viam response. Remove temporary credential files after verification.

For a customer unit, stop after staging. Keep office Wi-Fi and demo credentials off the robot. Run `./install.py a2w` for setup options. Wireless provisioning can change network settings. App setup requires a compatible adapter and a Viam fragment ID.
