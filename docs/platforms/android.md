# Android e Android TV

O cliente Android é nativo e local-first. Quando configurado, ele prefere o
snapshot completo publicado pelo Control Room; se o Hub não estiver disponível,
baixa as fontes diretamente, normaliza e agrupa canais no dispositivo. Em ambos
os casos mantém cache atômico e reproduz pelo Media3.

## Snapshot publicado opcional

Para uma build que consome o catálogo do Hub na LAN, informe a URL-base do
Control Room. O app consulta `GET /api/catalog-snapshot`, exige o contrato
`streamworks_catalog_snapshot_v1` com `run_id` e só substitui seu cache depois
de receber uma geração completa. Falha de rede, manifesto ou contrato volta
automaticamente ao fluxo standalone; URLs não são registradas no diagnóstico.

```bash
cd apps/android
./gradlew assembleDebug -PstreamworksCatalogUrl=http://192.168.1.10:8472
```

Sem a propriedade, ou com o Hub indisponível, não há mudança de comportamento.

## Stack

- Kotlin, Jetpack Compose e Material 3.
- Media3/ExoPlayer para HLS, MPEG-TS, DASH sem DRM e progressivo.
- OkHttp, kotlinx.serialization e Coil.
- Adaptive icons, ícone monocromático Android 13+, TV banner e PiP.

## Build e teste

```bash
cd apps/android
./gradlew testDebugUnitTest lintDebug assembleDebug --no-daemon
```

APK: `apps/android/app/build/outputs/apk/debug/app-debug.apk`.

Instalação no dispositivo conectado:

```bash
adb install -r apps/android/app/build/outputs/apk/debug/app-debug.apk
adb shell am force-stop com.streamworks.android
adb shell monkey -p com.streamworks.android 1
```

## Release

O keystore nunca é versionado. Configure fora do repositório:

```properties
# ~/.gradle/gradle.properties
STREAMWORKS_STORE_PASSWORD=...
STREAMWORKS_KEY_ALIAS=streamworks
STREAMWORKS_KEY_PASSWORD=...
```

Coloque o keystore em `apps/android/streamworks-release.jks` e execute:

```bash
cd apps/android
./gradlew assembleRelease bundleRelease --no-daemon
```

As tags do GitLab também geram APK/AAB quando as variáveis protegidas de
assinatura estão configuradas.

## Estrutura

```text
apps/android/app/src/main/
  assets/                    fontes, filtros e perfis embarcados
  java/com/streamworks/android/
    catalog/                 fetch, parsing, cache e agrupamento
    data/                    preferências, crash e diagnóstico
    player/                  Media3, PiP e playback
    ui/                      Compose, busca e navegação
  res/                       adaptive icons, banner, fontes e shortcuts
```

O backup automático fica desabilitado para não exportar URLs, favoritos ou
histórico. HTTP é aceito porque parte das fontes IPTV ainda não oferece HTTPS.
