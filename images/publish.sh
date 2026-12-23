#!/usr/bin/env bash
set -euo pipefail

usage="usage: images/publish.sh LAYOUT SBOM REPOSITORY VERSION EXPECTED_DIGEST"
layout="${1:?$usage}"
sbom="${2:?$usage}"
repository="${3:?$usage}"
version="${4:?$usage}"
expected_digest="${5:?$usage}"
identity="${SIGNER_IDENTITY_REGEXP:?SIGNER_IDENTITY_REGEXP is required}"
source_repository="${SOURCE_REPOSITORY:?SOURCE_REPOSITORY is required}"
source_ref="${SOURCE_REF:?SOURCE_REF is required}"
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

fail() {
  printf 'publish: %s\n' "$1" >&2
  exit 1
}

require_unused_version() {
  local answer
  if answer="$(crane digest "$repository:$version" 2>&1)"; then
    fail "$repository:$version already exists and versions are immutable"
  fi
  [[ "$answer" == *MANIFEST_UNKNOWN* ]] || fail "cannot tell whether $repository:$version exists"
}

[[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.-]+)?$ ]] || fail "$version is not a SemVer version"
[[ "$source_ref" == refs/heads/main ]] || fail "images are published from main only"
digest="$("$here/digest.sh" "$layout")"
[[ "$digest" == "$expected_digest" ]] || fail "the image is not the one that was scanned"
[[ -s "$sbom" ]] || fail "the SBOM is missing"
image="$repository@$digest"

crane push "$layout" "$image" >/dev/null
require_unused_version

claims=(
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
  --certificate-identity-regexp "$identity"
  --certificate-github-workflow-repository "$source_repository"
  --certificate-github-workflow-ref "$source_ref"
)
cosign sign --yes "$image"
cosign attest --yes --type spdxjson --predicate "$sbom" "$image"
cosign verify "${claims[@]}" "$image" >/dev/null
cosign verify-attestation "${claims[@]}" --type spdxjson "$image" >/dev/null

crane tag "$image" "$version"
printf 'published %s as %s\n' "$image" "$version"
