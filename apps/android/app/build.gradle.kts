import java.net.URI
import java.net.URISyntaxException

plugins {
    id("com.android.application")
    id("androidx.baselineprofile")
    id("org.jetbrains.kotlin.plugin.compose")
    id("org.jetbrains.kotlin.plugin.serialization")
    id("jacoco")
}

val releaseKeystore = rootProject.file("streamworks-release.jks")
val releaseStorePassword = providers.gradleProperty("STREAMWORKS_STORE_PASSWORD").orNull
val releaseKeyAlias = providers.gradleProperty("STREAMWORKS_KEY_ALIAS").orNull
val releaseKeyPassword = providers.gradleProperty("STREAMWORKS_KEY_PASSWORD").orNull
val rawCatalogUrl = providers.gradleProperty("streamworksCatalogUrl").orNull.orEmpty().trim()

/**
 * M2-RELEASE-CONFIG: recusa semente de endpoint inutilizável.
 *
 * Vazio é o modo standalone, legítimo — a URL é configurável no app desde o
 * M2-ENDPOINT. Já um `127.0.0.1` ou uma credencial embutida produziriam um
 * release que nunca conecta, e a causa só apareceria no dispositivo. A
 * validação vive aqui, e não num script externo, porque é aqui que a
 * propriedade é lida e porque a imagem Android do CI não tem Python.
 */
fun rejectCatalogSeed(value: String): String? {
    if (value.isEmpty()) return null
    val uri: URI = try {
        URI(value)
    } catch (_: URISyntaxException) {
        return "URL malformada"
    }
    val scheme = uri.scheme?.lowercase()
    if (scheme != "http" && scheme != "https") return "esquema não suportado: $scheme"
    val host = uri.host?.lowercase() ?: return "host ausente"
    if (!uri.userInfo.isNullOrBlank()) return "credencial embutida"
    if (host in setOf("127.0.0.1", "localhost", "::1", "10.0.2.2")) {
        return "$host não existe no dispositivo do usuário"
    }
    if (!uri.query.isNullOrBlank() || !uri.fragment.isNullOrBlank()) {
        return "deve ser só o endereço base"
    }
    return null
}

rejectCatalogSeed(rawCatalogUrl)?.let { reason ->
    throw GradleException("streamworksCatalogUrl inválida: $reason")
}

val publishedCatalogUrl = rawCatalogUrl
    .replace("\\", "\\\\")
    .replace("\"", "\\\"")

