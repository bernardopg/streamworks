---
id: AUD-28
title: "Catálogo VOD sem dedup de título e com séries fragmentadas"
status: To Do
assignee: bernardopg
parent: AUD-00
priority: Medium
milestone: M13
sprint: S00
tags: [audit, medio, vod, fase-2]
related_tasks: [AUD-26, AUD-39]
last_updated: 2026-12-10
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

- [ ] Tabela de títulos e tabela de fontes no `vod.db`, mantendo o hash atual do snapshot estável para clientes antigos durante a transição.
- [ ] `series_id` por `match_key` com as marcas de áudio virando atributo da fonte.
- [ ] API `/api/vod/*` devolve títulos com fontes; player tenta a próxima fonte em erro.

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [ ] Teste: 4 URLs do mesmo filme viram 1 título com 4 fontes ordenadas por saúde.
- [ ] Teste: "One Piece" e "One Piece (Legendado)" viram uma série com áudio por fonte.
- [ ] Teste do Hub e do Android: erro na fonte 1 toca a fonte 2.

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Linhas de filme no catálogo | 118.137 | ≈ número de títulos (30,9 mil) | `vod.db` |
| Séries fragmentadas | 1.165 | < 50 | consulta por `match_key` |

- [ ] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui.
- [ ] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [ ] Merge no `main` com o `CI ok` verde.

## Notas

- Fase 2 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
