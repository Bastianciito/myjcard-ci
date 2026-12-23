#!/usr/bin/env bash
set -euo pipefail

usage="usage: images/build.sh CONTEXT LAYOUT LOCAL_TAG (with SOURCE_REPOSITORY and SOURCE_REVISION set)"
context="${1:?$usage}"
layout="${2:?$usage}"
local_tag="${3:?$usage}"
source_repository="${SOURCE_REPOSITORY:?$usage}"
source_revision="${SOURCE_REVISION:?$usage}"
version="${VERSION:-0.0.0-unreleased}"
platform="${PLATFORM:-linux/amd64}"
buildkit="moby/buildkit:v0.35.2@sha256:806a47f64ca083ba5729962932a9a5221cce2caf09948e20e671161835091f0c"
builder="myjcard-ci-$$"

cleanup() {
  docker buildx rm "$builder" >/dev/null 2>&1 || true
}
trap cleanup EXIT

[[ ! -e "$layout" ]] || { echo "refusing to overwrite $layout" >&2; exit 1; }

docker buildx create --name "$builder" --driver docker-container --driver-opt "image=$buildkit" >/dev/null
docker buildx build \
  --builder "$builder" \
  --platform "$platform" \
  --pull \
  --provenance=false \
  --sbom=false \
  --label "org.opencontainers.image.source=https://github.com/$source_repository" \
  --label "org.opencontainers.image.revision=$source_revision" \
  --label "org.opencontainers.image.version=$version" \
  --output "type=oci,dest=$layout,tar=false" \
  --output "type=docker,name=$local_tag" \
  "$context"
