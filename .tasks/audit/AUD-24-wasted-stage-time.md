---
id: AUD-24
title: "Tempo gasto à toa em merge, normalize e perfis"
status: To Do
assignee: bernardopg
parent: AUD-00
priority: Medium
milestone: M13
sprint: S00
tags: [audit, medio, pipeline, fase-3]
related_tasks: [PIPE-02, PIPE-07]
last_updated: 2026-12-10
---
## Descrição

**Nível: Médio.** O daily leva quase três horas, e parte do tempo vai para trabalho repetido.

O merge do daily leva 2,7× o da full com o mesmo volume, o normalize 1,8×. O `catalog.db` tem 15,8 GB e recebe ingest de 693 mil entradas por run. `build_profiles` reparseia a playlist inteira para cada um dos 41 perfis.

### Evidência

Auditoria de 2026-12-10 no SHA `7490c22`. [M] é medido e [I] é inferido.

- Merge: 1.384 s no daily contra 511 s na full; normalize: 796 s contra 445 s [M].
- `catalog.db` local com 15,8 GB [M].
- `src/iptv_pipeline.py:11099` reparseia por perfil [M].

### Impacto

~20 min a mais por daily [M]; contenção no catálogo é a causa provável [I].

### Abordagem correta

Medir antes de mexer: perfil de I/O do merge, retenção e compactação do catálogo, parse único compartilhado pelos perfis.

## Passos de implementação

- [ ] Perfilar o merge do daily com o catálogo real (I/O e locks do SQLite).
- [ ] Retenção e `VACUUM` incremental do `catalog.db` (ligado à PIPE-07).
- [ ] `build_profiles` com um parse único e filtros em memória.

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [ ] Teste: `build_profiles` chama o parser uma vez para N perfis (mock contando chamadas).
- [ ] Teste: a saída dos perfis é idêntica antes e depois (fixture sintética).

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Merge do daily | 1.384 s | ≤ 600 s | relatório do daily |
| Normalize do daily | 796 s | ≤ 450 s | idem |
| Profiles | 449 s | ≤ 120 s | idem |
| `catalog.db` | 15,8 GB | < 5 GB | `du` |

- [ ] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui.
- [ ] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [ ] Merge no `main` com o `CI ok` verde.

## Notas

- Fase 3 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
