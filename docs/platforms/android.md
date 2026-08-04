# Android e Android TV

O cliente Android é nativo e local-first. Quando configurado, ele prefere o
snapshot completo publicado pelo Control Room; se o Hub não estiver disponível,
baixa as fontes diretamente, normaliza e agrupa canais no dispositivo. Em ambos
os casos mantém cache atômico e reproduz pelo Media3.

## Modos conectado e standalone

O app tem dois modos e degrada de um para o outro sozinho:

| Modo        | Origem do catálogo                                | Quando entra                                          |
| ----------- | -------------------------------------------------- | ----------------------------------------------------- |
| Conectado   | Snapshot publicado pelo Control Room                | Há URL-base configurada e o contrato responde íntegro |
| Standalone  | Fontes embarcadas, baixadas e normalizadas no aparelho | Sem URL, ou falha de rede, manifesto ou contrato   |

A degradação é silenciosa e o cache anterior continua utilizável: o app só
substitui o catálogo local depois de receber uma geração completa e coerente.
URLs nunca entram no diagnóstico.

### Snapshot publicado opcional

Para uma build que consome o catálogo do Hub na LAN, informe a URL-base do
Control Room:

```bash
cd apps/android
./gradlew assembleDebug -PstreamworksCatalogUrl=http://192.168.1.10:8472
```

O app tenta primeiro o contrato v2 (`GET /api/catalog-v2/manifest` mais os
chunks referenciados, validados por hash e revalidados por ETag) e recai para
`GET /api/catalog-snapshot` (`streamworks_catalog_snapshot_v1`) quando o
manifesto v2 não está disponível. Chunks só são aceitos se a URL resolvida
permanecer sob `/api/catalog-v2/chunks/<run_id>/`, o que impede redirecionar o
download para outro host. Detalhes e matriz de testes em
[Contratos do catálogo](../reference/catalog-contracts.md).

Sem a propriedade, ou com o Hub indisponível, não há mudança de comportamento.

### Segurança de rede

Em LAN, o backend aceita apenas clientes de ranges privados, loopback,
link-local e Tailscale, e endpoints mutáveis exigem token. Remotamente, o Caddy
do droplet publica só as rotas de leitura do catálogo — o app nunca alcança
endpoints de controle. HTTP simples é aceito porque parte das fontes IPTV ainda
não oferece HTTPS.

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
histórico.

## Consumo de recursos

O comportamento é coberto pelo checklist físico; o consumo é medido por
`tools/ci/android_resource_probe.sh`, que amostra PSS a cada 10 s, soma o
tráfego do UID do app e lê os mAh estimados de `batterystats`:

```bash
tools/ci/android_resource_probe.sh 300 android_resource_probe.json
```

A saída é um JSON com esquema versionado, sem URL, token ou conteúdo do
usuário. Referência medida em emulador API 34 com a build 1.2.1, cobrindo a
primeira sincronização (o pior caso de memória e rede):

| Métrica          | Valor    |
| ---------------- | -------- |
| PSS pico         | 274 MiB  |
| PSS médio        | 207 MiB  |
| Rede na 1ª sync  | 2,4 MiB  |
| Bateria          | nula em emulador — só tem significado em hardware |

Repetir em aparelho antes de cada release amplia essa linha de base; o número
de bateria exige dispositivo físico.

## Downgrade

Voltar para um APK anterior preservando dados exige a flag `-d`:

```bash
adb install -r -d StreamWorks-Android-<versão-anterior>.apk
adb shell am start -W -n com.streamworks.android/.MainActivity
```

Ensaiado em 2026-08-04 de 1.2.1 para 1.2.0: instalação aceita, dados
preservados e `MainActivity` retomada em 1,3 s. Se o downgrade for recusado, a
alternativa é desinstalar e reinstalar — o que apaga favoritos, histórico e
cache do catálogo. O procedimento completo de rollback está em
[Catálogo e snapshots](../operations/catalog.md).