android {
    namespace = "com.streamworks.android"
    // O Compose 1.13 exige compilar contra a API 37.1 ou mais nova; usamos a
    // 37.2, plataforma estável mais recente. O targetSdk segue em 37, então o
    // comportamento em runtime não muda.
    compileSdk {
        version = release(37) {
            minorApiLevel = 2
        }
    }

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
        // Android 7.0 (API 24): caixas de TV baratas (RK322x, Amlogic S905)
        // ainda saem de fábrica com 7.x. Plano e riscos em
        // docs/platforms/android-tv-plan.md; o lint NewApi barra regressões.
        minSdk = 24
        targetSdk = 37
        versionCode = 61
        versionName = "1.28.0"
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
        // URL opcional do Control Room na LAN. Sem ela, o app continua
        // standalone e sincroniza as fontes embarcadas.
        buildConfigField("String", "STREAMWORKS_CATALOG_URL", "\"$publishedCatalogUrl\"")

    }

    buildFeatures {
        buildConfig = true
        compose = true
    }

    buildTypes {
        debug {
            // Pacote próprio para o debug conviver com o release no mesmo
            // aparelho (Moto G7: release do dia a dia e debug de
            // desenvolvimento). Assinaturas diferentes no mesmo pacote fazem o
            // `install -r` falhar com INSTALL_FAILED_UPDATE_INCOMPATIBLE, e
            // desinstalar apaga favoritos, histórico e token. Nome e atalhos
            // do debug ficam em src/debug/res.
            applicationIdSuffix = ".debug"
            versionNameSuffix = "-debug"
            enableUnitTestCoverage = true
            // Os testes instrumentados (D-pad, ficha, PiP) são os que exercitam
            // a UI Compose; sem isto a cobertura só via a JVM (COV-10).
            enableAndroidTestCoverage = true
        }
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

    // Testes de tela que valem nos dois lugares: na JVM, com o Robolectric, em
    // todo PR; e no emulador ou aparelho, com a janela e as teclas de verdade.
    sourceSets {
        named("test") { kotlin.directories += "src/sharedTest/java" }
        named("androidTest") { kotlin.directories += "src/sharedTest/java" }
    }

    testOptions {
        unitTests {
            // Strings, tema e manifesto de verdade para as telas (COV-09).
            isIncludeAndroidResources = true
            // As classes rodam em processos separados: a suíte inteira num só
            // passava de cinco minutos. O teto poupa a memória do aparelho de trabalho.
            all { it.maxParallelForks = (Runtime.getRuntime().availableProcessors() / 2).coerceIn(1, 4) }
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_26
        targetCompatibility = JavaVersion.VERSION_26
    }

    kotlin {
        compilerOptions {
            jvmTarget.set(org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_26)
        }
    }

    packaging {
        resources {
            excludes += "/META-INF/{AL2.0,LGPL2.1}"
        }
        jniLibs {
            // A lib nativa do androidx.graphics:graphics-path já é publicada
            // stripped (9,9 KiB, `readelf` sem .symtab nem .debug_*). Sem NDK
            // instalado o AGP não encontra o llvm-strip e emite "Unable to
            // strip ... packaging them as they are" a cada build, um aviso que
            // não corresponde a nenhum símbolo real e mascara avisos novos.
            // Declarar a lib aqui pula a tentativa em vez de exigir ~2 GiB de
            // NDK em toda máquina e runner só para não fazer nada.
            keepDebugSymbols += "**/libandroidx.graphics.path.so"
        }
    }
}

// O Robolectric carrega as classes do app por um classloader próprio, sem local
// de origem, e o JaCoCo as descarta por padrão: os testes de tela passavam e a
// cobertura não mudava. As classes internas do JDK não podem ser instrumentadas.
tasks.withType<Test>().configureEach {
    extensions.findByType<JacocoTaskExtension>()?.apply {
        isIncludeNoLocationClasses = true
        excludes = listOf("jdk.internal.*")
    }
}

dependencies {
    implementation(platform("androidx.compose:compose-bom:2026.12.00"))
    implementation("androidx.core:core-splashscreen:1.2.0")
    implementation("androidx.activity:activity-compose:1.13.0")
    implementation("androidx.compose.foundation:foundation")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.material:material-icons-extended")
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.ui:ui-tooling-preview")
    implementation("androidx.lifecycle:lifecycle-viewmodel-compose:2.11.1")
    implementation("androidx.lifecycle:lifecycle-runtime-compose:2.11.1")
    implementation("androidx.security:security-crypto:1.1.0")

    // Player — HLS, MPEG-TS, DASH sem DRM e progressivo.
    implementation("androidx.media3:media3-exoplayer:1.11.1")
    implementation("androidx.media3:media3-exoplayer-hls:1.11.1")
    implementation("androidx.media3:media3-exoplayer-dash:1.11.1")
    implementation("androidx.media3:media3-datasource-okhttp:1.11.1")
    implementation("androidx.media3:media3-ui:1.11.1")
    implementation("androidx.media3:media3-ui-compose:1.11.1")
    implementation("androidx.media3:media3-session:1.11.1")
    implementation("androidx.media3:media3-cast:1.11.1")
    implementation("androidx.profileinstaller:profileinstaller:1.4.1")
    baselineProfile(project(":baselineprofile"))
    implementation("androidx.fragment:fragment-ktx:1.9.1")
    implementation("androidx.mediarouter:mediarouter:1.9.0")
    implementation("com.google.android.gms:play-services-cast-framework:23.0.0")

    // Rede + serialização + imagens.
    implementation("com.squareup.okhttp3:okhttp:5.5.1")
    // Só o gerador do QR de instalação na TV, sem câmera nem leitor.
    implementation("io.nayuki:qrcodegen:1.8.0")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.11.0")
    implementation("org.jetbrains.kotlinx:kotlinx-serialization-json:1.13.0")
    implementation("io.coil-kt.coil3:coil-compose:3.7.0")
    implementation("io.coil-kt.coil3:coil-network-okhttp:3.7.0")

    debugImplementation("androidx.compose.ui:ui-tooling")

    testImplementation("junit:junit:4.13.2")
    // T3-REPO: servidor HTTP local para o cliente do catálogo publicado
    // (mesma versão do okhttp de produção; sem rede externa nos testes).
    testImplementation("com.squareup.okhttp3:mockwebserver3:5.5.1")
    // COV-09: ViewModels, player e telas Compose dependem do framework. O
    // Robolectric os roda na JVM, sem emulador; nada disto vai para o APK.
    testImplementation("org.robolectric:robolectric:4.18.1")
    testImplementation("androidx.test.ext:junit-ktx:1.3.0")
    testImplementation(platform("androidx.compose:compose-bom:2026.12.00"))
    testImplementation("androidx.compose.ui:ui-test-junit4")
    androidTestImplementation("androidx.test:core-ktx:1.7.0")
    androidTestImplementation("androidx.test.ext:junit-ktx:1.3.0")
    androidTestImplementation("androidx.test:runner:1.7.0")
    androidTestImplementation("androidx.test:rules:1.7.0")
    // ATV-10: servidor HTTPS local com CA de teste, no aparelho, para provar que
    // as âncoras embarcadas não abrem confiança para qualquer CA.
    androidTestImplementation("com.squareup.okhttp3:mockwebserver3:5.5.1")
    androidTestImplementation("com.squareup.okhttp3:okhttp-tls:5.5.1")
    // ui-test-junit4 ainda puxa espresso 3.5, que chama InputManager.getInstance
    // (removido na API 37) e derruba todo teste instrumentado no emulador.
    androidTestImplementation("androidx.test.espresso:espresso-core:3.7.0")
    androidTestImplementation(platform("androidx.compose:compose-bom:2026.12.00"))
    androidTestImplementation("androidx.compose.ui:ui-test-junit4")
    debugImplementation("androidx.compose.ui:ui-test-manifest")
}

// Versões corrigidas para dependências transitivas com advisory aberto.
// - guava: o media3-common traz 33.3.1-android para dentro do APK (alerta #9).
// - androidLintTool: o lint do AGP roda com guava, Bouncy Castle,
//   commons-lang3 e httpclient antigos (alertas #1, #2, #5, #6 e #7). Não vai
//   para o APK, mas aparece no grafo de dependências.
// As constraints só sobem versões; o classpath de build tem o mesmo ajuste em
// ../build.gradle.kts.
dependencies {
    constraints {
        implementation("com.google.guava:guava:33.8.0-android") {
            because("GHSA de guava <= 33.7.1 (alerta Dependabot #9)")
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
                because("advisories nas dependências do lint do AGP")
            }
        }
    }
}

baselineProfile {
    automaticGenerationDuringBuild = false
    saveInSrc = true
}

// O plugin copia o manifesto de release ao criar as variantes. Só depois
// dessa cópia podemos acrescentar a atividade com o catálogo offline.
androidComponents.finalizeDsl { config ->
    for (variant in listOf("nonMinifiedRelease", "benchmarkRelease")) {
        config.sourceSets.getByName(variant).apply {
            kotlin.directories += "src/performance/java"
            manifest.srcFile("src/performance/AndroidManifest.xml")
            assets.srcDir("src/androidTest/assets")
        }
    }
}
