#!/bin/sh
set -eu

at_least() {
  if [ -n "$1" ] && [ "$2" != - ] && dpkg --compare-versions "$1" ge "$2"; then echo yes; else echo no; fi
}

apt-get update -qq >&2
while [ "$#" -gt 0 ]; do
  name="$1" pinned="$2" fixed="$3"
  shift 3
  installed="$(dpkg-query --show --showformat '${db:Status-Status} ${source:Version}\n' "$name" 2>/dev/null |
    sed -n 's/^installed //p')"
  candidate="$(apt-cache policy "$name" | sed -n 's/^  Candidate: //p')"
  [ "$candidate" != "(none)" ] || candidate=""
  source=""
  if [ -n "$candidate" ]; then
    source="$(apt-cache show --no-all-versions "$name=$candidate" | sed -n 's/^Source: .* (\(.*\))$/\1/p')"
  fi
  pin_fixed=no
  [ -n "$source" ] || pin_fixed="$(at_least "${pinned#-}" "$fixed")"
  newer="$(at_least "$candidate" "$pinned")"
  [ "$candidate" != "$pinned" ] || newer=no
  printf '%s|%s|%s|%s|%s|%s|%s\n' "$name" "$fixed" "$candidate" "$newer" \
    "$(at_least "$installed" "$fixed")" "$(at_least "${source:-$candidate}" "$fixed")" "$pin_fixed"
done
