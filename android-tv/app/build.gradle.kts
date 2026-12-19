plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

// Each published build gets a higher version number, so Android installs it as an update: ENCORE_BUILD (set by
// tools/publish_apk.sh, one above the build published last), else the CI run number; plain local builds are 1.
val build = (System.getenv("ENCORE_BUILD") ?: System.getenv("GITHUB_RUN_NUMBER") ?: "1").toInt()
// Release signing key: a GitHub secret, decoded to a file by the workflow (never in git).
// Without it (feature branches, local builds) the release build is left unsigned.
val keystore = System.getenv("ENCORE_TV_KEYSTORE")?.let { file(it) }?.takeIf { it.exists() }

// The web addresses this app opens (app-links.txt: one host name per line): written into the manifest as app links, which
// Android verifies against the server's /.well-known/assetlinks.json (the app's certificate is published there once an
// admin has signed in on the app). Two at most; none: a placeholder that never resolves.
val linkHosts = file("app-links.txt").takeIf { it.exists() }?.readLines()?.map { it.substringBefore('#').trim() }?.filter { it.isNotEmpty() }.orEmpty()

android {
    namespace = "app.encore.tv"
    compileSdk = 36

    defaultConfig {
        applicationId = "app.encore.tv"
        minSdk = 26
        targetSdk = 36
        versionCode = build
        versionName = "1.0.$build"
        manifestPlaceholders["appLinkHost1"] = linkHosts.getOrElse(0) { "app-links.invalid" }
        manifestPlaceholders["appLinkHost2"] = linkHosts.getOrElse(1) { linkHosts.getOrElse(0) { "app-links.invalid" } }
    }

    signingConfigs {
        if (keystore != null) {
            create("release") {
                storeFile = keystore
                storePassword = System.getenv("ENCORE_TV_KEYSTORE_PASSWORD")
                keyAlias = System.getenv("ENCORE_TV_KEY_ALIAS") ?: "encoretv"
                keyPassword = System.getenv("ENCORE_TV_KEY_PASSWORD") ?: System.getenv("ENCORE_TV_KEYSTORE_PASSWORD")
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
    testOptions {
        unitTests.isReturnDefaultValues = true   // (plain-Kotlin tests: SoundDspTest)
    }
    // the player underneath both apps (the music app's too): android-shared/player; its tests run here
    sourceSets["main"].java.srcDir("../../android-shared/player")
    sourceSets["test"].java.srcDir("../../android-shared/player-test")
}

dependencies {
    val media3 = "1.8.0"
    implementation("androidx.media3:media3-exoplayer:$media3")
    implementation("androidx.media3:media3-exoplayer-dash:$media3")
    implementation("androidx.media3:media3-exoplayer-hls:$media3")   // live streams
    implementation("androidx.media3:media3-session:$media3")
    implementation("androidx.media3:media3-ui:$media3")
    implementation("androidx.media3:media3-datasource:$media3")
    implementation("androidx.core:core-ktx:1.15.0")
    implementation("androidx.work:work-runtime-ktx:2.9.1")   // alerts on phones: about hourly (Alerts.kt)
    implementation("org.unifiedpush.android:connector:3.0.10")   // nudges through the phone's ntfy app (PushNudges.kt; 3.0.x: Kotlin 2.0)
    implementation("androidx.tvprovider:tvprovider:1.1.0")   // the TV home screen's Play Next row (WatchNext.kt)
    implementation("androidx.webkit:webkit:1.12.1")
    implementation("com.google.android.gms:play-services-cast-framework:21.5.0")   // Chromecast
    implementation("androidx.mediarouter:mediarouter:1.7.0")
    implementation("androidx.appcompat:appcompat:1.7.0")   // (the device chooser's dialog is built on it)
    implementation("com.google.android.material:material:1.12.0")   // Material 3 dialogs and colours (themes.xml)
    implementation("androidx.credentials:credentials:1.3.0")   // passkeys (Android's own sheet)
    implementation("androidx.credentials:credentials-play-services-auth:1.3.0")   // ... before Android 14
    implementation("com.google.guava:guava:33.3.1-android")
    testImplementation("junit:junit:4.13.2")   // the Sound tools' maths (src/test)
}
