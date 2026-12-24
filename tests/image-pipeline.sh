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
    "${LAYOUT:-$work/clean-image}" "$work/sbom.json" "$@" >"$work/publish.log" 2>&1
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

scan_published() {
  PATH="$root/tests/fixtures/bin:$PATH" "$root/images/scan-published.sh" \
    example/image "$repository" "$work/report.json" >"$work/published.log" 2>&1
}

expect_plan() {
  local label="$1" expected="$2" created="$3" plan
  plan="$(PATH="$root/tests/fixtures/bin:$PATH" "$root/images/plan-release.sh" \
    example/image 0000000 "$repository" "$created" 2>/dev/null | paste -s -d , -)" || plan=failed
  [[ "$plan" == "$expected" ]] || fail "$label planned $plan"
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
export FAKE_GH_TAGGED_COMMIT=0000000

scan_published || { cat "$work/published.log" >&2; fail "a repository without releases does not pass"; }
grep -qF "no release exists yet" "$work/published.log" || fail "the missing release is not reported"
pass wp007_weekly_scan_passes_before_the_first_release
expect_plan wp007_commit_without_a_release_is_only_built "publish=false,version=" ""

export FAKE_GH_RELEASES='[{"draft":true,"tag_name":"v9.9.9"},{"draft":false,"tag_name":"v1.2.3"}]'
if scan_published; then
  fail "a release without an image passed the weekly scan"
fi
grep -qF "release 1.2.3 has no readable image" "$work/published.log" || fail "the missing image is not reported"
pass wp007_weekly_scan_fails_when_a_release_has_no_image
expect_plan wp007_new_release_is_published "publish=true,version=1.2.3" true
expect_plan wp007_failed_release_is_published_when_all_jobs_run_again "publish=true,version=1.2.3" ""
repository="127.0.0.1:1/example/image" expect_plan wp007_unreachable_registry_is_not_a_missing_image failed ""
FAKE_GH_TAGGED_COMMIT=1111111 expect_plan wp007_release_of_another_commit_is_not_published \
  "publish=false,version=1.2.3" ""
FAKE_GH_TAGGED_COMMIT=1111111 expect_plan wp007_new_release_of_another_commit_fails failed true

seen="$(REGISTRY_TOKEN=token-of-the-test GITHUB_ACTOR=test "$root/images/with-registry.sh" \
  bash -c 'crane auth get ghcr.io | jq --raw-output .Secret; echo "${REGISTRY_TOKEN:-unset} $DOCKER_CONFIG"')"
[[ "$seen" == token-of-the-test$'\n'"unset "* ]] || fail "the command does not get the registry login"
[[ ! -e "${seen##* }" ]] || fail "the registry login was left on disk"
pass wp007_registry_login_lasts_only_one_command

build clean-image
digest="$("$root/images/digest.py" "$work/clean-image")"
"$root/images/scan.sh" "$work/clean-image" "$work/sbom.json" >"$work/scan.log" 2>&1 ||
  { tail -n 20 "$work/scan.log" >&2; fail "a clean image does not pass the scan"; }
jq --exit-status '.spdxVersion' "$work/sbom.json" >/dev/null || fail "the SBOM is not SPDX"
pass wp007_clean_image_builds_scans_and_gets_an_sbom
sbom_sha256="$(shasum -a 256 "$work/sbom.json" | cut -d ' ' -f 1)"

image_sha256="$("$root/images/content_hash.py" "$work/clean-image")"

build vulnerable-image
hostile="$work/hostile"
mkdir "$hostile"
trivy image --input "$work/vulnerable-image" --quiet --disable-telemetry --skip-version-check --format json |
  jq --raw-output '.Results[]?.Vulnerabilities[]?.VulnerabilityID' >"$hostile/.trivyignore"
[[ -s "$hostile/.trivyignore" ]] || fail "the vulnerable image has no known vulnerability"
echo 'severity: [LOW]' >"$hostile/trivy.yaml"
printf 'exclude: ["**"]\nselect-catalogers: ["-all"]\n' >"$hostile/.syft.yaml"
cd "$hostile"
if "$root/images/scan.sh" "$work/vulnerable-image" "$work/vulnerable.json" >"$work/scan.log" 2>&1; then
  fail "a fixable HIGH vulnerability passed the scan"
fi
grep -q 'HIGH' "$work/scan.log" || { tail -n 20 "$work/scan.log" >&2; fail "the scan failed for another reason"; }
[[ ! -e "$work/vulnerable.json" ]] || fail "a failed scan produced an SBOM"
pass wp007_fixable_high_vulnerability_fails_the_scan_whatever_the_caller_configures
"$root/images/scan.sh" "$work/clean-image" "$work/hostile.json" >/dev/null 2>&1 || fail "the clean image fails"
jq --exit-status 'any(.packages[]; .name == "example-clean")' "$work/hostile.json" >/dev/null ||
  fail "the caller removed a package from the SBOM"
cd "$root"
pass wp007_sbom_ignores_the_configuration_of_the_caller

mkdir "$work/configuration"
printf 'FROM scratch\nUSER root\n' >"$work/configuration/Dockerfile"
echo DS-0002 >"$work/configuration/.trivyignore"
echo 'severity: [LOW]' >"$work/configuration/trivy.yaml"
if (cd "$work/configuration" && "$root/scan_configuration.sh" .) >"$work/scan.log" 2>&1; then
  fail "the caller exempted its own Dockerfile"
fi
grep -q 'DS-0002' "$work/scan.log" || { tail -n 20 "$work/scan.log" >&2; fail "the scan failed for another reason"; }
pass wp007_configuration_scan_ignores_the_configuration_of_the_caller

expect_refusal wp007_image_that_was_not_scanned_is_refused "not the one that was scanned" \
  "$repository" 1.2.3 "sha256:$(printf '0%.0s' {1..64})" "$image_sha256" "$sbom_sha256"
expect_refusal wp007_sbom_of_another_scan_is_refused "not the one of the scan" \
  "$repository" 1.2.3 "$digest" "$image_sha256" "$(printf '0%.0s' {1..64})"
FAKE_GH_POSITION=diverged expect_refusal wp007_commit_outside_main_is_refused "is not on main" \
  "$repository" 1.2.3 "$digest" "$image_sha256" "$sbom_sha256"
expect_refusal wp007_version_that_is_not_semver_is_refused "not a SemVer version" "$repository" latest "$digest" "$image_sha256" "$sbom_sha256"
SOURCE_REF=refs/heads/feature expect_refusal wp007_other_branches_are_refused "from main only" \
  "$repository" 1.2.3 "$digest" "$image_sha256" "$sbom_sha256"

python3 "$root/tests/decoy_layout.py" "$work/vulnerable-image" "$work/clean-image" "$work/decoy-scanned" "$work/decoy-swapped"
"$root/images/scan.sh" "$work/decoy-scanned" "$work/decoy.json" >"$work/scan.log" 2>&1 ||
  { tail -n 20 "$work/scan.log" >&2; fail "the decoy no longer deceives the scanner, so this test proves nothing"; }
if "$root/images/scan.sh" "$work/decoy-swapped" "$work/decoy.json" >"$work/scan.log" 2>&1; then
  fail "the swapped image is not vulnerable, so this test proves nothing"
fi
grep -q 'HIGH' "$work/scan.log" || { tail -n 20 "$work/scan.log" >&2; fail "the scan failed for another reason"; }
decoy_digest="$(jq --raw-output '.manifests[0].digest' "$work/decoy-scanned/index.json")"
for copy in decoy-scanned decoy-swapped; do
  if "$root/images/digest.py" "$work/$copy" >/dev/null 2>"$work/digest.log"; then
    fail "$copy was accepted"
  fi
  grep -qF "repeats a key" "$work/digest.log" || { cat "$work/digest.log" >&2; fail "$copy failed for another reason"; }
done
pass wp007_manifest_with_a_decoy_layer_is_refused
scanned_sha256="$("$root/images/content_hash.py" "$work/decoy-scanned")"
LAYOUT="$work/decoy-swapped" expect_refusal wp007_image_swapped_after_the_scan_is_refused_before_it_is_read \
  "files are not the ones that were scanned" "$repository" 1.2.3 "$decoy_digest" "$scanned_sha256" "$sbom_sha256"

cp -R "$work/clean-image" "$work/touched-image"
printf '\n' >>"$work/touched-image/index.json"
"$root/images/digest.py" "$work/touched-image" "$digest" >/dev/null || fail "the changed copy is not a valid image"
LAYOUT="$work/touched-image" expect_refusal wp007_any_changed_file_is_refused_even_when_the_digest_matches \
  "files are not the ones that were scanned" "$repository" 1.2.3 "$digest" "$image_sha256" "$sbom_sha256"

[[ "$(curl --silent "http://$address/v2/_catalog" | jq '.repositories | length')" == 0 ]] ||
  fail "a refused image reached the registry"
pass wp007_refused_images_never_reach_the_registry

FAKE_COSIGN_FAILS_ON=verify expect_refusal wp007_unverified_signature_stops_the_release "" "$repository" 1.2.3 "$digest" "$image_sha256" "$sbom_sha256"
! crane digest "$repository:1.2.3" >/dev/null 2>&1 || fail "an image without a verified signature got a version"
pass wp007_unsigned_image_gets_no_version

: >"$FAKE_COSIGN_LOG"
publish "$repository" 1.2.3 "$digest" "$image_sha256" "$sbom_sha256" || { cat "$work/publish.log" >&2; fail "a signed image was not published"; }
[[ "$(crane digest "$repository:1.2.3")" == "$digest" ]] || fail "the version does not point to the scanned digest"
[[ "$(cut -d ' ' -f 1,2 "$FAKE_COSIGN_LOG" | paste -s -d , -)" == \
  "sign untagged,attest untagged,verify untagged,verify-attestation untagged" ]] ||
  fail "the image was not signed, attested and verified before it got a version"
! grep -vF -e "@$digest" "$FAKE_COSIGN_LOG" || fail "cosign was not called by digest"
pass wp007_image_is_signed_by_digest_before_it_gets_a_version

expect_refusal wp007_published_versions_are_immutable "already exists" \
  "$repository" 1.2.3 "$digest" "$image_sha256" "$sbom_sha256"
expect_plan wp007_published_release_is_not_published_again "publish=false,version=1.2.3" ""

scan_published || { cat "$work/published.log" >&2; fail "a clean published image does not pass"; }
grep -qF "@$digest, version 1.2.3" "$work/published.log" || fail "the published digest was not scanned"
pass wp007_weekly_scan_passes_for_a_clean_published_image

crane push "$work/vulnerable-image" "$repository:1.2.4" >/dev/null 2>&1
export FAKE_GH_RELEASES='[{"draft":false,"tag_name":"image-v1.2.4"},{"draft":false,"tag_name":"v1.2.3"}]'
if scan_published; then
  fail "a vulnerable published image passed the weekly scan"
fi
status=0
scan_published || status=$?
[[ $status == 3 ]] || fail "a vulnerable image is not told apart from an error"
jq --exit-status '[.Results[].Vulnerabilities[]?] | length > 0' "$work/report.json" >/dev/null || fail "the report is empty"
grep -q 'HIGH' "$work/published.log" || { cat "$work/published.log" >&2; fail "the scan failed for another reason"; }
pass wp007_weekly_scan_fails_for_a_vulnerable_published_image
