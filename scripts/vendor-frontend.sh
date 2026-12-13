#!/usr/bin/env bash
# Re-vendor the two third-party browser libraries the UI uses, verifying the
# npm registry's sha512 integrity against the values pinned below.
#
# Why vendor instead of a CDN: a strict CSP (script-src 'self'), no third-party
# request on page load (privacy, availability), and the exact bytes are
# reviewable in git. Bump a version by updating VERSION + INTEGRITY together
# (from `npm view <pkg>@<version> dist.integrity`).
set -euo pipefail

DEST="$(cd "$(dirname "$0")/.." && pwd)/kubeinspector/static/vendor"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

fetch() {  # name version integrity path-in-tarball output-file
  local name=$1 version=$2 integrity=$3 inner=$4 out=$5
  local tgz="$WORK/$name.tgz"
  curl -fsSL "https://registry.npmjs.org/$name/-/$name-$version.tgz" -o "$tgz"
  local actual="sha512-$(openssl dgst -sha512 -binary "$tgz" | base64 -w0)"
  if [[ "$actual" != "$integrity" ]]; then
    echo "integrity mismatch for $name@$version" >&2; exit 1
  fi
  mkdir -p "$WORK/$name"
  tar -xzf "$tgz" -C "$WORK/$name"
  cp "$WORK/$name/package/$inner" "$DEST/$out"
  echo "$name@$version -> $out ($(sha256sum "$DEST/$out" | cut -d' ' -f1))"
}

mkdir -p "$DEST"
fetch dompurify 3.5.1 \
  'sha512-9fRTM0QJhaSDzR2y4Ym59AW3J3wvNIsQrFQmDilCsExEA/Daks2t5UXh75tE38PB7v8S2/3+JP1UT89Zo9YvEg==' \
  dist/purify.min.js purify.min.js
fetch marked 18.4.1 \
  'sha512-t0LCLuEv9HH38OZDnLhwUQZ/bwCeg0tK8eY3ssZHKEtiYW0nS5CKWqwETSt/pP6OC46Zwa26S1m5bwbjKTJgPA==' \
  lib/marked.umd.js marked.umd.js
