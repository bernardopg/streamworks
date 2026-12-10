---
id: CFG-06
title: "Abas Pipeline, Player, Desktop e Aparelhos no padrão novo de formulário"
status: To Do
assignee: bernardopg
parent: CFG-00
priority: Medium
milestone: M6
sprint: S10
tags: [config, hub, ui]
related_tasks: [CFG-01]
last_updated: 2026-12-09
---
## Descrição

Só a aba Ajustes tem formulário tipado. As outras abas precisam de grupos
colapsáveis, busca, controles tipados, origem do valor, diff antes de salvar,
restaurar por campo e estado por consumidor.

## Passos de implementação

- [ ] Gerar os formulários a partir do catálogo (CFG-01).
- [ ] Indicar valor herdado (`.env`, compose, código, UI) e diff antes de salvar.
- [ ] Responsivo em 1440, 820 e 390 px com alvos de 44 px.

## Critérios de aceite

- [ ] Nenhuma aba edita texto cru; editor avançado opcional valida antes de salvar.
- [ ] `npm run lint`, `typecheck`, `test:coverage` e `build` verdes.
