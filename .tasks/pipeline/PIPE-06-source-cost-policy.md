---
id: PIPE-06
title: "Política de custo por fonte em modo sombra"
status: To Do
assignee: bernardopg
parent: PIPE-00
priority: Low
milestone: M5
sprint: S09
tags: [pipeline, sources, performance]
related_tasks: [PIPE-05]
last_updated: 2026-12-09
---
## Descrição

Poucas fontes concentram a maior parte do custo de validação e grupos
inteiros consomem tempo sem nenhuma aprovação. Propor ordem, frequência e
quarentena por custo por válido, sem remover canal único às cegas.

## Passos de implementação

- [ ] Ranking com custo por válido, contribuição única, diversidade e estabilidade em 7/30 dias.
- [ ] Modo sombra (dry-run) que só relata o que mudaria.
- [ ] Decisão auditável e rollback.

## Critérios de aceite

- [ ] Relatório antes/depois por fonte e host, com cobertura de canais preservada.
