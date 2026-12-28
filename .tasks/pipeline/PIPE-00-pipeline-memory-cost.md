---
id: PIPE-00
title: "Épico: pipeline em memória limitada e custo por positivo"
status: To Do
assignee: bernardopg
priority: High
milestone: M5
sprint: S07
tags: [epic, pipeline, memory, performance]
related_tasks: [PIPE-01, COV-13]
last_updated: 2026-12-09
---
## Descrição

O pipeline precisa caber num servidor doméstico modesto mesmo com listas de
VOD grandes, e gastar o tempo de validação onde há canal novo. Primeiro a
memória (VOD fora do caminho do linear), depois o tempo (preflight, catálogo)
e por fim a qualidade do que é publicado. O acompanhamento operacional das
runs em produção fica no backlog local.

## Passos de implementação

- [x] [PIPE-01](PIPE-01-vod-streaming-spill.md): VOD do merge em streaming para disco, com dedup por hash
- [x] [PIPE-02](PIPE-02-merge-memory-diet.md): Dieta de memória do merge linear
- [x] [PIPE-03](PIPE-03-vod-sources-split.md): Fontes de VOD e de stream separadas, com cadência e saúde próprias
- [x] [PIPE-04](PIPE-04-cadence-global-lock.md): Cadência por tipo de run e lock global
- [ ] [PIPE-05](PIPE-05-preflight-fairness.md): Preflight em janela deslizante e justiça por host
- [x] [PIPE-06](PIPE-06-source-cost-policy.md): Política de custo por fonte em modo sombra
- [ ] [PIPE-07](PIPE-07-catalog-persist-cost.md): Custo de catálogo e serialização no merge e no normalize
- [x] [PIPE-08](PIPE-08-consumption-quality.md): Qualidade de consumo: startup, logos, EPG e VOD
- [ ] [PIPE-09](PIPE-09-notice-slates.md): Placa de aviso não passa como canal no ar
- [ ] [PIPE-10](PIPE-10-batch-deadline-legacy.md): Prazo do lote vale também sem `on_live`

## Critérios de aceite

- [ ] Todas as filhas `Done`.
- [ ] Fixture de escala (COV-13) roda o pipeline linear com < 1 GB de pico.
- [ ] Nenhuma perda de positivos únicos nas comparações de antes/depois.
