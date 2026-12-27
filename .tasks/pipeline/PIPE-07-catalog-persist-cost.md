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
- [x] Streaming/cache por conteúdo, configuração e schema; índices revistos.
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

- 2026-12-27: o cache de ingestão nunca acertou em produção. O `dedup.json` dos
  dailies de 20 a 27/12 traz `reused_entries = 0`: a assinatura levava a
  configuração inteira, e o próprio daily reescreve `blocked_hosts.txt` durante
  o run; levava também todos os `tvg-id` ambíguos, que mudam todo dia.
- Corrigir só a assinatura não bastou: 104 dos 166 arquivos eram iguais, mas
  somavam 128 mil das 418 mil entradas, e o tempo foi de 161 s para 157 s. Por
  entrada, 95% se repetem. O cache passou a ser por entrada e guarda só o
  cálculo, que era 84% do custo.
- Medição com cópia do `catalog.db` de produção (8,3 GB) e as coletas de 26 e
  27/12: 136 s sem cache, 50 s com o cache do dia anterior, 394.896 de 417.625
  entradas repetidas. Origens e resoluções idênticas às do processamento
  integral, nos dois sentidos. Índices não mudaram: SQL é 17% do custo.
- Falta o daily de 28/12 (o primeiro só enche o cache) e o de 29/12, que mede.
