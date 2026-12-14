#!/bin/sh
set -eu
cd "$(dirname "$0")"
export UNDERWRITING_CODE_ROOT="$(pwd -P)"
for path in "/Applications/Underwriting Desk.app" "$HOME/Applications/Underwriting Desk.app" "../Underwriting Desk.app"; do
  if [ -x "$path/Contents/MacOS/Electron" ]; then
    exec "$path/Contents/MacOS/Electron"
  fi
done
echo "Install Underwriting Desk in Applications or next to this checkout first." >&2
exit 1
