#!/usr/bin/env bash
set -euo pipefail

usage="usage: images/scan.sh LAYOUT SBOM [REPORT]"
layout="$(cd "${1:?$usage}" && pwd)"
sbom_directory="$(cd "$(dirname "${2:?$usage}")" && pwd)"
sbom="$sbom_directory/$(basename "$2")"
policy="$(cd "$(dirname "${BASH_SOURCE[0]}")/../policy" && pwd)"
report_directory="$(cd "$(dirname "${3:-$2}")" && pwd)"
report="$report_directory/$(basename "${3:-$2.report}")"
cd "$policy"

status=0

trivy image \
  --config "$policy/trivy.yaml" \
  --ignorefile "$policy/trivyignore.yaml" \
  --input "$layout" \
  --scanners vuln,secret \
  --ignore-unfixed \
  --skip-version-check \
  --no-progress \
  --exit-code 3 \
  --format json \
  --output "$report" || status=$?
[[ ! -s "$report" ]] || trivy convert --exit-code 0 --format table "$report"
[[ $status == 0 ]] || exit "$status"

syft scan "oci-dir:$layout" --config "$policy/syft.yaml" --quiet --output "spdx-json=$sbom"
