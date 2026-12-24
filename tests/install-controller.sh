#!/usr/bin/env bash
# Installs one phone controller in a GitHub job, at the version and checksum these trials are pinned to.
# Usage: install-controller.sh phonedriver|agent-device
set -euo pipefail
case "$1" in
  phonedriver)
    version=0.2.1
    case "$(uname -s)-$(uname -m)" in
      Linux-x86_64) target=x86_64-unknown-linux-gnu sum=70fbacae4a7922162d2a815c16e605fb48a32c033724b9fcc90b32c08da1e8b7 ;;
      Darwin-arm64) target=aarch64-apple-darwin sum=c33476f7748ae57b4ef92d49a17811f8f8a45618d024811c71ed195da98f822a ;;
      Darwin-x86_64) target=x86_64-apple-darwin sum=d42f723439479c36219614effa0c0615072f10074a8ddd3e3847c517d940aeb5 ;;
      *) echo "no phonedriver is pinned for $(uname -s) $(uname -m)"; exit 1 ;;
    esac
    cd "$RUNNER_TEMP"
    curl -fsSL --retry 3 -o phonedriver.tar.gz "https://github.com/hridaya423/phonedriver/releases/download/v$version/phonedriver-$target.tar.gz"
    echo "$sum  phonedriver.tar.gz" | shasum -a 256 -c -
    tar -xzf phonedriver.tar.gz
    echo "$RUNNER_TEMP/phonedriver-$target" >> "$GITHUB_PATH"
    "$RUNNER_TEMP/phonedriver-$target/phonedriver" --version
    ;;
  agent-device)
    version=0.22.10
    npm install --global --silent "agent-device@$version"
    agent-device plugins add "@agent-device/replay@$version"
    agent-device --version
    ;;
  *) echo "no controller is called $1"; exit 1 ;;
esac
