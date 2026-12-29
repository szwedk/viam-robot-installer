#!/bin/sh
cd "$(dirname "$0")" || exit 1
printf '\nViam Robot Installer\n\nNew installs stay stopped and unlinked. Existing setups are preserved.\n\n'
python3 ./install.py --auto-stage
result=$?
printf '\nPress Return to close. '
read -r answer
exit "$result"
