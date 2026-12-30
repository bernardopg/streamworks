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
last_updated: 2026-12-29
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
- [x] [PIPE-09](PIPE-09-notice-slates.md): Placa de aviso não passa como canal no ar
- [x] [PIPE-10](PIPE-10-batch-deadline-legacy.md): Prazo do lote vale também sem `on_live`

## Critérios de aceite

- [ ] Todas as filhas `Done`.
- [x] Fixture de escala (COV-13) roda o pipeline linear com < 1 GB de pico. Notas de 2026-12-29.
- [ ] Nenhuma perda de positivos únicos nas comparações de antes/depois.

## Notas

- 2026-12-29, [run 52620502372](https://github.com/bernardopg/streamworks/actions/runs/52620502372)
  do `pipeline-scale.yml`: 180 mil canais e 1,24 milhão de itens de VOD, um
  cgroup de 1 GiB por etapa, sem swap. Todas terminaram, sem OOM.

  | Etapa | Tempo | Maior processo |
  | --- | --- | --- |
  | merge | 115 s | 620 MiB |
  | normalize linear | 97 s | 582 MiB |
  | normalize de VOD | 178 s | 186 MiB |

  O contêiner encosta no limite porque a conta inclui o cache de arquivos, que
  o kernel devolve. Antes, o ensaio usava só mil canais e não provava nada sobre
  o linear. Não cobre o `catalog.db` cheio de produção nem canais repetidos: os
  180 mil são todos distintos.
