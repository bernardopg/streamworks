---
id: PIPE-06
title: "Política de custo por fonte em modo sombra"
status: Done
assignee: bernardopg
parent: PIPE-00
priority: Low
milestone: M5
sprint: S09
tags: [pipeline, sources, performance]
related_tasks: [PIPE-05]
last_updated: 2026-12-10
---
## Descrição

Poucas fontes concentram a maior parte do custo de validação e grupos
inteiros consomem tempo sem nenhuma aprovação. Propor ordem, frequência e
quarentena por custo por válido, sem remover canal único às cegas.

## Passos de implementação

- [x] Ranking com custo por válido, contribuição única, diversidade e estabilidade em 7/30 dias:
      o `source_ranking` já trazia custo, diversidade de hosts e estabilidade;
      `src/iptv_source_policy.py` soma os canais e os canais exclusivos de
      cada fonte, lidos do `catalog.db`.
- [x] Modo sombra (dry-run) que só relata o que mudaria: `streamworks cli
      source-policy` e o source-health de sexta gravam
      `data/reports/<dia>/source_policy.json` com `mode: shadow` e
      `applied: false`.
- [x] Decisão auditável e rollback: cada fonte leva a frequência e o motivo,
      o relatório repete os limiares e lista as mudanças desde o anterior.
      Como nada é aplicado, não há o que reverter; aplicar fica para depois
      de alguns relatórios.

## Critérios de aceite

- [x] Relatório antes/depois por fonte e host, com cobertura de canais preservada:
      run `48dc5477`, 110.540 canais antes e depois; probe diário de
      244.200 s para 243.114 s (1.228 diárias, 22 semanais, 1 quarentena).

## Notas

- 2026-12-10: puxada do S09 para o S01. Medido no run publicado: o custo se
  concentra em fontes com canal exclusivo (uma gasta 46% do probe e entrega
  1.438 canais exclusivos), então a regra que nunca tira canal único economiza
  pouco (0,4%). A lista `review` mostra as fontes caras por canal exclusivo
  (`global-dearbulut-index`: 9.329 s para 5 canais) para decisão do dono.
