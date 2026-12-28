plugins {
    id("com.android.test")
    id("androidx.baselineprofile")
}

android {
    namespace = "com.streamworks.benchmark"
    compileSdk { version = release(37) { minorApiLevel = 2 } }
    targetProjectPath = ":app"
    defaultConfig {
        minSdk = 24
        targetSdk = 37
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
    }
}

baselineProfile { useConnectedDevices = true }

dependencies {
    implementation("androidx.test.ext:junit:1.3.0")
    implementation("androidx.test:runner:1.7.0")
    implementation("androidx.test.uiautomator:uiautomator:2.4.1")
    implementation("androidx.benchmark:benchmark-macro-junit4:1.5.0")
}

// Mesmo ajuste de ../app/build.gradle.kts: este módulo tem lint próprio e
// ferramentas de medição com advisories abertos. Nada daqui vai para o APK.
dependencies {
    constraints {
        implementation("com.squareup.wire:wire-runtime:6.4.5") {
            because("advisory de wire-runtime <= 6.4.4 (alerta Dependabot #10)")
        }
        listOf(
            "com.google.guava:guava:33.8.0-jre",
            "org.bouncycastle:bcprov-jdk18on:1.87",
            "org.bouncycastle:bcpkix-jdk18on:1.87",
            "org.bouncycastle:bcutil-jdk18on:1.87",
            "org.apache.commons:commons-lang3:3.22.0",
            "org.apache.httpcomponents:httpclient:4.5.14",
        ).forEach { coordinate ->
            add("androidLintTool", coordinate) {
                because("advisories nas dependências do lint do AGP (#1, #2, #5, #6, #7, #9 e #11)")
            }
        }
    }
}
