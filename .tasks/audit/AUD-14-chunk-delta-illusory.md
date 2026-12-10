---
id: AUD-14
title: "Delta por chunk do catálogo v2 é ilusório"
status: To Do
assignee: bernardopg
parent: AUD-00
priority: High
milestone: M13
sprint: S00
tags: [audit, alto, delivery, fase-2]
related_tasks: [AUD-39, AUD-15]
last_updated: 2026-12-10
---
## Descrição

**Nível: Alto.** O Android baixa quase o catálogo inteiro todo dia, mesmo quando pouco mudou.

Os chunks do v2 são páginas de 250 grupos em ordem por categoria. Um canal novo no começo da categoria desloca todas as páginas seguintes e muda o hash delas.

### Evidência

Auditoria de 2026-12-10 no SHA `7490c22`. [M] é medido e [I] é inferido.

- `control_room_server.py:268` pagina por categoria [M].
- Churn diário real por página não medido [I forte].

### Impacto

~40 MiB por sync na prática, no 4G e na TV de 1 GB [I].

### Abordagem correta

Particionar por `hash(key) % 64` (AUD-39): um canal novo muda um bucket.

## Passos de implementação

- [ ] Medir o churn entre dois runs reais do índice por página (v2) e por bucket (v3) antes de migrar.
- [ ] Buckets por hash no gerador v3.

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [ ] Teste: inserir um canal no começo da categoria muda 1 bucket no v3 e N páginas no v2.

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Bytes baixados por sync diário | ~40 MiB [I] | ≤ 1 MiB em dia típico | diff entre dois runs reais |

- [ ] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui.
- [ ] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [ ] Merge no `main` com o `CI ok` verde.

## Notas

- Fase 2 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
