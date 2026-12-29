# Viam Robot Installer

Connect one robot over Ethernet. [Download the ZIP](https://github.com/szwedk/viam-robot-installer/archive/refs/heads/main.zip), unzip it and double-click **Install Robot.command** on a Mac. On Linux run `./install.py --auto-stage`.

The installer checks the robot, then installs Viam Agent and leaves it stopped and unlinked. Verify the SSH fingerprint and sign in if prompted. Your computer needs Python 3.8+, OpenSSH, curl and internet access.

<details>
<summary><strong>Unitree H2</strong></summary>

Use the **PC2 development port**. For the Wi-Fi portal, Bluetooth or a machine file, run the setup menu after installation.

```sh
./install.py h2
```

[H2 setup](products/h2/README.md) · [Profile](products/h2.conf)

</details>

<details>
<summary><strong>AgiBot X2 Ultra</strong></summary>

Use a **development Ethernet port**. Installation requires a supported PC2 sandbox or running `aimdk-dev` container. The motion controller is excluded.

```sh
./install.py x2 --check
```

Use **one Viam machine per robot**. PC2 is the main part. Add other computers as sub-parts. The X2 guide covers automatic startup and live checks for internal demos.

[X2 setup and demo](products/x2/README.md) · [Profile](products/x2.conf)

</details>

<details>
<summary><strong>Unitree A2-W · Wheeled quadruped</strong></summary>

For the **Jetson dock (PC3)**, have the robot lie down and turn off both batteries before handling round plugs. Connect the 8+2 adapter to [dock port 4](https://docs.mybotshop.de/downloads/A2W_User_Manual.pdf#page=34), the middle round socket on the network side. Power on, wait for the dock to boot, then choose **A2-W Jetson PC3** and enter the robot’s label.

To check the cable without signing in, run `./install.py a2w --dock --cable-only`. Use one Viam machine for the dock and body.

[A2-W setup and demo](products/a2w/README.md) · [PC3 dock profile](products/a2w/dock.conf) · [PC2 profile](products/a2w.conf)

</details>

Run `./install.py --auto-check` to inspect a connected robot, or `./test.sh` for offline tests.
