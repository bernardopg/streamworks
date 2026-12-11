---
id: AUD-11
title: "Daily descartado quando o lock dos jobs pesados está ocupado"
status: Done
assignee: bernardopg
parent: AUD-00
priority: High
milestone: M13
sprint: S00
tags: [audit, alto, ops, fase-0]
related_tasks: [PIPE-04]
last_updated: 2026-12-11
---
## Descrição

**Nível: Alto.** Uma full ou um VOD que passe das 04:00 custa um dia inteiro de frescor.

O daily usa espera de lock igual a 0 e termina `skipped` quando o lock está ocupado, sem reenfileirar.

### Evidência

Auditoria de 2026-12-10 no SHA `7490c22`. [M] é medido e [I] é inferido.

- `tools/ci/run_pipeline_remote.sh:108`: `STREAMWORKS_DAILY_LOCK_WAIT:-0` [M].
- Run `3194aa95` de 2026-12-04 terminou `skipped` com `lock_busy` [M].

### Impacto

+24 h de idade do catálogo a cada colisão [M].

### Abordagem correta

O daily espera o lock até um teto, ou é reenfileirado ao receber o código 75, e avisa no Telegram.

## Passos de implementação

- [x] `STREAMWORKS_DAILY_LOCK_WAIT` passa a ter padrão de 21.600 s (6 h) em
      `tools/ci/run_pipeline_remote.sh`; a espera já avisava no Telegram e na aba Operações.
- [x] Reenfileirar descartado: com 6 h de espera, só pula se outro job pesado segurar o lock
      além disso, e aí o aviso "Pipeline diário ignorado por lock" já sai; reenfileirar
      empilharia um daily atrás do job longo e sobreporia o daily seguinte.

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [x] `test_daily_waits_for_the_heavy_lock_by_default` (`tests/test_heavy_lock.py`); a espera e o
      timeout em si já são cobertos pelos testes do `heavy_lock.sh`.

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Dailies `skipped` por `lock_busy` | ≥ 1 (2026-12-04) | 0 | run-state |

- [x] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui (ver Notas).
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [x] Merge no `main` com o `CI ok` verde.

## Notas

- Medição de 2026-12-11 no run-state do cálculo: nenhum daily `skipped` por `lock_busy` desde o merge; os dailies de 2026-12-10 e 2026-12-11 (dois) terminaram `completed`. O último `lock_busy` foi o `daily-00` de 2026-12-04.
- PR #107 (`268f271`), `CI ok` verde.
- 2026-12-10: implementada no branch `fix/aud-11-34-35-agenda`.
- Fase 0 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
