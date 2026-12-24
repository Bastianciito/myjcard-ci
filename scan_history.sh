#!/usr/bin/env bash
set -euo pipefail

source="$(cd "${1:?usage: scan_history.sh REPOSITORY}" && pwd)"
policy="$(cd "$(dirname "${BASH_SOURCE[0]}")/policy" && pwd)"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

git clone --quiet --mirror --no-local "$source" "$work/history.git"
empty_tree="$(git -C "$work/history.git" mktree </dev/null)"
export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=attr.tree GIT_CONFIG_VALUE_0="$empty_tree"
cd "$work"
gitleaks git \
  --config "$policy/gitleaks.toml" \
  --gitleaks-ignore-path "$policy" \
  --ignore-gitleaks-allow \
  --redact \
  --no-banner \
  --platform none \
  "$work/history.git"
