---
id: UX-01
title: "Auditoria visual e linha de base de desempenho do app Android"
status: In Progress
assignee: bernardopg
parent: UX-00
priority: High
milestone: M4
sprint: S03
tags: [android, design, performance]
related_tasks: [UX-02, UX-10]
last_updated: 2026-12-13
---
## Descrição

Antes de redesenhar, registrar o estado atual de todas as telas e medir o
desempenho em release, para que cada entrega tenha antes/depois. Auditoria
inicial e metas no [design](../../docs/platforms/android-design.md).

## Passos de implementação

- [x] Auditoria inicial da tela inicial, ficha e drawer no emulador de celular API 37 e no Android TV API 24 (11 problemas no documento de design).
- [ ] Capturas de todas as telas (início, ao vivo, cinema, detalhes, player, busca, favoritos, configurações, sincronização) em celular, tablet e TV.
- [ ] Medir em release no Moto G7: abertura a frio, quadros lentos rolando a tela inicial, PSS; repetir na caixa de referência.
- [ ] Inventário de componentes atuais e de onde cada um é usado (base para UX-02).

## Critérios de aceite

- [ ] Tabela de linha de base (celular e TV) registrada no documento de design, com SHA e build.
- [ ] Capturas sem dado real de fonte, servidor ou credencial.

## Notas

- 2026-12-13: linha de base da caixa refeita na release 1.24.0, com capturas da tela inicial, das fileiras e da ficha, em [android-benchmarks.md](../../docs/platforms/android-benchmarks.md). O Moto G7 continua sem medição. A bancada versionada é a [ATV-13](ATV-13-box-bench-harness.md).
