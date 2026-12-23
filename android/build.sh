#!/usr/bin/env bash
# Builds the phone widget: android/build.sh <version number> <keystore> [aapt2 link options]
# Password in $KEY_PASS. No Gradle: the widget has no libraries, so Android's own tools are enough.
set -euo pipefail
cd "$(dirname "$0")"
CODE=$1; KEYS=$2; shift 2
BT=$(ls -d "$ANDROID_HOME"/build-tools/*/ | grep -E '/[0-9.]+/$' | sort -V | tail -1)
JAR=$(ls "$ANDROID_HOME"/platforms/*/android.jar | grep -E '/android-3[4-9](\.[0-9]+)?/' | sort -V | tail -1)  # no betas
echo "build-tools: $BT  platform: $JAR"
rm -rf out; mkdir -p out/gen out/classes out/dex
"$BT/aapt2" compile --dir res -o out/res.zip
"$BT/aapt2" link out/res.zip -I "$JAR" --manifest AndroidManifest.xml --java out/gen --min-sdk-version 31 --target-sdk-version 34 \
  --version-code "$CODE" --version-name "1.$CODE" -o out/raw.apk "$@"
javac -nowarn --release 11 -cp "$JAR" -d out/classes $(find src out/gen -name '*.java')
"$BT/d8" --release --min-api 31 --lib "$JAR" --output out/dex $(find out/classes -name '*.class')
(cd out/dex && zip -q ../raw.apk classes.dex)
"$BT/zipalign" -f 4 out/raw.apk out/aligned.apk
"$BT/apksigner" sign --ks "$KEYS" --ks-pass env:KEY_PASS --out out/hehe-widget.apk out/aligned.apk
"$BT/apksigner" verify --print-certs out/hehe-widget.apk | head -2
