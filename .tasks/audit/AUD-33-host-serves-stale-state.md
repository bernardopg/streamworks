---
id: AUD-33
title: "Host serve estado velho na aba Operações"
status: To Do
assignee: bernardopg
parent: AUD-00
priority: Medium
milestone: M13
sprint: S00
tags: [audit, medio, ops, fase-0]
related_tasks: [OPS-03, AUD-40]
last_updated: 2026-12-10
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

- [ ] Publicar `latest-*.json` (ou um `run-summary.json`) e `schedule.json` gerado dos timers.
- [ ] Aba Operações lê esses arquivos; enriquecimento por catálogo desligado ou alimentado por metadados do pacote.
- [ ] Log de erro em vez de exceção engolida em `_catalog_metadata`.
- [ ] Apagar os dados do pipeline antigo no host (com backup antes).

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [ ] Teste: a aba Operações mostra a agenda do `schedule.json` sintético.
- [ ] Teste: falha em `_catalog_metadata` gera log de erro.

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Idade do último run mostrado no host | 5 dias | ≤ 30 min após o run | aba Operações |
| Dados mortos no host | 38 GB | 0 | `du` no host |

- [ ] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui.
- [ ] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [ ] Merge no `main` com o `CI ok` verde.

## Notas

- Fase 0 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
