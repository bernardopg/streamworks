---
id: AUD-27
title: "Casamento com o TMDB falha em títulos grandes"
status: To Do
assignee: bernardopg
parent: AUD-00
priority: Medium
milestone: M13
sprint: S00
tags: [audit, medio, vod, fase-1]
related_tasks: [AUD-25, AUD-26]
last_updated: 2026-12-16
---
## Descrição

**Nível: Médio.** Séries com mais de mil episódios ficam sem ficha.

A busca é só em pt-BR, olha os 5 primeiros resultados e usa `SequenceMatcher` com `MIN_SCORE` 0,88. Não normaliza "&" e "e" nem acentos perdidos na fonte ("Calca" por "Calça"). Uma falha só é retentada depois de 30 dias.

### Evidência

Auditoria de 2026-12-10 no SHA `7490c22`. [M] é medido e [I] é inferido.

- Séries sem correspondência somam 11.247 episódios, por exemplo "Lei e Ordem Unidade de Vitimas Especiais" (1.064) e "Bob Esponja Calca Quadrada" (461) [M].
- Filmes sem correspondência somam 4.520 itens [M].

### Impacto

2.135 chaves de filme e 333 de série sem ficha [M].

### Abordagem correta

Segunda busca em en-US e pelo título original, normalização de conectivos e acentos, e uso do `tvg-id` ou de um id IMDb quando a fonte o traz.

## Passos de implementação

- [x] Normalizar "&"/"e", acentos e pontuação antes de comparar (`_canon` no `_name_score`).
- [x] Segunda busca em en-US e com o título original quando a primeira falha (variante com "&" em pt-BR, depois en-US; a busca olha 10 resultados em vez de 5).
- [x] Série com título de duas línguas colado ("Vidas Partidas Paramparca"): busca por pedaço do título, aceita só com prova das duas partes (`_split_search`, 2026-12-16).
- [ ] Usar id externo da fonte quando existir.
- [x] Retry de falha em 7 dias, não 30 (`MISS_TTL_DAYS`).

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [x] Teste com respostas TMDB gravadas (fixtures sintéticas): "Bob Esponja Calca Quadrada" casa com a série certa (`tests/test_vod_tmdb_matching.py`; falha com a janela de 5).
- [x] Teste: busca en-US é chamada só quando a pt-BR falha.

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Chaves de filme sem correspondência | 2.135 | < 800 | cache de fichas |
| Episódios de séries sem correspondência | 11.247 | < 3.000 | idem |

- [x] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui (ver Notas).
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [x] Merge no `main` com o `CI ok` verde.

## Notas

- Medição de 2026-12-11: os 554 filmes sem correspondência no VOD `38c9ec76` (2026-12-06) foram consultados de novo com o código novo, sem gravar no cache. 29 casaram (5,2%), todos conferidos à mão: sequências numeradas ("Harry Potter 1" a "8", "Batman 2") e títulos em inglês achados pela busca en-US.
- Os outros 525 são na maioria minisséries verticais dubladas e títulos bilíngues colados ("título pt título original"), que pedem outra regra. O passo do id externo continua aberto: o `vod.db` não guarda `tvg-id` nem id do IMDb.
- PR #122 (`ffb8433`), `CI ok` verde.
- 2026-12-11: código e testes no branch `fix/aud-27-tmdb-matching`. O passo do id externo fica aberto: o `vod.db` não guarda `tvg-id` nem id IMDb da fonte, então não há o que usar sem mudar o esquema (AUD-26/AUD-28).
- Fase 1 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
- 2026-12-16, medição no cache de fichas da produção contra o `vod.db` do VOD `58cfffd0` (2026-12-13), só leitura, com o mesmo `lookup_cached` do servidor: 4.122 pares de filme com `miss` (7.292 itens) e 2.814 ainda não consultados; 1.077 séries com `miss` (38.969 episódios). O catálogo mudou desde a linha de base (487.725 episódios de série contra o recorte de 2026-12-10), então 2.135 e 11.247 não são comparáveis direto; a meta segue aberta.
- 2026-12-16: das 25 séries sem ficha com mais episódios, 19 são novelas com o título pt-BR colado ao original ("Vidas Partidas Paramparca", "A Promessa La Promesa"), e "Bob Esponja Calca Quadrada" segue sem ficha porque o TMDB pt-BR agora chama a série só de "Bob Esponja" (a fixture de 2026-12-11 tinha o nome antigo). A busca por pedaço, consultada ao vivo sem gravar no cache, achou 10 das 30 séries com mais episódios (4.632 de 12.414 episódios, 236 chamadas), todas conferidas pelo nome original; as duas "A Promessa" (2019 e 2023) foram separadas certo. Nos filmes o mesmo corte achou 1 em 40 com 274 chamadas, por isso vale só para série. As fichas entram no enrich do VOD de 2026-12-20, quando os `miss` de 2026-12-11 vencem os 7 dias.
