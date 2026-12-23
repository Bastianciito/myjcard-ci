#!/usr/bin/env bash
set -euo pipefail

registry="${REGISTRY:-ghcr.io}"
token="${REGISTRY_TOKEN:?REGISTRY_TOKEN is required}"
unset REGISTRY_TOKEN
DOCKER_CONFIG="$(mktemp -d)"
export DOCKER_CONFIG
trap 'rm -rf "$DOCKER_CONFIG"' EXIT

crane auth login "$registry" --username "${GITHUB_ACTOR:?GITHUB_ACTOR is required}" --password-stdin <<<"$token"
"$@"
