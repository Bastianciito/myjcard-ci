#!/usr/bin/env bash
set -euo pipefail

group="${1:?usage: setup/setup.sh DEPENDENCY_GROUP [TOOL...]}"
shift
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
tools="${RUNNER_TEMP:?RUNNER_TEMP is required}/tools"

if [[ "$group" != none ]]; then
  python3 "$root/install_tools.py" "$tools" uv
  "$tools/uv" sync --quiet --project "$root" --frozen --only-group "$group"
  printf '%s\n' "$root/.venv/bin" >>"${GITHUB_PATH:?GITHUB_PATH is required}"
fi
[[ $# == 0 ]] || python3 "$root/install_tools.py" "$tools" "$@"
printf '%s\n' "$tools" >>"${GITHUB_PATH:?GITHUB_PATH is required}"
printf 'MYJCARD_CI=%s\n' "$root" >>"${GITHUB_ENV:?GITHUB_ENV is required}"
