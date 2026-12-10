---
id: CFG-04
title: "Listas como entidades: aliases de logo, EPGs e seeds de descoberta"
status: To Do
assignee: bernardopg
parent: CFG-00
priority: Medium
milestone: M6
sprint: S10
tags: [config, hub]
related_tasks: [PIPE-03]
last_updated: 2026-12-09
---
## Descrição

Fontes, filtros e hosts bloqueados já são entidades (`src/config_entities.py`,
`ConfigListPanel.tsx`). Faltam aliases de logo, EPGs e seeds de descoberta,
ainda editados como texto.

## Passos de implementação

- [ ] Modelo estruturado e migração idempotente dos três arquivos, preservando comentários de estado.
- [ ] API por entidade com auditoria.
- [ ] Mesmo painel de lista com busca, filtros, card de edição e desfazer.

## Critérios de aceite

- [ ] Migração sem perda (teste de ida e volta) e contrato de saída dos arquivos preservado.
