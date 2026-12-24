#!/usr/bin/env bash
set -euo pipefail

usage="usage: images/plan-release.sh SOURCE_REPOSITORY REVISION IMAGE_REPOSITORY RELEASE_CREATED"
source_repository="${1:?$usage}"
revision="${2:?$usage}"
image_repository="${3:?$usage}"
release_created="${4-}"
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

release="$("$here/newest-release.sh" "$source_repository")"
tag="${release%% *}"
version="${release##* }"
publish=false
if [[ -n "$release" && "$(gh api "repos/$source_repository/commits/$tag" --jq .sha)" == "$revision" ]]; then
  if crane digest "$image_repository:$version" >/dev/null 2>&1; then
    printf 'plan-release: %s already has an image\n' "$version" >&2
  else
    publish=true
  fi
elif [[ "$release_created" == true ]]; then
  echo "plan-release: the new release does not point to the commit of this run" >&2
  exit 1
fi
printf 'publish=%s\nversion=%s\n' "$publish" "$version"
