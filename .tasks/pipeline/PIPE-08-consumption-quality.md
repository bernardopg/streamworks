---
id: PIPE-08
title: "Qualidade de consumo: startup, logos, EPG e VOD"
status: To Do
assignee: bernardopg
parent: PIPE-00
priority: Low
milestone: M5
sprint: S09
tags: [pipeline, quality, epg, logos]
related_tasks: [ATV-08]
last_updated: 2026-12-09
---
## Descrição

Aprovado pela validação não quer dizer bom de assistir: latência ausente em
parte dos aprovados, logos em ~54% dos publicados e feeds de EPG no teto de
tamanho. Medir o que o usuário sente, separado do probe.

## Passos de implementação

- [ ] Startup, buffering e fallback medidos no Hub e no Android, separados do probe.
- [ ] Logos: fontes confiáveis por canal, cache negativo com TTL, cobertura por fonte.
- [ ] EPG: cobertura por canal e por horário; `tvg-id` ambíguo.
- [ ] VOD: métricas separadas do linear.

## Critérios de aceite

- [ ] Métricas com denominador explícito e testes de identidade/fallback.
