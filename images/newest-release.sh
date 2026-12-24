#!/usr/bin/env bash
set -euo pipefail

repository="${1:?usage: images/newest-release.sh REPOSITORY}"
tag="$(gh api "repos/$repository/releases?per_page=30" --jq 'map(select(.draft | not))[0].tag_name // empty')"
[[ -n "$tag" ]] || exit 0
[[ "$tag" =~ ^(.*-)?v?([0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.-]+)?)$ ]] ||
  { printf 'newest-release: %s holds no SemVer version\n' "$tag" >&2; exit 1; }
printf '%s %s\n' "$tag" "${BASH_REMATCH[2]}"
