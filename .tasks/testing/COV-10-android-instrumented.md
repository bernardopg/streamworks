---
id: COV-10
title: "Android instrumentado: Compose UI e cobertura no emulador"
status: To Do
assignee: bernardopg
parent: COV-00
priority: Medium
milestone: M2
sprint: S08
tags: [coverage, testing, android, emulator]
related_tasks: [COV-09, COV-14]
last_updated: 2026-12-09
---
## Descrição

O job `android-emulator-smoke` roda testes instrumentados no emulador (API 34)
sem coletar cobertura, e as telas Compose (`PlayerOverlay`, `PlayerControls`,
`HeroCarousel`, `Screens`, `SyncScreen`, `CatalogDrawer`) ficam fora de
qualquer medição útil. Ligar `enableAndroidTestCoverage`, escrever testes de
UI com `compose-ui-test` e juntar o relatório instrumentado ao unitário.

## Passos de implementação

- [ ] Ligar `enableAndroidTestCoverage = true` no build debug e exportar `createDebugAndroidTestCoverageReport` no job do emulador.
- [ ] Escrever testes Compose para navegação, busca, abertura do player, controles e tela de sincronização, com backend falso.
- [ ] Ensinar `coverage_report.py` a juntar os dois XML JaCoCo (unitário e instrumentado) no componente `android`.
- [ ] Adicionar o coletor instrumentado ao workflow `Coverage` (emulador com KVM, como no `ci.yml`).
- [ ] Registrar todo defeito achado em [BUGS.md](BUGS.md), corrigir a causa e manter o teste que o reproduz.
- [ ] Subir o piso do componente em `tools/coverage/floors.json` para 0,5 ponto abaixo da nova medição.

## Critérios de aceite

- [ ] O componente `android` no `Coverage` soma unitário e instrumentado, com o piso recalibrado.
- [ ] Cada tela principal tem teste Compose que confere conteúdo visível e navegação.
- [ ] Cada defeito achado tem teste de regressão que falha sem a correção.

Andamento (2026-12-04, com ATV-03/04): `enableAndroidTestCoverage = true` ligado no build debug. Medição local: `am instrument -e coverage true` no emulador TV API 24 e no Moto G7, `.ec` em `build/outputs/code_coverage/debugAndroidTest/connected/<aparelho>/` e `createDebugAndroidTestCoverageReport -x connectedDebugAndroidTest`: 32,4% das linhas só com instrumentados, 50,7% somando os unitários. Falta levar isso ao workflow `Coverage` (a catraca do CI ainda só vê a JVM).
