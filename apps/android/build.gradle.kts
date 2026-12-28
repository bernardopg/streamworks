// Classpath de build (AGP e plugins). Estas bibliotecas chegam por
// dependência transitiva do Android Gradle Plugin e não entram no APK, mas
// têm advisories abertos e o Dependabot não consegue atualizá-las sozinho
// (o job de segurança falha com dependency_not_found). As constraints só sobem
// a versão; quando o AGP trouxer versões iguais ou maiores, podem sair.
buildscript {
    dependencies {
        constraints {
            classpath("com.google.guava:guava:33.8.0-jre") {
                because("GHSA de guava < 33.7.2 (alerta Dependabot #9)")
            }
            classpath("org.bouncycastle:bcprov-jdk18on:1.87") {
                because("advisories critical/high de bcprov < 1.85 (#6, #7)")
            }
            classpath("org.bouncycastle:bcpkix-jdk18on:1.87") {
                because("advisory de bcpkix < 1.84 (#5); mesma versão do bcprov")
            }
            classpath("org.bouncycastle:bcutil-jdk18on:1.87") {
                because("mantém o trio Bouncy Castle na mesma versão")
            }
            classpath("org.bitbucket.b_c:jose4j:0.9.7") {
                because("advisory de jose4j < 0.9.6 (#4)")
            }
            classpath("org.jdom:jdom2:2.0.6.1") {
                because("XXE em jdom2 < 2.0.6.1 (#3)")
            }
            classpath("org.apache.commons:commons-lang3:3.22.0") {
                because("advisory de commons-lang3 < 3.18.0 (#2)")
            }
            classpath("org.apache.httpcomponents:httpclient:4.5.14") {
                because("advisory de httpclient < 4.5.13 (#1)")
            }
        }
    }
}

plugins {
    id("com.android.application") version "9.5.3" apply false
    id("com.android.test") version "9.5.3" apply false
    id("androidx.baselineprofile") version "1.5.0" apply false
    id("org.jetbrains.kotlin.plugin.compose") version "2.5.0" apply false
    id("org.jetbrains.kotlin.plugin.serialization") version "2.5.0" apply false
}
