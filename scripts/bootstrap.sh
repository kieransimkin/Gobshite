#!/usr/bin/env sh
set -eu
cd "$(dirname "$0")/.."
if ! command -v uv >/dev/null 2>&1; then
  echo 'Install uv from https://docs.astral.sh/uv/getting-started/installation/ (or use Python 3.12+ and pip).' >&2
  exit 1
fi
uv sync --python 3.12 --extra dev "$@"
