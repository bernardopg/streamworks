---
id: AUD-34
title: "Agendamento em dobro latente no compose"
status: To Do
assignee: bernardopg
parent: AUD-00
priority: Medium
milestone: M13
sprint: S00
tags: [audit, medio, ops, fase-0]
related_tasks: [PIPE-04]
last_updated: 2026-12-10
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

- [ ] Mover o cron do `scheduler` para um profile `container-cron`.
- [ ] Teste do compose que reprova cron ativo sem profile.

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [ ] Teste em `tests/`: `docker compose config` da base não tem serviço com cron fora de profile.

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Runs `daily-00` do cron do container | 3 em 2026-12 | 0 | run-state |

- [ ] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui.
- [ ] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [ ] Merge no `main` com o `CI ok` verde.

## Notas

- Fase 0 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
