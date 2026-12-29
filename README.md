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

Use a separate Ubuntu companion for Bluetooth or Wi-Fi provisioning. Onboard setup is for development and still needs a physical end-to-end test.

[X2 setup and demo](products/x2/README.md) · [Profile](products/x2.conf)

</details>

Run `./install.py --auto-check` to inspect a connected robot, or `./test.sh` for offline tests.
