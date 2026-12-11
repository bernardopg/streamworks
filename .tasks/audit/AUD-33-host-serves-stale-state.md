---
id: AUD-33
title: "Host serve estado velho na aba Operações"
status: Done
assignee: bernardopg
parent: AUD-00
priority: Medium
milestone: M13
sprint: S00
tags: [audit, medio, ops, fase-0]
related_tasks: [OPS-03, AUD-40]
last_updated: 2026-12-11
---
## Descrição

**Nível: Médio.** O painel de operação mostra agenda e último run errados e esconde a falha do enriquecimento.

A aba Operações lê `run-state/latest-*.json` e o cron antigo do container, que não são publicados para o host. `_catalog_metadata` filtra por `run_id` num `catalog.db` parado, e a exceção é engolida. O host guarda 38 GB de dados mortos do pipeline antigo.

### Evidência

Auditoria de 2026-12-10 no SHA `7490c22`. [M] é medido e [I] é inferido.

- `run-state/latest-daily.json` do host é de 2026-12-05 [M].
- Agenda mostrada: daily 00:00, full sáb 06:30, VOD dom 07:00; real: 04:00, qua 12:00, dom 12:00 (`control_room_overview.py:25` e `:263`) [M].
- `control_room_server.py:2792` → `iptv_catalog.py:2416` vazio para todo run desde 2026-12-05 [M].
- Host: `raw` 5,5 G, `normalized` 4 G, `reports` 6,8 G, `catalog.db` 15 GB parado [M].

### Impacto

Operação às cegas pela UI; 38 GB ocupados no host [M].

### Abordagem correta

O host lê só o que o cálculo publica: `run-summary.json` e `schedule.json` do pacote do run. Dados do pipeline saem do host.

## Passos de implementação

- [x] `publish_to_host.sh` envia a cada ciclo `latest-*.json`, `aux-*.json`, `schedule.json`,
      `compute-versions.json` e `host-deploy.json` de `data/run-state/` (filtros do rsync,
      sem os `run-<id>.json`).
- [x] A agenda sai de `schedule.json` dos timers (`systemd_schedule`), com o horário lido do
      `OnCalendar` de `deploy/systemd/laptop/` e os aliases `status`→`publish` e
      `vod-enrich`→`vod`; o cron do contêiner fica como fallback. O último run vem dos
      `latest-*.json` que agora chegam. O enriquecimento por `catalog.db` no host segue
      vazio por desenho (o banco do host está parado); o índice de canais já é montado no
      cálculo com o catálogo vivo.
- [x] `_catalog_metadata` registra no stderr o erro que engole, com o run.
- [x] Apagar os dados do pipeline antigo no host. Medido em 2026-12-10: `catalog.db` 15 GB,
      `reports` 6,8 GB, `raw` 5,5 GB, `normalized` 4 GB, `validated` 1,7 GB, `merged` 424 MB.
      Irreversível: aguarda confirmação do dono.

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [x] `test_schedule_prefers_the_systemd_timers_of_the_compute_machine`,
      `test_schedule_falls_back_to_cron_without_systemd_snapshot`,
      `test_describe_calendar_handles_lists_and_unknown_specs` e
      `test_publish_ships_the_run_state_the_host_shows`; falham sem a correção. O mypy achou
      no caminho uma constante `_WEEKDAYS` repetida, renomeada antes do merge.
- [x] `test_catalog_metadata_logs_the_error_it_swallows`.

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Idade do último run mostrado no host | 5 dias | ≤ 30 min após o run | aba Operações |
| Dados mortos no host | 38 GB | 0 | `du` no host |

- [x] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui (ver Notas).
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [x] Merge no `main` com o `CI ok` verde.

## Notas

- Medição de 2026-12-11: o host mostra o daily `d58fad7c` e o VOD `ef729713` com o mesmo `run-state` do cálculo (mesmo mtime; a publicação roda a cada poucos minutos), e `/api/freshness` dá a publicação com 0,03 h.
- Dados mortos no host: 38 GB → 0. Em 2026-12-10 foram para o NAS e saíram do host 33 GB (`catalog.db`, `raw`, `normalized`, `validated`, `merged`, relatórios antigos); em 2026-12-11, mais 4,3 GB de estado parado desde 2026-12-05 (caches de validação, cofre, `cache/ingest`, `vod-*`). O `data/` do host ficou com 5,8 GB, só relatórios publicados, fichas e cache de logos.
- PR #111 (`52b605e`), `CI ok` verde.
- 2026-12-10: implementada no branch `fix/aud-33-host-operations-state`, menos a limpeza dos
  ~33 GB no host, que espera o dono.
- Fase 0 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
