#!/bin/sh
# Builds NEX Studio for Android 10 and newer: ANDROID_HOME=... build.sh [FOLDER]
# Needs the SDK packages platforms;android-34 and build-tools;35.0.0, a JDK (17 or newer) and rsvg-convert.
# Signs with NEX_APK_KEYSTORE (password in NEX_APK_PASSWORD, alias nex). Without it a throwaway key is made:
# good for a test, but Android refuses to update an app that was signed with another key.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../.." && pwd)
out=${1:-$root/output/apps}
mkdir -p "$out"
out=$(cd "$out" && pwd)
sdk=${ANDROID_HOME:?set ANDROID_HOME to the Android SDK}
tools=$sdk/build-tools/35.0.0
jar=$sdk/platforms/android-34/android.jar
version=$(sed -n 's/^NEX_VERSION=//p' "$root/scripts/common.sh")
code=$(echo "$version" | awk -F. '{print $1 * 10000 + $2 * 100 + $3}')
tmp=$(mktemp -d)
cp -r "$here/res" "$tmp/res"
mkdir -p "$tmp/res/drawable-xxxhdpi" "$tmp/classes" "$tmp/dex"
rsvg-convert -w 192 -h 192 "$root/branding/icons/NEX-Cyber/scalable/apps/nex-studio.svg" -o "$tmp/res/drawable-xxxhdpi/icon.png"
"$tools/aapt2" compile --dir "$tmp/res" -o "$tmp/res.zip"
"$tools/aapt2" link -I "$jar" --manifest "$here/AndroidManifest.xml" --java "$tmp/gen" --min-sdk-version 29 --target-sdk-version 34 \
    --version-code "$code" --version-name "$version" -o "$tmp/app.apk" "$tmp/res.zip"
javac -Xlint:all,-options -Werror --release 11 -classpath "$jar" -d "$tmp/classes" "$here"/src/os/nex/studio/*.java "$tmp"/gen/os/nex/studio/R.java
(cd "$tmp/classes" && jar cf "$tmp/classes.jar" .)
"$tools/d8" --release --min-api 29 --lib "$jar" --output "$tmp/dex" "$tmp/classes.jar"
(cd "$tmp/dex" && jar uf "$tmp/app.apk" classes.dex)
"$tools/zipalign" -p 4 "$tmp/app.apk" "$tmp/aligned.apk"
if [ -z "${NEX_APK_KEYSTORE:-}" ]; then
    NEX_APK_KEYSTORE=$tmp/test.p12 NEX_APK_PASSWORD=only-for-tests
    export NEX_APK_PASSWORD
    keytool -genkeypair -keystore "$NEX_APK_KEYSTORE" -storepass:env NEX_APK_PASSWORD -alias nex -keyalg RSA -keysize 3072 -validity 30 -dname "CN=NEX Studio test" 2>/dev/null
    echo "signed with a throwaway key, only for tests"
fi
"$tools/apksigner" sign --ks "$NEX_APK_KEYSTORE" --ks-key-alias nex --ks-pass env:NEX_APK_PASSWORD --out "$out/nex-studio-$version-android.apk" "$tmp/aligned.apk"
"$tools/apksigner" verify --verbose "$out/nex-studio-$version-android.apk" | head -4
ls -l "$out/nex-studio-$version-android.apk"
