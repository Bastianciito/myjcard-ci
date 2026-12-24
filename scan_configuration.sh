#!/usr/bin/env bash
set -euo pipefail

target="$(cd "${1:?usage: scan_configuration.sh DIRECTORY}" && pwd)"
policy="$(cd "$(dirname "${BASH_SOURCE[0]}")/policy" && pwd)"
cd "$policy"
trivy config --config "$policy/trivy.yaml" --ignorefile "$policy/trivyignore.yaml" --skip-version-check "$target"
