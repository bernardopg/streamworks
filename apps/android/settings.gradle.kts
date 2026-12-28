pluginManagement {
    // Só para o job CodeQL (.github/workflows/codeql.yml): o extrator do
    // CodeQL aceita um teto de versão do Kotlin que costuma ficar semanas atrás
    // do compilador. Com `-Pstreamworks.codeqlKotlinVersion=<x>` os plugins
    // Kotlin resolvem para essa versão e a análise compila o mesmo código; o
    // build normal ignora a propriedade e usa a versão de build.gradle.kts.
    val codeqlKotlinVersion = providers.gradleProperty("streamworks.codeqlKotlinVersion").orNull
    if (codeqlKotlinVersion != null) {
        resolutionStrategy {
            eachPlugin {
                if (requested.id.id.startsWith("org.jetbrains.kotlin.")) {
                    useVersion(codeqlKotlinVersion)
                }
            }
        }
    }
    repositories {
        google()
        // Mirror do Maven Central no Google Cloud Storage, antes do original:
        // o repo.maven.apache.org responde 429 (Too Many Requests) aos runners
        // compartilhados do GitHub e reprovava os jobs Android do CI.
        maven("https://maven-central.storage-download.googleapis.com/maven2/") {
            name = "MavenCentralMirror"
        }
        mavenCentral()
        gradlePluginPortal()
    }
}

dependencyResolutionManagement {
    repositoriesMode.set(RepositoriesMode.FAIL_ON_PROJECT_REPOS)
    repositories {
        google()
        // Mirror do Maven Central no Google Cloud Storage, antes do original:
        // o repo.maven.apache.org responde 429 (Too Many Requests) aos runners
        // compartilhados do GitHub e reprovava os jobs Android do CI.
        maven("https://maven-central.storage-download.googleapis.com/maven2/") {
            name = "MavenCentralMirror"
        }
        mavenCentral()
    }
}

rootProject.name = "StreamworksAndroid"
include(":app")
include(":baselineprofile")
