#!/usr/bin/env bash
set -euo pipefail

layout="${1:?usage: images/digest.sh LAYOUT}"
digest="$(jq --raw-output 'if (.manifests | length) == 1 then .manifests[0].digest else empty end' "$layout/index.json")"
[[ "$digest" =~ ^sha256:[0-9a-f]{64}$ ]] || { echo "$layout must hold exactly one image" >&2; exit 1; }
blob="$layout/blobs/sha256/${digest#sha256:}"
actual="$(python3 -c 'import hashlib, sys; print(hashlib.sha256(open(sys.argv[1], "rb").read()).hexdigest())' "$blob")"
[[ "sha256:$actual" == "$digest" ]] || { echo "the manifest in $layout does not match its digest" >&2; exit 1; }
printf '%s\n' "$digest"
