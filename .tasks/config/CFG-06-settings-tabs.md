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
last_updated: 2026-12-27
---
## Descrição

Só a aba Ajustes tem formulário tipado. As outras abas precisam de grupos
colapsáveis, busca, controles tipados, origem do valor, diff antes de salvar,
restaurar por campo e estado por consumidor.

## Passos de implementação

- [x] Gerar os formulários a partir do catálogo (CFG-01).
- [x] Indicar valor herdado (`.env`, compose, código, UI) e diff antes de salvar.
- [x] Responsivo em 1440, 820 e 390 px com alvos de 44 px.

## Critérios de aceite

- [x] Nenhuma aba edita texto cru; editor avançado opcional valida antes de salvar.
- [ ] `npm run lint`, `typecheck`, `test:coverage` e `build` verdes.

## Notas

- 2026-12-27: os campos vêm do catálogo da CFG-01, com a origem do valor herdado e a lista de alterações antes de salvar. Conferido no navegador contra o servidor real em 1440, 820 e 390 px, em oito abas e no editor: sem rolagem horizontal e sem alvo menor que 44 px. Em 820 px os botões Recarregar e Salvar quebravam letra por letra; corrigido. O editor de texto avançado continua opcional e valida cada linha antes de salvar.
