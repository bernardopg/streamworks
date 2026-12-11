---
id: AUD-08
title: "Colapso de host mistura runs VOD e linear"
status: Done
assignee: bernardopg
parent: AUD-00
priority: High
milestone: M13
sprint: S00
tags: [audit, alto, pipeline, fase-0]
related_tasks: [AUD-03, AUD-23]
last_updated: 2026-12-11
---
## Descrição

**Nível: Alto.** Um host estável no linear foi bloqueado por comparação com o pico de um run VOD, e o bloqueio vale para os dois.

`suggest_collapsed_hosts` compara o melhor run histórico com o atual lendo todos os `pipeline_runs`, sem separar o tipo do run. Um host com milhares de URLs no VOD e poucas no linear parece ter colapsado. A blocklist é única e o `normalize --vod` a aplica também.

### Evidência

Auditoria de 2026-12-10 no SHA `7490c22`. [M] é medido e [I] é inferido.

- `src/iptv_pipeline.py:2808` lê todos os runs [M].
- archive.org bloqueado em 2026-12-09 como "colapso 2652→18"; o pico de 2.652 veio do run VOD `38c9ec76` e o linear teve 18 ok estáveis [M].
- O daily de 2026-12-10 perdeu esses 18 [M]; o filtro do normalize (`:6313`) não olha o escopo [M].

### Impacto

18 canais perdidos hoje e cerca de 2,6 mil títulos no próximo VOD [I].

### Abordagem correta

Comparar só runs do mesmo tipo e manter blocklist por escopo (linear, VOD).

## Passos de implementação

- [x] `suggest_collapsed_hosts` e `suggest_blocked_hosts` excluem os runs VOD da janela
      (`run_id NOT IN json_each(?)`). O `catalog.db` não guarda o tipo do run; os runs VOD
      vêm de `data/vod-reports/<dia>/run-<id>.json` (`_vod_run_ids`), sem migração do banco
      de 15,8 GB.
- [x] Bloqueio automático grava `escopo canais` no comentário; `load_blocked_hosts(scope="vod")`
      o ignora e o `normalize --vod-only` usa esse escopo. Bloqueio manual continua valendo
      para os dois.
- [x] Na produção, em 2026-12-10, removidos os dois bloqueios de colapso ativos, ambos
      vindos de pico em run VOD: "colapso 2652->18" (archive.org) e "colapso 643->2". O
      código novo não sugere nenhum dos dois sobre o `catalog.db` real. Backup em
      `config/blocked_hosts.txt.bak-2026-12-10-aud08`.

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [x] `test_collapse_ignores_peak_from_vod_runs` e `test_dead_host_ignores_vod_runs`
      (`tests/test_ops_hardening.py`), os dois falham sem a correção.
- [x] `test_auto_block_is_live_scope_and_vod_normalize_ignores_it`: o filme do host com
      bloqueio automático passa no normalize do VOD; o do bloqueio manual sai.

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Hosts bloqueados por colapso entre tipos de run | 2 (archive.org e outro, 643->2) | 0 | relatório do host-block |
| Títulos VOD do archive.org | ~2,6 mil no run anterior | mantidos no VOD seguinte | `funnel.json` do VOD |

- [x] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui (ver Notas).
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [x] Merge no `main` com o `CI ok` verde.

## Notas

- Medição de 2026-12-11: o host-block não bloqueia mais host por colapso desde o merge (relatórios de 2026-12-09 e 2026-12-10: "nenhum host em colapso hoje"), e o archive.org não está na blocklist.
- Títulos do archive.org no VOD: 2.553 em `38c9ec76` (2026-12-06) e 2.540 em `ef729713` (2026-12-11), contados no `vod.db` de cada snapshot. Mantidos.
- PR #106 (`51bc301`), `CI ok` verde.
- 2026-12-10: implementada no branch `fix/aud-08-collapse-run-kind`. O benchmark do VOD
  sai no run de domingo, 2026-12-13.
- Fase 0 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
