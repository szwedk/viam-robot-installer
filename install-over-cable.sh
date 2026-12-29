#!/bin/sh
set -eu
if [ "${1:-}" = "--config" ] && [ -n "${2:-}" ]; then
    profile=$2
    shift 2
    exec python3 "$(dirname "$0")/install.py" --profile "$profile" "$@"
fi
exec python3 "$(dirname "$0")/install.py" "$@"
