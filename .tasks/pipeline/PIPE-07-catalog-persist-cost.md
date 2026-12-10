---
id: PIPE-07
title: "Custo de catálogo e serialização no merge e no normalize"
status: To Do
assignee: bernardopg
parent: PIPE-00
priority: Medium
milestone: M5
sprint: S08
tags: [pipeline, performance, catalog]
related_tasks: [PIPE-01, PIPE-02]
last_updated: 2026-12-09
---
## Descrição

A persistência do catálogo domina o merge (~86%) e o normalize (~85%), muito
mais que ordenação. Medir em replay equivalente e atacar persistência e
invalidação antes de mexer em workers.

## Passos de implementação

- [ ] Replay equivalente cold e warm com fixture sintética.
- [ ] Streaming/cache por conteúdo, configuração e schema; índices revistos.
- [ ] Testes de invalidação (config, egress, schema).

## Critérios de aceite

- [ ] Ganho reproduzível com memória limitada, sem mudar dedup, metadados nem publicação.
