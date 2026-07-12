plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.plugin.compose")
    id("org.jetbrains.kotlin.plugin.serialization")
}

val releaseKeystore = rootProject.file("streamworks-release.jks")
val releaseStorePassword = providers.gradleProperty("STREAMWORKS_STORE_PASSWORD").orNull
val releaseKeyAlias = providers.gradleProperty("STREAMWORKS_KEY_ALIAS").orNull
val releaseKeyPassword = providers.gradleProperty("STREAMWORKS_KEY_PASSWORD").orNull

android {
    namespace = "com.streamworks.android"
    compileSdk = 36

    signingConfigs {
        create("releaseLocal") {
            storeFile = releaseKeystore
            // Credenciais locais/CI são validadas somente nas tasks que geram
            // artefatos release; builds debug continuam independentes delas.
            storePassword = releaseStorePassword
            keyAlias = releaseKeyAlias
            keyPassword = releaseKeyPassword
        }
    }

    defaultConfig {
        applicationId = "com.streamworks.android"
        minSdk = 26
        targetSdk = 36
        versionCode = 2
        versionName = "1.0.0"

    }

    buildFeatures {
        buildConfig = true
        compose = true
    }

    buildTypes {
        release {
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro",
            )
            if (releaseKeystore.exists()) {
                val cfg = signingConfigs.getByName("releaseLocal")
                signingConfig = cfg
            }
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    kotlin {
        compilerOptions {
            jvmTarget.set(org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17)
        }
    }

    packaging {
        resources {
            excludes += "/META-INF/{AL2.0,LGPL2.1}"
        }
    }
}

tasks.configureEach {
    if (name in setOf("assembleRelease", "bundleRelease", "packageRelease", "signReleaseBundle")) {
        doFirst {
            check(releaseKeystore.isFile) {
                "Build release exige android/streamworks-release.jks. " +
                    "Provisione o keystore localmente ou pela variável protegida do CI."
            }
            check(releaseStorePassword != null && releaseKeyAlias != null && releaseKeyPassword != null) {
                "Build release exige STREAMWORKS_STORE_PASSWORD, STREAMWORKS_KEY_ALIAS e " +
                    "STREAMWORKS_KEY_PASSWORD (por exemplo, em ~/.gradle/gradle.properties)."
            }
        }
    }
}

dependencies {
    implementation(platform("androidx.compose:compose-bom:2026.05.01"))
    implementation("androidx.core:core-splashscreen:1.0.1")
    implementation("androidx.activity:activity-compose:1.13.0")
    implementation("androidx.compose.foundation:foundation")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.material:material-icons-extended")
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.ui:ui-tooling-preview")
    implementation("androidx.lifecycle:lifecycle-viewmodel-compose:2.10.0")
    implementation("androidx.lifecycle:lifecycle-runtime-compose:2.10.0")

    // Player — HLS, MPEG-TS, DASH sem DRM e progressivo.
    implementation("androidx.media3:media3-exoplayer:1.10.1")
    implementation("androidx.media3:media3-exoplayer-hls:1.10.1")
    implementation("androidx.media3:media3-exoplayer-dash:1.10.1")
    implementation("androidx.media3:media3-datasource-okhttp:1.10.1")
    implementation("androidx.media3:media3-ui:1.10.1")
    implementation("androidx.media3:media3-session:1.10.1")
    implementation("androidx.media3:media3-cast:1.10.1")
    implementation("androidx.leanback:leanback:1.2.0")
    implementation("androidx.mediarouter:mediarouter:1.7.0")
    implementation("com.google.android.gms:play-services-cast-framework:22.2.0")

    // Rede + serialização + imagens.
    implementation("com.squareup.okhttp3:okhttp:4.12.0")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.11.0")
    implementation("org.jetbrains.kotlinx:kotlinx-serialization-json:1.9.0")
    implementation("io.coil-kt.coil3:coil-compose:3.4.0")
    implementation("io.coil-kt.coil3:coil-network-okhttp:3.4.0")

    debugImplementation("androidx.compose.ui:ui-tooling")

    testImplementation("junit:junit:4.13.2")
}
