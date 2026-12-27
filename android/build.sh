#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
TOOLS="$ROOT/tools"
JAVA_HOME="${JAVA_HOME:-$TOOLS/jdk}"
ANDROID_HOME="${ANDROID_HOME:-$TOOLS/android-sdk}"
BUILD_TOOLS="$ANDROID_HOME/build-tools/34.0.0"
ANDROID_JAR="$ANDROID_HOME/platforms/android-34/android.jar"
export PATH="$JAVA_HOME/bin:$PATH"
OUT="$ROOT/build"
GEN="$OUT/generated"
CLASSES="$OUT/classes"
DEX="$OUT/dex"

if [[ ! -x "$JAVA_HOME/bin/javac" ]]; then
  echo "JDK nao encontrado em $JAVA_HOME" >&2
  exit 1
fi
if [[ ! -f "$ANDROID_JAR" || ! -x "$BUILD_TOOLS/aapt2" ]]; then
  echo "Android SDK 34 nao encontrado em $ANDROID_HOME" >&2
  exit 1
fi

rm -rf "$OUT"
mkdir -p "$GEN" "$CLASSES" "$DEX"

"$BUILD_TOOLS/aapt2" compile --dir "$ROOT/app/src/main/res" -o "$OUT/res.zip"
"$BUILD_TOOLS/aapt2" link \
  -o "$OUT/chulapito-unsigned.apk" \
  -I "$ANDROID_JAR" \
  --manifest "$ROOT/app/src/main/AndroidManifest.xml" \
  --java "$GEN" \
  --min-sdk-version 26 \
  --target-sdk-version 34 \
  --version-code 3 \
  --version-name 1.2 \
  "$OUT/res.zip"

mapfile -t SOURCES < <(find "$ROOT/app/src/main/java" "$GEN" -name '*.java' | sort)
"$JAVA_HOME/bin/javac" \
  -encoding UTF-8 \
  -source 8 -target 8 \
  -classpath "$ANDROID_JAR" \
  -d "$CLASSES" \
  "${SOURCES[@]}"

"$BUILD_TOOLS/d8" \
  --lib "$ANDROID_JAR" \
  --min-api 26 \
  --output "$DEX" \
  $(find "$CLASSES" -name '*.class' | sort)

cp "$OUT/chulapito-unsigned.apk" "$OUT/chulapito-with-dex.apk"
(cd "$DEX" && zip -q "$OUT/chulapito-with-dex.apk" classes.dex)
"$BUILD_TOOLS/zipalign" -f 4 "$OUT/chulapito-with-dex.apk" "$OUT/chulapito-aligned.apk"

KEYSTORE="$ROOT/debug.keystore"
if [[ ! -f "$KEYSTORE" ]]; then
  "$JAVA_HOME/bin/keytool" -genkeypair -v \
    -keystore "$KEYSTORE" \
    -storepass android \
    -keypass android \
    -alias chulapito-debug \
    -keyalg RSA -keysize 2048 -validity 10000 \
    -dname "CN=Chulapito Debug, OU=Personal, O=Local, L=Local, ST=BR, C=BR" >/dev/null
fi

"$BUILD_TOOLS/apksigner" sign \
  --ks "$KEYSTORE" \
  --ks-pass pass:android \
  --key-pass pass:android \
  --out "$ROOT/Chulapito.apk" \
  "$OUT/chulapito-aligned.apk"

"$BUILD_TOOLS/apksigner" verify --verbose "$ROOT/Chulapito.apk"
"$BUILD_TOOLS/aapt2" dump badging "$ROOT/Chulapito.apk" | head -20
ls -lh "$ROOT/Chulapito.apk"
sha256sum "$ROOT/Chulapito.apk"
