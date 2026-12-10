---
id: AUD-35
title: "Backup de domingo colide com o VOD"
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

- [ ] Mover o backup para antes do VOD (por exemplo, domingo 09:00).
- [ ] Teste da agenda que reprova janelas sobrepostas além da espera do lock.

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [ ] Teste: a agenda dos timers não tem job com início dentro da duração típica de outro job maior que a espera do lock.

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Backups perdidos por timeout | risco semanal | 0 | journal do backup |

- [ ] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui.
- [ ] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [ ] Merge no `main` com o `CI ok` verde.

## Notas

- Fase 0 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
