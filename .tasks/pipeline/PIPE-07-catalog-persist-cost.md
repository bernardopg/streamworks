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
last_updated: 2026-12-27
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

- 2026-12-27: o ganho não aparece no daily. O merge do `aa2266cb` levou 337 s
  com 178.908 entradas; o do `9652c29b`, anterior à mudança, levou 336 s com
  182.001. Entre 24 e 26/12 o mesmo volume variou de 335 a 821 s, então a
  variação entre runs é maior que o efeito. Falta medir a persistência sozinha,
  com o catálogo real.
