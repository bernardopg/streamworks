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
last_updated: 2026-12-27
---
## Descrição

Fontes, filtros e hosts bloqueados já são entidades (`src/config_entities.py`,
`ConfigListPanel.tsx`). Faltam aliases de logo, EPGs e seeds de descoberta,
ainda editados como texto.

## Passos de implementação

- [x] Modelo estruturado e migração idempotente dos três arquivos, preservando comentários de estado.
- [x] API por entidade com auditoria.
- [x] Mesmo painel de lista com busca, filtros, card de edição e desfazer.

## Critérios de aceite

- [x] Migração sem perda (teste de ida e volta) e contrato de saída dos arquivos preservado.

## Notas

- 2026-12-27: aliases de logo, EPGs e seeds entraram em `src/config_entities.py`, com a mesma API, auditoria e painel das fontes. O arquivo de texto continua sendo o contrato: não há segundo formato nem migração a fazer, e cada operação altera só as colunas mudadas, byte a byte. `revision` (SHA-256) recusa escrita sobre arquivo que mudou. A E2E inclui e desfaz um item em cada lista e compara o arquivo com o original. Ela achou dois defeitos no Desfazer: pedia a confirmação de exclusão em lote ao reverter uma inclusão, e repetia o prefixo "reativado" no motivo da fonte.
