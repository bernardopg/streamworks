---
id: AUD-30
title: "Gêneros de VOD fragmentados"
status: Done
assignee: bernardopg
parent: AUD-00
priority: Medium
milestone: M13
sprint: S00
tags: [audit, medio, vod, fase-2]
related_tasks: [AUD-28, AUD-39]
last_updated: 2026-12-24
---
## Descrição

**Nível: Médio.** O mesmo gênero aparece em três facetas diferentes no Cinema.

O gênero vem do `group-title` da fonte, com variações de separador e prefixo. O campo `genres` do TMDB já está no cache e não é usado nos filtros.

### Evidência

Auditoria de 2026-12-10 no SHA `7490c22`. [M] é medido e [I] é inferido.

- "Filmes - Drama" (8.584), "Filmes | Drama" (2.624) e "Drama" (2.791) como facetas separadas [M].

### Impacto

Filtros de gênero do Cinema incompletos e repetidos [M].

### Abordagem correta

Gênero canônico a partir do TMDB quando há ficha, e normalização do `group-title` como fallback.

## Passos de implementação

- [x] Tabela de gêneros canônicos (pt-BR) e mapa de sinônimos (`src/vod_titles.py`).
- [x] Gênero do TMDB tem precedência; `group-title` normalizado como fallback.
- [x] Facetas do `/api/vod/*` sobre o gênero canônico, com `view=titles`.

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [x] Teste: os três rótulos de drama viram um gênero (`test_shelf_names_become_canonical_genres`).
- [x] Teste: título com ficha usa os gêneros do TMDB (`test_sheet_genres_win_and_the_shelf_only_adds_what_tmdb_lacks`).

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Facetas de gênero distintas | não medido (dezenas com sinônimos) | ≤ 25 canônicas | `/api/vod/summary` |

- [x] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui.
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [x] Merge no `main` com o `CI ok` verde (PR #247).

Medido em 2026-12-24 sobre uma cópia do `vod.db` do run `c7e3abef`: 234 facetas viraram 25, e 629 dos 28.841 títulos ficam sem gênero. Repetido em produção no run `7b85ae41`: 25 gêneros em `/api/vod/summary?view=titles`.

## Notas

- Fase 2 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
