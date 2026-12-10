---
id: UX-10
title: "Baseline Profile, Macrobenchmark e orçamento de desempenho"
status: To Do
assignee: bernardopg
parent: UX-00
priority: High
milestone: M4
sprint: S06
tags: [android, performance]
related_tasks: [ATV-09, UX-01]
last_updated: 2026-12-09
---
## Descrição

Compose em aparelho modesto precisa de Baseline Profile para abrir e rolar
sem engasgar. Criar o módulo de benchmark, o perfil e o orçamento que cada
PR do app respeita. Metas no [design](../../docs/platforms/android-design.md).

## Passos de implementação

- [ ] Módulo `:baselineprofile` com jornadas de abertura, rolagem da tela inicial, abertura de detalhes e player.
- [ ] `androidx.profileinstaller` no app; perfil gerado em emulador API 33+ e válido do API 24 ao 37.
- [ ] Macrobenchmark de abertura e rolagem no CI (emulador) com limite de regressão.
- [ ] Remover `androidx.leanback` se o R8 confirmar que nada o usa.

## Critérios de aceite

- [ ] Metas de celular do documento de design atingidas em release no Moto G7.
- [ ] Job de benchmark no CI com histórico.
