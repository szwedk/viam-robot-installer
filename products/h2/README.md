# Unitree H2

Connect a Mac or Linux computer to the H2’s **PC2 development Ethernet port**. Keep the robot stationary. Use Python 3.8+, OpenSSH and curl on your computer. PC2 needs Ubuntu, systemd and sudo.

On a Mac, double-click **Install H2.command** in the repository folder. In a terminal, run these commands from the repository root.

```sh
python3 products/h2/install.py --check
python3 products/h2/install.py
```

Verify the SSH fingerprint and enter the robot’s `unitree` password when prompted. The check verifies the PC2 hostname, Intel i7 and wired connection. It reports Wi-Fi, Bluetooth and existing Viam files without changing PC2. `--dry-run` does the same check.

## Choose a setup method

The menu shows the options available on this H2. **Installing over Ethernet requires no Wi-Fi card.** Your computer downloads and verifies [Viam Agent 1.3.1](https://storage.googleapis.com/packages.viam.com/apps/viam-subsystems/viam-agent-v1.3.1-x86_64.json). PC2 needs its own internet connection to download Viam Server and go Live.

| Option | What to do |
| --- | --- |
| Install only | Leave the agent stopped and unlinked. Run the installer again to finish. |
| Wi-Fi setup | Join the displayed hotspot and open [viam.setup](http://viam.setup). Save the unique password privately. PC2 needs Wi-Fi access point support, curl and dnsmasq. |
| Viam app | Enter an H2 [fragment ID](https://docs.viam.com/fleet/provision-devices/) if prompted. In the Viam app, add a machine, choose the displayed `H2-…` and select Wi-Fi. PC2 needs Bluetooth and BlueZ. |
| Machine file | Drag in [viam.json](https://docs.viam.com/set-up-a-machine/with-cli/) from a new, empty machine. Viam starts with network management off. Keep the file private. |

Both wireless options require one usable Wi-Fi interface managed by NetworkManager 1.30 or later. Viam can disconnect Wi-Fi, change Ethernet autoconnect and restart Bluetooth. The app leaves the hotspot off. Work in a private area because someone nearby could claim an unlinked H2. Setup can return when the H2 goes offline. To stop setup until reboot, run `sudo systemctl stop viam-agent` on PC2.

## Repeated installs

The installer reads [h2.conf](../h2.conf). To reuse a fragment for the app and Wi-Fi portal, copy the profile outside the repository, set `FRAGMENT_ID` and pass `--profile /path/to/h2.conf`. Use a public fragment for customers in other organizations. A blank ID lets you use the portal without a fragment and prompts for one in the app flow.

| Option | Effect |
| --- | --- |
| `--stage` | Install only. |
| `--mode portal` or `--mode app` | Go directly to the selected setup prompt. |
| `--fragment ID` | Override the saved ID for this run. Selects app setup unless you also pass `--mode portal`. |
| `--config /path/to/viam.json` | Use a machine file with the standalone script above. |
| `--write-defaults FILE` | Write a new private settings file locally without connecting to PC2. Uses the profile’s `MODE` unless overridden. Each portal file gets its own password. |

If discovery fails, set only your computer’s wired adapter to `192.168.124.99/24` with no gateway. Retry with `--host 192.168.124.162`. For the shared network, use `192.168.123.99/24` and `--host 192.168.123.162`. Restore the previous adapter settings afterward.
