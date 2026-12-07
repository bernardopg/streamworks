---
id: ATV-01
title: "Compatibilidade com Android 7.0 (minSdk 24): build, lint e instalação"
status: Done
assignee: bernardopg
parent: ATV-00
priority: High
milestone: M4
tags: [android, tv, compat]
related_tasks: [ATV-02]
last_updated: 2026-12-06
---
## Descrição

O APK exigia Android 8 (`minSdk = 26`), e boa parte das caixas de TV baratas
ainda sai de fábrica com Android 7.x. Baixar o piso para a API 24 sem mudar o
comportamento no celular. Matriz de SDK, Java e dependências no [plano](../../docs/platforms/android-tv-plan.md).

## Passos de implementação

- [x] `minSdk = 24` em `apps/android/app/build.gradle.kts`, com o motivo em comentário.
- [x] `res/mipmap-anydpi` → `res/mipmap-anydpi-v26`: o `aapt2` recusa `<adaptive-icon>` abaixo da API 26; os PNGs `mipmap-*dpi` são o fallback.
- [x] PiP: `@RequiresApi(O)` em `createPipParams`; `updatePipEligibility`, `enterPip` e `onUserLeaveHint` saem cedo abaixo da API 26.
- [x] `shortcuts.xml` com `tools:targetApi="n_mr1"`: atalhos estáticos só existem a partir da API 25, e o lint avisava `UnusedAttribute`.
- [x] Confirmar que nenhuma dependência exige mais que a API 24 (manifest merger) e que o código não usa `java.time` (desugaring continua desligado).
- [x] Instalar e abrir no emulador Android TV API 24; navegar com D-pad e sair com HOME sem crash.
- [x] PiP em API 26+: `PipCompatTest` no Moto G7 (Android 15, USB) entra em PiP de verdade; no API 24 é no-op e `onUserLeaveHint` não quebra (2026-12-04).
- [x] Build release (`assembleRelease` com R8, 6,3 MB) no emulador Android TV API 24: abre em 1,17 s, sincroniza o catálogo, o OK no herói abre o player, nenhum `FATAL EXCEPTION`.
- [x] Bug achado no release: botão de PiP visível no Android 7 sem efeito. `isPipSupported` o esconde (`PipSupportTest`, `PipCompatTest`).

## Critérios de aceite

- [x] `./gradlew testDebugUnitTest lintDebug assembleDebug --no-daemon` com exit 0 e nenhum `NewApi` (2026-12-04, JDK 27).
- [x] Abre no emulador API 24 em menos de 1 s (`Displayed +660ms`) e monta o catálogo.
- [x] Suíte instrumentada atual verde no emulador Android TV API 24 (`OK (10 tests)`, 2026-12-04).
- [x] PiP intacto em API 26+ (Moto G7, `OK (8 tests)` com `PipCompatTest`).
- [x] Docs (`android.md`, `icons.md`, tabela de Java no plano) e site ("Android 7+") atualizados.
- [x] Merge no `main` com o `CI ok` verde (PR #42 em 2026-12-04; `CI` verde no `main` em `6a4a113`).

## Notas

Os atributos de manifesto da API 25+ (`roundIcon`, `foregroundServiceType`) são
ignorados pelo 7.0 sem erro. O Android 7.0 em TV tem um PiP sem parâmetros;
fica fora do escopo.
