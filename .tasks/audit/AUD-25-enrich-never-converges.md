---
id: AUD-25
title: "Enrich não converge e deixa as séries de fora"
status: Done
assignee: bernardopg
parent: AUD-00
priority: Medium
milestone: M13
sprint: S00
tags: [audit, medio, vod, fase-1]
related_tasks: [AUD-07, AUD-27]
last_updated: 2026-12-11
---
## Descrição

**Nível: Médio.** As séries não ganham ficha nova desde 15/11, e milhares de filmes nunca são consultados.

O orçamento de 3.000 consultas é compartilhado entre filmes e séries, e os filmes consomem tudo. A fila é ordenada por (sem ano, ordem alfabética), então títulos sem ano ficam sempre por último. Uma ficha com OMDb pendente vence em 1 dia e refaz a busca TMDB inteira só para tentar o OMDb, cuja cota é de 1.000 por dia, num job semanal.

### Evidência

Auditoria de 2026-12-10 no SHA `7490c22`. [M] é medido e [I] é inferido.

- `src/iptv_vod_metadata.py:469-472`: orçamento compartilhado; run de 2026-12-07 fez 3.000 consultas de filme e 0 de série [M].
- Cache de séries sem mudança desde 2026-11-15 [M].
- `:464-466`: fila por (sem ano, alfabética); 42.084 títulos sem ano [M].
- `:48` e `:355`: OMDb pendente vence em 1 dia; 14.653 fichas pendentes, `omdb_exhausted: true` [M].
- O enrich levou 8 min: o orçamento não protege nada [M].

### Impacto

9.815 chaves de filme e 1.916 de série nunca consultadas [M].

### Abordagem correta

Orçamento por tipo, fila pelo valor para o usuário (número de itens do título no catálogo) e retry do OMDb separado do TMDB, num job diário curto.

## Passos de implementação

- [x] Orçamento separado por tipo, configurável, com padrão que esvazia a fila em poucas semanas (`budget` vale por tipo; `IPTV_VOD_ENRICH_BUDGET_MOVIE`/`_SERIES`).
- [x] Fila ordenada pelo número de itens do título no `vod.db`, decrescente (`_catalog_weights`).
- [x] Retry só do OMDb para fichas pendentes, num job diário dentro da cota (`refresh_omdb`, comando `vod-omdb-refresh`, no fim do daily com 900). A pendência do OMDb deixou de vencer a ficha do TMDB.

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [x] Teste: com 5.000 filmes e 500 séries pendentes, as séries recebem consultas (`tests/test_vod_enrich_budget.py`).
- [x] Teste: a fila prioriza o título com mais itens.
- [x] Teste: retry do OMDb não chama o TMDB (mock contando chamadas).

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Chaves de filme com ficha | 18.974 de 30.924 (61,4%) | ≥ 90% | consulta cruzando `vod.db` e `vod_metadata.db` |
| Chaves de série com ficha | 7.825 de 10.074 | ≥ 90% | idem |
| Fichas com OMDb pendente | 14.653 | < 2.000 | idem |

- [x] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui (ver Notas).
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [x] Merge no `main` com o `CI ok` verde.

## Notas

- Medição de 2026-12-11, VOD `ef729713` (2026-12-11, disparado à mão) contra o VOD `38c9ec76` (2026-12-06), mesmo método (resumo final do `vod-runner-*.log`):
  - Consultas: 3.000 filmes e 0 séries → 3.000 filmes e 2.172 séries. As séries receberam consultas pela primeira vez.
  - Acerto: filmes 2.446/3.000 (81,5%) → 1.156/3.000 (38,5%); séries 1.113/2.172 (51,2%). A queda dos filmes vem da fila por peso: os títulos com mais itens agora são minisséries verticais dubladas, que o TMDB não tem. Não é regressão do casamento (ver AUD-27).
  - OMDb: o daily `d58fad7c` trouxe 900 notas com `vod-omdb-refresh`, sem consultar o TMDB.
  - PR #121 (`e7d4559`), `CI ok` verde.
- 2026-12-11: código e testes no branch `fix/aud-25-enrich-budget`.
- Fase 1 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
