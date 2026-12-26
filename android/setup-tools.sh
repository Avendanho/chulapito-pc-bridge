#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
TOOLS="$ROOT/tools"
mkdir -p "$TOOLS/android-sdk/cmdline-tools/latest" "$TOOLS/android-sdk/platforms" "$TOOLS/android-sdk/build-tools"
cd "$TOOLS"

if [[ ! -x jdk/bin/javac ]]; then
  curl -L --fail -o jdk.tar.gz 'https://api.adoptium.net/v3/binary/latest/17/ga/linux/x64/jdk/hotspot/normal/eclipse'
  mkdir -p jdk
  tar -xzf jdk.tar.gz -C jdk --strip-components=1
fi

if [[ ! -d android-sdk/cmdline-tools/latest/cmdline-tools ]]; then
  curl -L --fail -o cmdtools.zip 'https://dl.google.com/android/repository/commandlinetools-linux-11076708_latest.zip'
  unzip -q -o cmdtools.zip -d android-sdk/cmdline-tools/latest
fi

if [[ ! -f android-sdk/platforms/android-34/android.jar ]]; then
  curl -L --fail -o platform.zip 'https://dl.google.com/android/repository/platform-34-ext7_r03.zip'
  rm -rf /tmp/chulapito-platform
  unzip -q -o platform.zip -d /tmp/chulapito-platform
  cp -r /tmp/chulapito-platform/android-34 android-sdk/platforms/
fi

if [[ ! -x android-sdk/build-tools/34.0.0/aapt2 ]]; then
  curl -L --fail -o build-tools.zip 'https://dl.google.com/android/repository/build-tools_r34-linux.zip'
  rm -rf /tmp/chulapito-buildtools
  unzip -q -o build-tools.zip -d /tmp/chulapito-buildtools
  cp -r /tmp/chulapito-buildtools/android-14 android-sdk/build-tools/34.0.0
fi

if [[ ! -x android-sdk/platform-tools/adb ]]; then
  curl -L --fail -o platform-tools.zip 'https://dl.google.com/android/repository/platform-tools-latest-linux.zip'
  unzip -q -o platform-tools.zip -d android-sdk
fi

jdk/bin/java -version
echo "Ferramentas prontas em $TOOLS"
