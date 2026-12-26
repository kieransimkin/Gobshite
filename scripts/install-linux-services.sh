#!/usr/bin/env sh
# Use the already provisioned Gobshite environment; no sudo or downloads.
set -eu
repo=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
python=${GOBSHITE_PYTHON:-"$repo/.venv/bin/python"}
if [ ! -x "$python" ]; then
  echo 'Install Gobshite into .venv first, or set GOBSHITE_PYTHON to its existing Python interpreter.' >&2
  exit 1
fi
exec "$python" -P -m gobshite.linux_service install "$@"
