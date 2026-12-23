#!/usr/bin/env bash
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
registry_image="registry:3.1.4@sha256:5899cc96578f6bebce9d7cf8a910ced5f15b42ca5914544d2552ba8e89cfb92a"
name="myjcard-ci-registry-$$"
candidate="myjcard-ci-candidate-$$:local"
work="$(mktemp -d)"

cleanup() {
  docker rm --force --volumes "$name" >/dev/null 2>&1 || true
  docker image rm --force "$candidate" >/dev/null 2>&1 || true
  rm -rf "$work"
}
trap cleanup EXIT

fail() {
  printf 'image pipeline check failed: %s\n' "$1" >&2
  exit 1
}

pass() {
  printf 'ok   %s\n' "$1"
}

build() {
  "$root/images/build.sh" "$root/tests/fixtures/$1" "$work/$1" "$candidate" 2>"$work/build.log" ||
    { tail -n 20 "$work/build.log" >&2; fail "$1 does not build"; }
}

publish() {
  PATH="$root/tests/fixtures/bin:$PATH" "$root/images/publish.sh" \
    "$work/clean-image" "$work/sbom.json" "$@" >"$work/publish.log" 2>&1
}

expect_refusal() {
  local label="$1" message="$2"
  shift 2
  if publish "$@"; then
    fail "$label was published"
  fi
  grep -qF -e "$message" "$work/publish.log" || { cat "$work/publish.log" >&2; fail "$label failed for another reason"; }
  pass "$label"
}

export SOURCE_REPOSITORY=example/image SOURCE_REVISION=0000000 SOURCE_REF=refs/heads/main
export SIGNER_IDENTITY_REGEXP='^https://example\.invalid/$'
export FAKE_COSIGN_LOG="$work/cosign.log"
: >"$FAKE_COSIGN_LOG"

docker run --detach --name "$name" --publish 127.0.0.1::5000 "$registry_image" >/dev/null
address="$(docker port "$name" 5000/tcp | head -n 1)"
for _ in $(seq 1 60); do
  ! curl --silent --fail --output /dev/null "http://$address/v2/" || break
  sleep 0.5
done
repository="$address/example/image"
export FAKE_COSIGN_REPOSITORY="$repository" FAKE_COSIGN_VERSION=1.2.3

build clean-image
digest="$("$root/images/digest.sh" "$work/clean-image")"
"$root/images/scan.sh" "$work/clean-image" "$work/sbom.json" >"$work/scan.log" 2>&1 ||
  { tail -n 20 "$work/scan.log" >&2; fail "a clean image does not pass the scan"; }
jq --exit-status '.spdxVersion' "$work/sbom.json" >/dev/null || fail "the SBOM is not SPDX"
pass wp007_clean_image_builds_scans_and_gets_an_sbom

build vulnerable-image
if "$root/images/scan.sh" "$work/vulnerable-image" "$work/vulnerable.json" >"$work/scan.log" 2>&1; then
  fail "a fixable HIGH vulnerability passed the scan"
fi
grep -q 'HIGH' "$work/scan.log" || { tail -n 20 "$work/scan.log" >&2; fail "the scan failed for another reason"; }
[[ ! -e "$work/vulnerable.json" ]] || fail "a failed scan produced an SBOM"
pass wp007_fixable_high_vulnerability_fails_the_scan

expect_refusal wp007_image_that_was_not_scanned_is_refused "not the one that was scanned" \
  "$repository" 1.2.3 "sha256:$(printf '0%.0s' {1..64})"
expect_refusal wp007_version_that_is_not_semver_is_refused "not a SemVer version" "$repository" latest "$digest"
SOURCE_REF=refs/heads/feature expect_refusal wp007_other_branches_are_refused "from main only" \
  "$repository" 1.2.3 "$digest"
[[ "$(curl --silent "http://$address/v2/_catalog" | jq '.repositories | length')" == 0 ]] ||
  fail "a refused image reached the registry"
pass wp007_refused_images_never_reach_the_registry

FAKE_COSIGN_FAILS_ON=verify expect_refusal wp007_unverified_signature_stops_the_release "" "$repository" 1.2.3 "$digest"
! crane digest "$repository:1.2.3" >/dev/null 2>&1 || fail "an image without a verified signature got a version"
pass wp007_unsigned_image_gets_no_version

: >"$FAKE_COSIGN_LOG"
publish "$repository" 1.2.3 "$digest" || { cat "$work/publish.log" >&2; fail "a signed image was not published"; }
[[ "$(crane digest "$repository:1.2.3")" == "$digest" ]] || fail "the version does not point to the scanned digest"
[[ "$(cut -d ' ' -f 1,2 "$FAKE_COSIGN_LOG" | paste -s -d , -)" == \
  "sign untagged,attest untagged,verify untagged,verify-attestation untagged" ]] ||
  fail "the image was not signed, attested and verified before it got a version"
! grep -vF -e "@$digest" "$FAKE_COSIGN_LOG" || fail "cosign was not called by digest"
pass wp007_image_is_signed_by_digest_before_it_gets_a_version

expect_refusal wp007_published_versions_are_immutable "already exists" "$repository" 1.2.3 "$digest"
