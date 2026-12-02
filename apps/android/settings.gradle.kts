pluginManagement {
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
