---
id: AUD-34
title: "Agendamento em dobro latente no compose"
status: Done
assignee: bernardopg
parent: AUD-00
priority: Medium
milestone: M13
sprint: S00
tags: [audit, medio, ops, fase-0]
related_tasks: [PIPE-04]
last_updated: 2026-12-11
---
## Descrição

**Nível: Médio.** Um `docker compose up -d` sem o override ressuscita o cron antigo e roda o daily duas vezes.

No `compose.yml` base, o `scheduler` tem cron e `restart: unless-stopped`. Só o override do laptop o desliga.

### Evidência

Auditoria de 2026-12-10 no SHA `7490c22`. [M] é medido e [I] é inferido.

- Runs `daily-00` do cron do container em 2026-12-04, 12-05 e 12-07, terminados `orphaned_after_restart`, junto com os timers [M].

### Impacto

Runs duplicados disputando o lock e o disco [M].

### Abordagem correta

O cron sai da base e vai para um profile opcional; os timers são a única agenda.

## Passos de implementação

- [x] `scheduler` no profile `container-cron` em `deploy/docker/compose.yml`. Conferido:
      `docker compose -f compose.yml config --services` não lista mais o `scheduler`, e
      `docker compose run scheduler` (o que os timers usam) continua funcionando.
- [x] Teste do compose: `test_container_cron_is_opt_in` (`tests/test_heavy_lock.py`).

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [x] Mesmo teste, lendo o `compose.yml` com `yaml.safe_load`.

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Runs `daily-00` do cron do container | 3 em 2026-12 | 0 | run-state |

- [x] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui (ver Notas).
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [x] Merge no `main` com o `CI ok` verde.

## Notas

- Medição de 2026-12-11 no run-state do cálculo: o último run `daily-00` do cron do container foi em 2026-12-07; nenhum depois do merge. Todos os dailies desde 2026-12-08 são `daily-laptop`.
- PR #107 (`268f271`), `CI ok` verde.
- 2026-12-10: implementada no branch `fix/aud-11-34-35-agenda`.
- Fase 0 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
