# Streamworks Android

App nativo Android **standalone** do Streamworks: descobre, baixa, normaliza,
agrupa e reproduz o catálogo M3U direto no dispositivo, sem depender de um
backend ligado. A lógica de catálogo é um porte fiel do pipeline Python
(`iptv_pipeline.py` + a categorização do `control_room_server.py`).

## Tecnologias

- Kotlin + Jetpack Compose (Material 3, tema violeta/esmeralda).
- Media3/ExoPlayer (HLS, MPEG-TS, DASH incl. Widevine, progressivo).
- OkHttp (download das fontes), kotlinx.serialization (cache em disco),
  Coil 3 (logos).

## Como funciona

1. As fontes (`config/sources.txt`) e os perfis temáticos
   (`config/profiles.json`) são embarcados como assets em
   `android/app/src/main/assets/`.
2. Na primeira abertura o app baixa todas as fontes em paralelo, parseia o M3U,
   normaliza (schemes de mídia, BLOCK_PATTERNS, dedup por URL), limpa títulos,
   detecta qualidade, agrupa por nome-base (variantes por fonte/qualidade) e
   classifica nas 12 categorias.
3. O catálogo final é cacheado em `filesDir/catalog.json` para abertura offline.
   O botão de atualizar (ícone ↻) refaz o sync.

### Porte da lógica (paridade com o desktop)

| Kotlin                                  | Origem Python                                   |
| --------------------------------------- | ----------------------------------------------- |
| `catalog/M3uParser.kt`                  | `parse_extinf`, `_parse_m3u_file`, `normalize_playlist` |
| `catalog/ChannelGrouping.kt`            | `_clean_title`, `_channel_base_name`, `_build_channel_groups`, etc. |
| `catalog/Categorizer.kt`                | `_CATEGORY_MAP`, `_profile_matches_channel`, `ChannelStore.refresh` |
| `catalog/CatalogRepository.kt`          | `fetch_sources` + `merge` + `normalize`         |

Os testes em `app/src/test/java/.../CatalogLogicTest.kt` validam o porte
(parser, normalize, base-name, brand, qualidade, agrupamento, categorização).

## Build

```bash
cd android
./gradlew assembleDebug          # gera app/build/outputs/apk/debug/app-debug.apk
./gradlew testDebugUnitTest      # roda os testes de lógica do catálogo
```

Instalar num aparelho conectado:

```bash
~/Android/Sdk/platform-tools/adb install -r app/build/outputs/apk/debug/app-debug.apk
```

### Assinatura de release

`assembleRelease` assina o APK com `android/streamworks-release.jks`
(não versionado — veja `android/.gitignore`). A senha do keystore é lida de
propriedades Gradle, **sem fallback padrão** — o build falha se não
estiverem definidas:

```properties
# ~/.gradle/gradle.properties (fora do repo, nunca versionado)
STREAMWORKS_STORE_PASSWORD=...
STREAMWORKS_KEY_ALIAS=streamworks
STREAMWORKS_KEY_PASSWORD=...
```

Keystores PKCS12 (padrão do `keytool` atual) exigem senha de chave igual à
senha do keystore — use o mesmo valor nas duas variáveis.

```bash
./gradlew assembleRelease   # gera app/build/outputs/apk/release/app-release.apk
```

### Logos via backend (opcional)

Por padrão o app carrega os logos direto das URLs `tvg-logo`. Se quiser roteá-los
por um backend Streamworks (cache + CORS via `/api/logo-proxy`), passe o
endereço no build:

```bash
./gradlew assembleDebug -PstreamworksApiBase=http://192.168.1.50:8472
```

## Estrutura

```text
android/app/src/main/
  assets/                 sources.txt, profiles.json, filters.txt (embarcados)
  java/com/streamworks/android/
    MainActivity.kt
    StreamworksApp.kt
    catalog/              Models, M3uParser, ChannelGrouping, Categorizer,
                          SourcesLoader, CatalogRepository
    data/UserPrefs.kt     favoritos + histórico (SharedPreferences/JSON)
    player/StreamPlayer.kt ExoPlayer com detecção de tipo + DRM
    ui/                   Theme, Components, Screens, CatalogViewModel
```

## SDK local

Esta máquina foi configurada com:

- Android SDK em `/home/bitter/Android/Sdk`
- plataforma `android-36`
- AVD `Streamworks_API_36`

`android/local.properties` aponta para esse SDK e fica fora do Git.
