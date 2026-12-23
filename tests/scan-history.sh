#!/usr/bin/env bash
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

fail() {
  printf 'history check failed: %s\n' "$1" >&2
  exit 1
}

commit() {
  git -C "$1" add --force .
  git -C "$1" -c user.name=test -c user.email=test@example.invalid -c core.hooksPath=/dev/null \
    commit --quiet --message test
}

git init --quiet "$work/clean"
printf 'Idempotency-Key: %s-%s\n' 0f1e2d3c-4b5a 4697-8877-665544332211 >"$work/clean/README.md"
commit "$work/clean"
"$root/scan_history.sh" "$work/clean" >"$work/log" 2>&1 || { cat "$work/log" >&2; fail "a clean history does not pass"; }
echo "ok   wp007_clean_history_passes"

git init --quiet "$work/hostile"
token="ghp_$(printf '%s' "$RANDOM$RANDOM$RANDOM" | shasum -a 256 | cut -c 1-36)"
printf 'token = "%s" # gitleaks:allow\n' "$token" >"$work/hostile/settings.txt"
echo '* -diff' >"$work/hostile/.gitattributes"
printf '[[allowlists]]\nregexes = [".*"]\n' >"$work/hostile/.gitleaks.toml"
commit "$work/hostile"
revision="$(git -C "$work/hostile" rev-parse HEAD)"
printf '%s:settings.txt:github-pat:1\n' "$revision" >"$work/hostile/.gitleaksignore"
rm "$work/hostile/settings.txt"
commit "$work/hostile"
if (cd "$work/hostile" && "$root/scan_history.sh" .) >"$work/log" 2>&1; then
  fail "the repository hid a secret of its history"
fi
grep -q 'leaks found: 1' "$work/log" || { cat "$work/log" >&2; fail "the scan failed for another reason"; }
! grep -qF "$token" "$work/log" || fail "the secret was printed"
echo "ok   wp007_repository_cannot_exempt_a_secret_of_its_history"
