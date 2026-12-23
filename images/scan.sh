#!/usr/bin/env bash
set -euo pipefail

usage="usage: images/scan.sh LAYOUT SBOM"
layout="${1:?$usage}"
sbom="${2:?$usage}"

trivy image \
  --input "$layout" \
  --scanners vuln,secret \
  --severity HIGH,CRITICAL \
  --ignore-unfixed \
  --exit-code 1 \
  --disable-telemetry \
  --skip-version-check \
  --no-progress

syft scan "oci-dir:$layout" --quiet --output "spdx-json=$sbom"
