#!/usr/bin/env bash
# Backwards-compatible wrapper; see scripts/build.sh
exec "$(dirname "$0")/scripts/build.sh" "$@"
