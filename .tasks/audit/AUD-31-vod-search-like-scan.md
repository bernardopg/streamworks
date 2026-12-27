---
id: AUD-31
title: "Busca VOD com LIKE varre 469 MB a cada tecla"
status: Done
assignee: bernardopg
parent: AUD-00
priority: Medium
milestone: M13
sprint: S00
tags: [audit, medio, vod, fase-2]
related_tasks: [AUD-18, AUD-32]
last_updated: 2026-12-27
---
## Descrição

**Nível: Médio.** A busca do Cinema pesa no host de 2 núcleos e fica lenta.

`iptv_vod_catalog.py` busca com `LIKE '%x%'`, que faz varredura completa do `vod.db`. `titles_matching` usa `LIMIT 400` e perde correspondências.

### Evidência

Auditoria de 2026-12-10 no SHA `7490c22`. [M] é medido e [I] é inferido.

- `src/iptv_vod_catalog.py:245` usa `LIKE '%x%'` [M].
- `vod.db` com 469 MB [M].

### Impacto

Latência de busca proporcional ao catálogo, no host mais fraco [I].

### Abordagem correta

A auditoria propôs FTS5. A medição de 2026-12-11 no `vod.db` do VOD `ef729713` (558.485 itens, 73.475 filmes) mostrou outra causa:

- O `LIKE` com `kind='movie'` já percorre só o índice `idx_items_kind_title`, não a tabela: ~7 ms no laptop [M].
- 60% do tempo de `movies()` era `_adult_genres`, um `SELECT DISTINCT genre` sobre o catálogo inteiro refeito a cada pedido [M].
- FTS5 `trigram` piorou termos comuns: "o" foi de 5 ms para 189 ms e "ab" de 7 ms para 117 ms [M]. Ficou de fora.

Correção: memorizar os gêneros adultos por geração do banco, um índice de cobertura `(kind, genre, title_search)` para a contagem da busca e `titles_matching` filtrando por todas as palavras da chave, sem teto.

## Passos de implementação

- [x] `_hidden_genres` memoriza `_adult_genres` por (banco, mtime, tabela); trocar o snapshot recalcula.
- [x] Índice `idx_items_kind_genre_title` no `build_vod_database`: +31 MB (8%) num banco de 384 MB [M]. Vale a partir do próximo VOD.
- [x] `titles_matching` exige todas as palavras da chave e não tem mais `LIMIT 400`.

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [x] Teste: `titles_matching` acha "Zz Amor" depois de 450 títulos com "amor" (`test_vod_titles_matching_has_no_cap_for_common_words`, falha sem a correção).
- [x] Teste: gêneros adultos calculados uma vez por geração e recalculados quando o banco muda (`test_adult_genres_are_computed_once_per_database_generation`, falha sem a correção).
- [x] Teste: a contagem da busca usa só o índice de cobertura (`test_search_count_reads_only_the_covering_index`).
- [x] Teste: acentos e caixa não importam, no meio do título (`test_movies_filter_by_query_country_and_genre`).

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Latência de `/api/vod/movies?q=` no host | não medida | p95 < 100 ms | `route_latency` da OPS-05 |
| `VodCatalog.movies()` no host, 20 chamadas, sem índice novo | p95 195 a 246 ms | p95 < 100 ms | script no contêiner do control-room, mesmo `vod.db` |

Medição de 2026-12-11 no host, no `vod.db` do VOD `ef729713`, antes e depois no mesmo processo:

| Busca | Antes p50 / p95 | Depois p50 / p95 |
|---|---|---|
| sem `q` | 139 / 239 ms | 28 / 30 ms |
| `amor` | 185 / 228 ms | 74 / 83 ms |
| `o` | 176 / 195 ms | 67 / 107 ms |
| `matrix` | 198 / 218 ms | 88 / 93 ms |
| `senhor dos aneis` | 199 / 246 ms | 89 / 94 ms |

O índice de cobertura ainda não está no banco do host. No laptop ele tirou mais 8 ms de cada busca com `q` (`amor` 25 → 17 ms); a confirmação no host fica para depois do VOD de 2026-12-13.

- [x] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui.
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [x] Merge no `main` com o `CI ok` verde.

## Notas

- Fase 2 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).

- 2026-12-27, VOD `7b85ae41` (28.850 filmes por título, 171.160 endereços), 20 chamadas no contêiner do control-room do host, já com o índice. Na visão por título, que o Hub e o Android pedem: sem `q` p95 23 ms, `amor` 82 ms, `o` 40 ms, `matrix` 56 ms; séries até 29 ms. Meta de 100 ms cumprida. A visão antiga, por endereço, fica entre 76 e 154 ms com um catálogo 2,3 vezes maior que o da linha de base, e só apps antigos a usam. Entregue no PR #130.
