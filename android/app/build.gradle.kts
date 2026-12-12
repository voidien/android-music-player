plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

// Each published build gets a higher version number, so Android installs it as an update: ENCORE_BUILD (set by
// tools/publish_apk.sh, one above the build published last), else the CI run number; plain local builds are 1.
val build = (System.getenv("ENCORE_BUILD") ?: System.getenv("GITHUB_RUN_NUMBER") ?: "1").toInt()

// The web addresses this app opens (app-links.txt: one host name per line): written into the manifest as app links, which
// Android verifies against the server's /.well-known/assetlinks.json (the app's certificate is published there once an
// admin has signed in on the app). Two at most; none: a placeholder that never resolves.
val linkHosts = file("app-links.txt").takeIf { it.exists() }?.readLines()?.map { it.substringBefore('#').trim() }?.filter { it.isNotEmpty() }.orEmpty()

val keystore = System.getenv("ENCORE_KEYSTORE")?.let { file(it) }?.takeIf { it.exists() }

android {
    namespace = "app.encore.android"
    compileSdk = 36

    defaultConfig {
        applicationId = "app.encore.android"
        minSdk = 26
        targetSdk = 36
        versionCode = build
        versionName = "1.0.$build"
        manifestPlaceholders["appLinkHost1"] = linkHosts.getOrElse(0) { "app-links.invalid" }
        manifestPlaceholders["appLinkHost2"] = linkHosts.getOrElse(1) { linkHosts.getOrElse(0) { "app-links.invalid" } }
    }

    signingConfigs {
        // The release key lives outside the repo (the old one was committed, and the repo went public on 2026-12-12):
        // ENCORE_KEYSTORE (a path) and ENCORE_KEYSTORE_PASSWORD, which tools/publish_apk.sh sets. Without them a
        // release build is unsigned; every published build must keep one key, or phones can't update over the app.
        if (keystore != null) {
            create("release") {
                storeFile = keystore
                storePassword = System.getenv("ENCORE_KEYSTORE_PASSWORD")
                keyAlias = System.getenv("ENCORE_KEY_ALIAS") ?: "encore"
                keyPassword = System.getenv("ENCORE_KEY_PASSWORD") ?: System.getenv("ENCORE_KEYSTORE_PASSWORD")
            }
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            if (keystore != null) signingConfig = signingConfigs.getByName("release")
        }
        debug {
            applicationIdSuffix = ".debug"
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }
    buildFeatures {
        buildConfig = true
    }
    // the player underneath both apps (Encore TV's too): android-shared/player
    sourceSets["main"].java.srcDir("../../android-shared/player")
}

dependencies {
    val media3 = "1.8.0"   // (the same as Encore TV's: one player underneath both apps)
    implementation("androidx.media3:media3-exoplayer:$media3")
    implementation("androidx.media3:media3-session:$media3")
    implementation("androidx.media3:media3-datasource:$media3")
    implementation("androidx.media3:media3-database:$media3")
    implementation("androidx.core:core-ktx:1.15.0")
    implementation("androidx.webkit:webkit:1.12.1")
    implementation("com.google.android.gms:play-services-cast-framework:21.5.0")   // Chromecast
    implementation("androidx.mediarouter:mediarouter:1.7.0")
    implementation("androidx.appcompat:appcompat:1.7.0")   // (the device chooser's dialog is built on it)
    implementation("com.google.android.material:material:1.12.0")   // Material 3 dialogs and colours (themes.xml)
    implementation("androidx.credentials:credentials:1.3.0")   // passkeys (Android's own sheet)
    implementation("androidx.credentials:credentials-play-services-auth:1.3.0")   // ... before Android 14
    implementation("com.google.guava:guava:33.3.1-android")
}
