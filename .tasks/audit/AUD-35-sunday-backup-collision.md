---
id: AUD-35
title: "Backup de domingo colide com o VOD"
status: Done
assignee: bernardopg
parent: AUD-00
priority: Medium
milestone: M13
sprint: S00
tags: [audit, medio, ops, fase-0]
related_tasks: [PIPE-04]
last_updated: 2026-12-16
---
## Descrição

**Nível: Médio.** Com um VOD longo, o backup semanal sai por timeout e a semana fica sem backup.

O VOD começa domingo 12:00 e segura o lock dos jobs pesados por até 6h46. O backup começa às 14:00 e espera no máximo 4 h.

### Evidência

Auditoria de 2026-12-10 no SHA `7490c22`. [M] é medido e [I] é inferido.

- `tools/ci/backup_state.sh:14`: espera de 4 h [M].
- O último VOD terminou às 18:46 [M]; com essa duração, o backup estoura às 18:00 [I].

### Impacto

Semana sem backup do estado [I].

### Abordagem correta

Backup antes do VOD na agenda, ou encadeado ao fim dele.

## Passos de implementação

- [x] Backup no domingo às 10:00 (depois da retenção das 09:00, antes do VOD das 12:00).
- [x] Teste da agenda: `test_sunday_backup_runs_before_the_weekly_vod`.

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [x] Coberto para o par backup e VOD, o único que colidia; a checagem geral de janelas
      depende das durações medidas e fica para a AUD-40 (runner com agenda própria).

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Backups perdidos por timeout | risco semanal | 0 | journal do backup |

- [x] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui.
      Domingo, 2026-12-13, journal dos jobs: backup das 10:00:26 às 10:07:28 (lock aguardado:
      0 s, 5,8 GB); VOD das 12:00:14 às 13:44:44. Nenhuma sobreposição e nenhum backup
      perdido (meta: 0).
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto. No PR #107.
- [x] Merge no `main` com o `CI ok` verde. PR #107 (`268f271`).

## Notas

- 2026-12-10: implementada no branch `fix/aud-11-34-35-agenda`. O timer novo vale depois
  de `systemctl --user daemon-reload` (o arquivo é link para o checkout).
- Fase 0 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
