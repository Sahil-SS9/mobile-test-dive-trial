#!/usr/bin/env bash
# Builds Tiny Todo with its bug, and every other version that a re-test has to tell apart.
# Usage: build-planted.sh android|ios <folder>
set -euo pipefail
platform=$1 to=$PWD/$2
versions="bug false-fix fix returned crash crash-early covered items"
mkdir -p "$to"
for version in $versions; do
  if [ "$version" != bug ]; then git apply "tests/$version.patch"; fi
  for attempt in 1 2 3; do # Maven Central sometimes answers "too many requests"
    if bash "scripts/build/$platform.sh" demo-app expo; then break; fi
    if [ "$attempt" = 3 ]; then tail -60 results/build-*.log; exit 1; fi
    sleep 60
  done
  if [ "$version" != bug ]; then git apply -R "tests/$version.patch"; fi
  if [ "$platform" = android ]; then
    mv app.apk "$to/$version.apk"
    code=$(unzip -p "$to/$version.apk" assets/index.android.bundle | shasum -a 256)
  else
    mv app-ios.tgz "$to/$version.tgz" # an archive keeps the files runnable
    code=$(tar xzOf "$to/$version.tgz" "$(tar tzf "$to/$version.tgz" | grep -m1 '/main.jsbundle$')" | shasum -a 256)
  fi
  echo "${code%% *} $version" | tee -a "$to/code.txt"
done
# A patch that stayed, or never went in, would make one version prove what another one should.
[ "$(cut -d' ' -f1 "$to/code.txt" | sort -u | wc -l)" -eq "$(wc -w <<< "$versions")" ] || { echo "two versions are the same"; exit 1; }
(cd "$to" && shasum -a 256 -- *.apk *.tgz 2> /dev/null > SHA256SUMS || true; cat SHA256SUMS)
