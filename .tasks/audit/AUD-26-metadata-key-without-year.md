---
id: AUD-26
title: "Chave da ficha VOD ignora o ano"
status: Done
assignee: bernardopg
parent: AUD-00
priority: Medium
milestone: M13
sprint: S00
tags: [audit, medio, vod, fase-1]
related_tasks: [AUD-28, AUD-32]
last_updated: 2026-12-16
---
## Descrição

**Nível: Médio.** Homônimos recebem a ficha errada, e a ponte IMDb dos addons erra junto.

`match_key` remove o ano do título, então "Ben-Hur" de 1959 e de 2016 dividem a mesma ficha.

### Evidência

Auditoria de 2026-12-10 no SHA `7490c22`. [M] é medido e [I] é inferido.

- `src/iptv_vod_metadata.py:79-93` remove o ano [M].
- 197 chaves com anos a mais de 2 anos de distância (Anaconda, Ben-Hur, A Múmia, Hércules) [M], e isso é só o piso.

### Impacto

Ao menos 197 títulos com ficha errada, pôster e sinopse incluídos [M].

### Abordagem correta

Chave (título, ano) quando há ano, e a ficha armazenada por `tmdb_id`, com o título apontando para ela.

## Passos de implementação

- [x] Chave composta (título, ano) com fallback para título quando não há ano (`meta_key`: `título|ano`; sem ano, só o título).
- [x] Tabela de fichas por `tmdb_id`; tabela de vínculo chave → `tmdb_id`. Trocado por uma linha por `título|ano` na mesma tabela `meta`: a ficha repetida custa pouco, e o leitor, a ponte IMDb e o retry do OMDb seguem sem tabela nova.
- [x] Migração do cache existente sem perder fichas. Gradual: a linha antiga, só com o título, serve quem não tem ano e quem tem ano a até 3 anos do da ficha (`sheet_fits`, a tolerância da busca); só o homônimo distante volta para a fila.

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [x] Teste: dois títulos homônimos com anos diferentes recebem fichas diferentes (`tests/test_vod_metadata_year_key.py`).
- [x] Teste de migração: cache antigo sintético migra sem perda (a ficha antiga serve o ano compatível sem consulta nova e deixa de servir o homônimo distante).

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Chaves com anos divergentes | 197 | 0 | consulta no cache de fichas |

- [x] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui (ver Notas).
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [x] Merge no `main` com o `CI ok` verde.

## Notas

- Medição de 2026-12-11 no cache de fichas da produção contra o `vod.db` do VOD `ef729713`, só leitura: 265 pares (título, ano) recebiam ficha de outro ano, a mais de 3 anos de distância (239 filmes em 207 chaves, 26 séries em 19 chaves). A auditoria contou 197 chaves por outro recorte. Com a correção, esses pares deixam de receber a ficha errada já no primeiro acesso e entram na fila do enrich: a fila de filmes vai de 5.992 para 6.231 e a de séries de 0 para 26. A meta (0) se confirma depois do VOD de 2026-12-13.
- O status fica em `To Do` com os passos marcados: AUD-03 e AUD-24 ocupam o WIP 2.
- Fase 1 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
- 2026-12-16, medição com o VOD `58cfffd0` (2026-12-13) e o cache de fichas da produção, só leitura, pelo `lookup_cached` do servidor: nenhum homônimo recebe ficha de outro ano. Sobram 22 pares de filme e 5 de série com ficha a mais de 3 anos do ano do título, e todos são números que fazem parte do nome ("Blade Runner 2049", "Mulher-Maravilha 1984", "Rua do Medo: 1978", "Argentina, 1985", "Koko in 1999"), achados de propósito pela passada `título ano` da busca. Meta atingida para o que ela mede.
- 2026-12-16: fechada. A correção entrou no PR #125 (`e716c05`) com o `CI ok` verde, e a meta foi medida acima com o VOD `58cfffd0`.
