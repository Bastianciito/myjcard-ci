#!/usr/bin/env bash
set -euo pipefail

usage="usage: images/scan-published.sh SOURCE_REPOSITORY IMAGE_REPOSITORY REPORT"
source_repository="${1:?$usage}"
image_repository="${2:?$usage}"
report="${3:?$usage}"
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

release="$("$here/newest-release.sh" "$source_repository")"
if [[ -z "$release" ]]; then
  echo "no release exists yet, so there is no published image to scan"
  exit 0
fi
version="${release##* }"
digest="$(crane digest "$image_repository:$version" 2>/dev/null)" ||
  { printf 'release %s has no readable image: its publication failed\n' "$version" >&2; exit 1; }

crane pull --format=oci "$image_repository@$digest" "$work/layout"
"$here/digest.py" "$work/layout" "$digest" >/dev/null
"$here/scan.sh" "$work/layout" "$work/sbom.spdx.json" "$report"
printf 'scanned %s@%s, version %s\n' "$image_repository" "$digest" "$version"
