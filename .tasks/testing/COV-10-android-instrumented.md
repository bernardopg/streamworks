---
id: COV-10
title: "Android instrumentado: Compose UI e cobertura no emulador"
status: Done
assignee: bernardopg
parent: COV-00
priority: Medium
milestone: M2
sprint: S08
tags: [coverage, testing, android, emulator]
related_tasks: [COV-09, COV-14]
last_updated: 2026-12-27
---
## Descrição

O job `android-emulator-smoke` roda testes instrumentados no emulador (API 34)
sem coletar cobertura, e as telas Compose (`PlayerOverlay`, `PlayerControls`,
`HeroCarousel`, `Screens`, `SyncScreen`, `CatalogDrawer`) ficam fora de
qualquer medição útil. Ligar `enableAndroidTestCoverage`, escrever testes de
UI com `compose-ui-test` e juntar o relatório instrumentado ao unitário.

## Passos de implementação

- [x] Ligar `enableAndroidTestCoverage = true` no build debug e exportar `createDebugAndroidTestCoverageReport` no job do emulador.
- [x] Escrever testes Compose para navegação, busca, abertura do player, controles e tela de sincronização, com backend falso.
- [x] Ensinar `coverage_report.py` a juntar os dois XML JaCoCo (unitário e instrumentado) no componente `android`.
- [x] Adicionar o coletor instrumentado ao workflow `Coverage` (emulador com KVM, como no `ci.yml`).
- [x] Registrar todo defeito achado em [BUGS.md](BUGS.md), corrigir a causa e manter o teste que o reproduz.
- [x] Rever o piso do componente em `tools/coverage/floors.json` com a nova medição: fica em 80, por decisão do dono em 2026-12-27 (ver Notas).

## Critérios de aceite

- [x] O componente `android` no `Coverage` soma unitário e instrumentado, com o piso revisto.
- [x] Cada tela principal tem teste Compose que confere conteúdo visível e navegação.
- [x] Cada defeito achado tem teste de regressão que falha sem a correção.

Andamento (2026-12-04, com ATV-03/04): `enableAndroidTestCoverage = true` ligado no build debug. Medição local: `am instrument -e coverage true` no emulador TV API 24 e no Moto G7, `.ec` em `build/outputs/code_coverage/debugAndroidTest/connected/<aparelho>/` e `createDebugAndroidTestCoverageReport -x connectedDebugAndroidTest`: 32,4% das linhas só com instrumentados, 50,7% somando os unitários. Falta levar isso ao workflow `Coverage` (a catraca do CI ainda só vê a JVM).

## Notas

- 2026-12-27: o job "Android (emulador)" do workflow `Coverage` roda os testes
  instrumentados no API 34 com `tools/coverage/coverage_android_instrumented.sh`.
  A preparação do emulador (KVM e bibliotecas) virou a action local
  `.github/actions/setup-android-emulator`, usada também pelo `ci.yml`. O
  `coverage_report.py` já aceitava vários XML e conta cada linha uma vez.
- Sem um dos dois XML, o componente fica fora do relatório da noite: a metade
  que falta apareceria como queda de cobertura.
- A tela inteira do player ganhou `PlayerOverlayTest`, em `sharedTest`, com
  ExoPlayer de verdade e um servidor local. No Robolectric o relógio do Compose
  é virtual e a rede é real; a espera do teste dorme alguns milissegundos por
  quadro para o prazo de abertura não vencer antes do primeiro byte.
- No emulador API 37, `ClearKeyPlaybackTest.playsEncryptedDashWithTheKeyOfTheAddon`
  falha com `ERROR_DRM_CANNOT_HANDLE`; no API 34 do CI ele passa. O log mostra o
  SELinux negando acesso aos buffers cifrados. A hipótese é limite da imagem do
  emulador, ainda não provada: só um aparelho físico com Android 17 separa isso
  de um defeito do app.
- Medição local de 2026-12-27 (API 37, sem o `ClearKeyPlaybackTest`): JVM
  88,4% (11.681/13.214 linhas), JVM e emulador somados 90,8%
  (11.995/13.214). Antes dos testes novos eram 82,4% e 86,4%.
- Com a máquina carregada, o launcher do emulador travava ao ligar e o aviso
  "não está respondendo" ficava com o foco da janela: 24 testes de controle
  remoto falhavam juntos. O coletor esconde esse aviso
  (`hide_error_dialogs`) antes de começar. Nenhum defeito do app apareceu.
- O plano era subir o piso para 0,5 ponto abaixo da medição. Isso exigiria subir
  também a meta, porque piso acima da meta não é aceito. Em 2026-12-27 o dono
  decidiu manter os dois em 80, com a cobertura medida em 90,8%.
