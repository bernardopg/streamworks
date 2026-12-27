---
id: PIPE-03
title: "Fontes de VOD e de stream separadas, com cadência e saúde próprias"
status: Done
assignee: bernardopg
parent: PIPE-00
priority: High
milestone: M5
sprint: S07
tags: [pipeline, sources, vod, hub]
related_tasks: [PIPE-01, PIPE-04, CFG-04]
last_updated: 2026-12-27
---
## Descrição

O daily/full linear baixa e processa listas que são quase só filmes e séries.
Separar as fontes por tipo para o linear não carregar o VOD e o VOD ganhar
cadência, limites e quarentena próprios.

## Passos de implementação

- [x] Contar por arquivo `linear` e `vod` em `source_files` no merge.
- [x] `streamworks sources classify` (relatório) e `--apply` (move as linhas, com backup), no padrão de `apply_quarantine`: ≥ 90% VOD vira fonte VOD.
- [x] `config/sources-vod.txt` no mesmo formato de `sources.txt`; o daily/full baixa só `sources.txt`, o job de VOD só `sources-vod.txt`.
- [x] Saúde e quarentena do VOD pelas taxas de `vod-validated`, com limites próprios em `suggest_quarantine*`.
- [x] Hub, Configurações → Fontes: coluna e filtro "Tipo" (stream/VOD/misto) e criação no arquivo certo.
- [x] Descoberta: fonte nova classificada pelo primeiro fetch, não pelo nome.

## Critérios de aceite

- [x] Run linear não baixa fonte classificada como VOD; job de VOD não baixa fonte linear.
- [x] Classificação reproduzível com fixture sintética; `--apply` idempotente com backup.
- [x] Gates Python e Hub verdes. PR #262, `6541f0ca`.

## Notas

- 2026-12-26: `streamworks sources classify [--json]` lista fontes de VOD
  (≥ 90%), mistas e lineares pelo último merge, sem mudar configuração. O
  `--apply` e o `sources-vod.txt` seguem o plano de
  [vod-streaming.md](../../docs/operations/vod-streaming.md).

- 2026-12-27: `sources classify --dry-run` e `--apply` movem as fontes medidas com pelo menos 90% de VOD, com backup, retomada depois de interrupção e recusa de medição velha, cortada ou ambígua. O job semanal baixa `sources-vod.txt`; os canais dessas fontes entram no daily pela última coleta. Uma fonte fora do ar conserva a coleta anterior dela, sem cancelar o lote. O Hub mostra e filtra o tipo medido e separa as duas listas. Nada foi movido em produção: a ativação espera um merge completo já com as medições novas.
