plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.plugin.compose")
}

android {
    namespace = "local.orbit"
    compileSdk = 36
    defaultConfig {
        applicationId = "io.github.sbferdous.orbitlink"
        minSdk = 29
        targetSdk = 36
        versionCode = 8
        versionName = "0.2.0"
        // the Rust core is built for these; JNA's other phone types would only take space
        ndk { abiFilters += listOf("arm64-v8a", "armeabi-v7a", "x86_64") }
    }
    // Release key from the environment (CI secrets); the keystore itself never goes in the repo.
    // Without it, release builds fall back to the debug key so local builds still install.
    val keystore = System.getenv("ORBIT_KEYSTORE")?.let { file(it) }?.takeIf { it.exists() }
    signingConfigs {
        if (keystore != null) create("release") {
            storeFile = keystore
            storePassword = System.getenv("ORBIT_KEYSTORE_PASSWORD")
            keyAlias = System.getenv("ORBIT_KEY_ALIAS")?.ifEmpty { null } ?: "orbit-link"
            keyPassword = System.getenv("ORBIT_KEY_PASSWORD")?.ifEmpty { null } ?: System.getenv("ORBIT_KEYSTORE_PASSWORD")  // CI passes unset secrets as ""
        }
    }
    buildTypes {
        release {
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
            signingConfig = signingConfigs.getByName(if (keystore != null) "release" else "debug")
        }
    }
    buildFeatures { compose = true }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}

dependencies {
    val bom = platform("androidx.compose:compose-bom:2025.06.00")
    implementation(bom)
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.material:material-icons-extended")
    implementation("androidx.activity:activity-compose:1.10.1")
    implementation("androidx.lifecycle:lifecycle-runtime-compose:2.9.1")
    implementation("androidx.core:core-ktx:1.16.0")
    implementation("com.squareup.okhttp3:okhttp:4.12.0")
    implementation("com.journeyapps:zxing-android-embedded:4.3.0")
    implementation("net.java.dev.jna:jna:5.17.0@aar")  // loads the Rust core (UniFFI)  // QR pairing; free, no Google services needed
    testImplementation("junit:junit:4.13.2")
}

// The Rust core (../core) and its Kotlin glue, built before the app (needs Rust and cargo-ndk: core/android.sh).
val buildCore by tasks.registering(Exec::class) {
    val core = rootDir.resolve("../core")
    workingDir = core
    commandLine("sh", "android.sh")
    inputs.dir(core.resolve("src"))
    inputs.files(core.resolve("Cargo.toml"), core.resolve("Cargo.lock"), core.resolve("android.sh"))
    outputs.dirs("src/main/jniLibs", "src/main/java/uniffi")
}
tasks.named("preBuild") { dependsOn(buildCore) }
