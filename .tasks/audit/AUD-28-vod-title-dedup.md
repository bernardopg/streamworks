---
id: AUD-28
title: "Catálogo VOD sem dedup de título e com séries fragmentadas"
status: Done
assignee: bernardopg
parent: AUD-00
priority: Medium
milestone: M13
sprint: S00
tags: [audit, medio, vod, fase-2]
related_tasks: [AUD-26, AUD-39]
last_updated: 2026-12-24
---
## Descrição

**Nível: Médio.** O usuário vê o mesmo filme quatro vezes e escolhe a cópia na mão, sem troca automática quando uma URL morre.

O id de item é `sha256(url)` e `movies()` devolve uma linha por URL. O `series_id` usa `fold`, não `match_key`, e fragmenta séries com marcas como "(Legendado)".

### Evidência

Auditoria de 2026-12-10 no SHA `7490c22`. [M] é medido e [I] é inferido.

- 118.137 linhas para 30.924 títulos: 3,8 por título (`src/iptv_vod.py:348`) [M].
- 147.719 episódios com mais de uma URL; 185.605 linhas redundantes [M].
- 1.165 séries fragmentadas, como "One Piece" e "One Piece (Legendado)" (`:344`) [M].

### Impacto

Lista do Cinema 3,8× maior que o conteúdo real e sem fallback de fonte [M].

### Abordagem correta

Um título por (`tmdb_id`) ou por (chave, ano), com a lista de fontes ordenada por saúde e áudio. O player troca de fonte quando a atual falha.

## Passos de implementação

- [x] Tabela de títulos no `vod.db` (schema 3): `titles` e, em `items`, `title_id` e `source_rank`. O formato antigo da API continua sem `view`, e um snapshot antigo responde à visão nova com o formato antigo.
- [x] Séries unificadas pelo nome sem marcas ou pelo título oficial do TMDB, com o áudio como atributo da fonte. `series_aliases` mantém os ids antigos abrindo.
- [x] API `/api/vod/*` devolve títulos com fontes (`view=titles`, `/api/vod/sources`); Hub e Android tentam a próxima fonte em erro.

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [x] Teste: as cópias do mesmo filme viram 1 título com as fontes ordenadas (`test_copies_of_a_movie_become_one_title`, `test_sources_go_from_proven_and_dubbed_to_subtitled`, `test_second_source_comes_from_another_server`).
- [x] Teste: a série e a versão "(Legendado)" viram uma, com áudio por fonte (`test_series_join_by_name_or_official_title_only`).
- [x] Teste do Hub e do Android: erro na fonte 1 toca a fonte 2 (`VideoPlayer.test.tsx`, `vod.test.ts`, `VodSourcesTest.kt`). Conferido também no Safari do simulador de iOS, com duas fontes quebradas na cópia.

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Linhas de filme no catálogo | 118.137 | ≈ número de títulos (30,9 mil) | `vod.db` |
| Séries fragmentadas | 1.165 | < 50 | consulta por `match_key` |

- [x] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui.
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [x] Merge no `main` com o `CI ok` verde (PR #247).

Medido em 2026-12-24 sobre uma cópia do `vod.db` do run `c7e3abef`, antes e depois do agrupamento:

| Métrica | Antes | Depois |
|---|---|---|
| Linhas de filme | 171.118 | 28.841 títulos (mais 1.774 adultos, fora da lista) |
| Séries | 11.313 | 9.825 (1.488 fragmentos unidos) |

Repetido no `vod.db` do job em produção (run `7b85ae41`, 2026-12-24): 171.160
linhas de filme viraram 28.850 títulos, e as séries ficaram em 9.827.

## Notas

- Fase 2 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
