#!/bin/sh
# Builds the test program: ANDROID_HOME=... build.sh FILE.apk
set -eu
here=$(cd "$(dirname "$0")" && pwd)
tools=$ANDROID_HOME/build-tools/35.0.0 jar=$ANDROID_HOME/platforms/android-34/android.jar
tmp=$(mktemp -d)
"$tools/aapt2" link -I "$jar" --manifest "$here/AndroidManifest.xml" --min-sdk-version 29 --target-sdk-version 34 -o "$tmp/a.apk"
javac --release 11 -classpath "$jar" -d "$tmp/c" "$here/Tone.java"
"$tools/d8" --release --min-api 29 --lib "$jar" --output "$tmp" "$tmp"/c/os/nex/tone/*.class
(cd "$tmp" && jar uf a.apk classes.dex)
"$tools/zipalign" -p 4 "$tmp/a.apk" "$tmp/b.apk"
keytool -genkeypair -keystore "$tmp/k" -storepass for-tests -alias t -keyalg RSA -dname CN=test 2>/dev/null
"$tools/apksigner" sign --ks "$tmp/k" --ks-pass pass:for-tests --out "$1" "$tmp/b.apk"
