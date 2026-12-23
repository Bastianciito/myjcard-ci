#!/usr/bin/env bash
set -euo pipefail

usage="usage: images/scan.sh LAYOUT SBOM"
layout="$(cd "${1:?$usage}" && pwd)"
sbom_directory="$(cd "$(dirname "${2:?$usage}")" && pwd)"
sbom="$sbom_directory/$(basename "$2")"
policy="$(cd "$(dirname "${BASH_SOURCE[0]}")/../policy" && pwd)"
cd "$policy"

trivy image \
  --config "$policy/trivy.yaml" \
  --ignorefile "$policy/trivyignore.yaml" \
  --input "$layout" \
  --scanners vuln,secret \
  --ignore-unfixed \
  --skip-version-check \
  --no-progress

syft scan "oci-dir:$layout" --config "$policy/syft.yaml" --quiet --output "spdx-json=$sbom"
