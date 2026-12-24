#!/usr/bin/env bash
set -euo pipefail

usage="usage: images/database-image.sh SOURCE_REPOSITORY (with DATABASE_IMAGE or DATABASE_REVISION set)"
source_repository="${1:?$usage}"
image="${DATABASE_IMAGE:-}"
revision="${DATABASE_REVISION:-}"

fail() {
  printf 'database-image: %s\n' "$1" >&2
  exit 1
}

[[ -n "$image" || -n "$revision" ]] || fail "set database-image or database-revision"
[[ -z "$image" || -z "$revision" ]] || fail "set only one of database-image and database-revision"

if [[ -n "$image" ]]; then
  [[ "$image" =~ ^[a-z0-9./_-]+(:[A-Za-z0-9._-]+)?@sha256:[0-9a-f]{64}$ ]] ||
    fail "database-image must be pinned by digest"
  docker pull --quiet "$image" >&2
  printf '%s\n' "$image"
  exit 0
fi

[[ "$revision" =~ ^[0-9a-f]{40}$ ]] || fail "database-revision must be a full commit SHA"
position="$(gh api "repos/$source_repository/compare/main...$revision" --jq .status)"
[[ "$position" == identical || "$position" == behind ]] || fail "$revision is not on main"
docker build --quiet --tag myjcard-db:gate "https://github.com/$source_repository.git#$revision:image" >&2
printf 'myjcard-db:gate\n'
