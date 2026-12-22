#!/bin/sh
# Builds the Rust core for the Android app: the library into jniLibs, the Kotlin glue into java/uniffi.
set -e
export PATH="$HOME/.cargo/bin:$PATH"
cd "$(dirname "$0")"
export ANDROID_NDK_HOME="${ANDROID_NDK_HOME:-$HOME/Android/Sdk/ndk/28.2.13676358}"
app=../android/app/src/main
nice cargo ndk -t arm64-v8a -t armeabi-v7a -t x86_64 -P 29 -o "$app/jniLibs" build --release --lib
rm -f "$app"/jniLibs/*/libiroh*.so  # iroh also builds its own copies; the core already contains it
cargo build --features bindgen  # the phone libraries are stripped, so the glue is read from this unstripped copy
./target/debug/uniffi-bindgen generate --library target/debug/liborbit_core.so --language kotlin --no-format --out-dir "$app/java"
