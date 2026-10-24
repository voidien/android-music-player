plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

// Each GitHub Actions build gets a higher version number, so Android installs it as an update.
val build = (System.getenv("GITHUB_RUN_NUMBER") ?: "1").toInt()

android {
    namespace = "app.encore.android"
    compileSdk = 35

    defaultConfig {
        applicationId = "app.encore.android"
        minSdk = 26
        targetSdk = 35
        versionCode = build
        versionName = "1.0.$build"
    }

    signingConfigs {
        // A fixed key, so every new APK installs over the last one. Set ENCORE_KEYSTORE (a path)
        // and ENCORE_KEYSTORE_PASSWORD to sign with your own key instead.
        create("release") {
            storeFile = file(System.getenv("ENCORE_KEYSTORE") ?: "encore-release.jks")
            storePassword = System.getenv("ENCORE_KEYSTORE_PASSWORD") ?: "encore-sideload"
            keyAlias = System.getenv("ENCORE_KEY_ALIAS") ?: "encore"
            keyPassword = System.getenv("ENCORE_KEYSTORE_PASSWORD") ?: "encore-sideload"
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            signingConfig = signingConfigs.getByName("release")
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
}

dependencies {
    val media3 = "1.5.1"
    implementation("androidx.media3:media3-exoplayer:$media3")
    implementation("androidx.media3:media3-session:$media3")
    implementation("androidx.media3:media3-datasource:$media3")
    implementation("androidx.media3:media3-database:$media3")
    implementation("androidx.core:core-ktx:1.15.0")
    implementation("androidx.webkit:webkit:1.12.1")
    implementation("com.google.android.gms:play-services-cast-framework:21.5.0")   // Chromecast
    implementation("androidx.mediarouter:mediarouter:1.7.0")
    implementation("androidx.appcompat:appcompat:1.7.0")   // (the device chooser's dialog is built on it)
    implementation("androidx.credentials:credentials:1.3.0")   // passkeys (Android's own sheet)
    implementation("androidx.credentials:credentials-play-services-auth:1.3.0")   // ... before Android 14
    implementation("com.google.guava:guava:33.3.1-android")
}
