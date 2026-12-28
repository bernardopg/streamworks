# Plano de distribuição do app Android

Estado atual: APK e AAB assinados são publicados em cada tag SemVer pelo
workflow `Release` do GitHub Actions e anexados à GitHub Release, com
`SHA256SUMS` assinado por GPG e atestação de proveniência. O `versionCode` cresce a cada release e as notas correspondentes ficam
em `apps/android/fastlane/metadata/android/*/changelogs/`. Este documento decide **quais lojas** fazem sentido, em que
ordem, e os passos concretos — incluindo as mudanças no workflow de release.

Um só APK serve Android 7.0 (API 24) ou mais novo, no celular e na TV. Os
limites das versões antigas estão em
[Android 7.0 ou mais novo](android.md#android-70-ou-mais-novo).

## A restrição que decide tudo

O app embarca `assets/sources.txt` com 88 fontes M3U de terceiros (canais
brasileiros, esportes, etc.), muitas de repositórios públicos de legalidade
incerta. Isso **não** é neutro para lojas:

- Lojas com curadoria de conteúdo (Google Play, Amazon) tratam um player que
  já vem apontando para streams de canais protegidos como facilitação de acesso
  a conteúdo com direitos autorais. O risco não é só rejeição: o Google
  **encerra a conta de desenvolvedor** em reincidência, sem reembolso e com
  apelação difícil.
- A defesa técnica é separar o **motor** (player + agregador, 100% legítimo) do
  **conteúdo** (as fontes). Um build "traga sua própria playlist", sem fontes
  embarcadas, é distribuível em qualquer loja. O build com fontes embarcadas
  fica nos canais que aceitam esse modelo (distribuição direta e repositórios
  FOSS que apenas etiquetam, não curam conteúdo).

Por isso o plano introduz **product flavors**, e cada loja recebe o flavor que
ela comporta.

## Decisão por loja

| Loja | Decisão | Flavor | Motivo |
| --- | --- | --- | --- |
| GitHub Releases (atual) | **Manter como canônico** | `full` | Já assinado e verificável; canal mais seguro, controle total |
| IzzyOnDroid | **Sim — alvo primário de "loja"** | `full` | Aceita APK direto do release, permite dep proprietária (Cast) com etiqueta, baixa fricção, atualiza sozinho |
| Amazon Appstore | **Sim — para Fire TV/Android TV** | `byo` | Política de conteúdo mais tolerante que o Google; alcança a sala de estar |
| Google Play | **Só com flavor `byo`, e mesmo assim com cautela** | `byo` | Ship com fontes embarcadas ≈ suspensão + risco de banir a conta |
| F-Droid (repo principal) | **Adiar; requer flavor `foss`** | `foss` | Exige 100% FLOSS + build reproduzível; Cast é proprietário |
| Samsung Galaxy Store | **Não agora** | — | Esforço alto, alcance marginal frente ao ganho |

Ordem recomendada: **IzzyOnDroid → Amazon (TV) → Google Play `byo` → F-Droid**.

## Flavors a criar

Três dimensões de conteúdo/dependência, um só código:

- **`full`** — fontes embarcadas + Cast. Distribuição direta e IzzyOnDroid.
  É o comportamento atual de hoje.
- **`byo`** ("bring your own") — sem `sources.txt` embarcado; primeira execução
  pede uma URL de playlist ou snapshot do Control Room. Mantém Cast. Para
  Google Play e Amazon.
- **`foss`** — como `byo`, porém sem `play-services-cast-framework` (o único
  bloqueio de FLOSS hoje). Cast fica atrás de um stub. Para F-Droid.

`applicationId` permanece `com.streamworks.android` no `full`; os demais usam
`applicationIdSuffix` (`.byo`, `.foss`) para coexistirem no mesmo device e não
colidirem no Google Play com o build direto.

---

## Fase 0 — Pré-requisitos legais e de conta (fora do código)

Nenhuma loja aceita sem isto; fazer antes de qualquer submissão.

1. **Política de privacidade** hospedada em URL pública estável (o app já não
   coleta dados nem faz backup de favoritos/URLs — a política declara isso).
   Versionar o texto em `docs/legal/privacy-policy.md` e publicar no espelho.
2. **Disclaimer de conteúdo** ("o app é um player; não hospeda nem fornece
   streams; o usuário é responsável pelas fontes que adicionar") no README, na
   ficha das lojas e na primeira execução do `byo`.
3. Conta de desenvolvedor: Google Play (taxa única US$25), Amazon Appstore
   (gratuita). Não criar conta Google Play até o flavor `byo` estar pronto e
   auditado.

## Fase 1 — Flavors no Gradle (habilita todo o resto)

Passos em `apps/android/app/build.gradle.kts`:

1. Declarar `flavorDimensions += "content"` e os três `productFlavors`
   (`full`, `byo`, `foss`) com `applicationIdSuffix` e um `buildConfigField`
   booleano `EMBED_SOURCES`.
2. Mover `assets/sources.txt`, `profiles.json`, `filters.txt` para
   `src/full/assets/` (só o flavor `full` os embarca). `byo`/`foss` sobem sem
   fontes; o `CatalogRepository` já cai no fluxo de snapshot/URL — falta só a
   tela de onboarding que pede a URL quando `EMBED_SOURCES=false` e não há URL.
3. Isolar o Cast atrás de uma interface: `src/main` define `CastGateway`,
   `src/full`+`src/byo` trazem a implementação com
   `play-services-cast-framework`, `src/foss` traz um no-op. Assim o `foss`
   compila sem dep proprietária.
4. Validar: `./gradlew assembleFullDebug assembleByoDebug assembleFossDebug`.

Entregável: três APKs distintos a partir do mesmo commit.

## Fase 2 — Metadados de loja versionados (fastlane/Triple-T)

Estrutura padrão que IzzyOnDroid e F-Droid leem direto e que serve de fonte
para as fichas de Play/Amazon:

```
apps/android/fastlane/metadata/android/pt-BR/
  title.txt
  short_description.txt
  full_description.txt
  images/
    icon.png
    featureGraphic.png
    phoneScreenshots/  (usar as capturas já feitas)
  changelogs/
    <versionCode>.txt
```

Reaproveitar os screenshots reais do device já capturados. O `changelogs/<versionCode>.txt`
sai do `CHANGELOG.md`.

## Fase 3 — Workflow de release: gerar e publicar por flavor

Mudanças em `.github/workflows/release.yml` (jobs `package-android` e
`release-manifest`):

1. `package-android` passa a rodar
   `./gradlew assembleFullRelease bundleByoRelease bundleFossRelease` (AAB para
   as lojas que exigem, APK para direto/Izzy) e a copiar cada artefato com
   sufixo claro:
   - `StreamWorks-Android-<ver>.apk` (full, para direto/IzzyOnDroid) — já existe
   - `StreamWorks-Android-<ver>-byo.aab` (Google Play/Amazon)
   - `StreamWorks-Android-<ver>-foss.apk` (F-Droid/IzzyOnDroid FOSS)
2. Assinatura: o `release-manifest` já assina o AppImage; estender para assinar
   os APKs Android (`.asc` por APK) — IzzyOnDroid e usuários verificam a mesma
   chave `BAA02ADB…52D9`. Reaproveita o passo GPG existente.
3. **IzzyOnDroid** consome automaticamente novos releases depois de aceito o
   RFP inicial (Request For Packaging) apontando para o `fastlane/metadata` e o
   endpoint de releases do GitHub. Nenhum job novo: o bot deles faz polling.
   Passo único e manual: abrir o RFP no repositório do IzzyOnDroid.
4. **Google Play/Amazon** entram como jobs com aprovação manual (ambiente
   com revisor obrigatório), nunca
   automáticos — publicação em loja com curadoria não deve disparar sozinha:
   - `publish-play` (aprovação manual): usa a Google Play Developer API +
     service account (`GOOGLE_PLAY_SA_JSON` em ambiente protegido) via `fastlane supply` para subir o AAB
     `byo` no track `internal` primeiro.
   - `publish-amazon` (aprovação manual): Amazon Appstore aceita upload do APK `byo` via
     API própria; começar manual pelo console até estabilizar.

Os jobs de loja ficam `when: manual` + `.rules:tag`, então só existem em tags e
só rodam se você clicar. Zero risco de auto-publicar em Play/Amazon.

## Fase 4 — Build reproduzível para F-Droid (última, opcional)

F-Droid exige que o binário deles bata com o seu. Passos:

1. Manter `versionCode`/`versionName` determinísticos e uma nota fastlane para
   cada `versionCode` publicado (já são).
2. Remover timestamps/paths absolutos do build; validar com
   `diffoscope` entre dois builds `fossRelease`.
3. Escrever o metadata de build do F-Droid (`.fdroid.yml` ou submissão ao
   `fdroiddata`) apontando para a tag e o flavor `foss`.
4. Abrir merge request no `fdroiddata`. Ciclo de revisão deles é de semanas.

## Resumo executável

| Fase | Esforço | Desbloqueia |
| --- | --- | --- |
| 0 — legal/contas | baixo | qualquer submissão |
| 1 — flavors | médio | todo o resto |
| 2 — metadados | baixo | IzzyOnDroid + F-Droid + fichas |
| 3 — workflow por flavor | médio | IzzyOnDroid (auto), Play/Amazon (manual) |
| 4 — reprodutível | alto | F-Droid principal |

Primeiro incremento com melhor retorno: **Fases 0–2 + IzzyOnDroid**. Entrega uma
"loja" real, verificável e de baixa manutenção sem tocar no risco de conta do
Google. Play e Amazon vêm depois, atrás de gate manual e só com o flavor `byo`.
