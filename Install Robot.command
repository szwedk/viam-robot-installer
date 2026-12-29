#!/bin/sh
cd "$(dirname "$0")" || exit 1
printf '\nViam Robot Installer\n\nInstall only. Viam stays stopped and unlinked.\n\n'
python3 ./install.py --auto-stage
result=$?
printf '\nPress Return to close. '
read -r answer
exit "$result"
