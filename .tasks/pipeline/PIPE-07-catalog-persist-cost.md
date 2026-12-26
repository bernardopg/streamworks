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
last_updated: 2026-12-26
---
## Descrição

A persistência do catálogo domina o merge (~86%) e o normalize (~85%), muito
mais que ordenação. Medir em replay equivalente e atacar persistência e
invalidação antes de mexer em workers.

## Passos de implementação

- [x] Replay equivalente cold e warm com fixture sintética.
- [ ] Streaming/cache por conteúdo, configuração e schema; índices revistos.
- [x] Testes de invalidação (config, egress, schema).

## Critérios de aceite

- [ ] Ganho reproduzível com memória limitada, sem mudar dedup, metadados nem publicação.

## Notas

- 2026-12-26: o perfil apontou identidade, fingerprint e categoria calculados
  duas vezes por entrada. Sem a repetição, o replay frio caiu de 1,26 s para
  0,99 s; o quente não teve ganho provado. O cache de ingestão agora também
  cai quando muda a saída de rede. Índices e schema ficaram como estavam: o
  perfil não os apontou.
- Falta confirmar o ganho no daily de produção.
