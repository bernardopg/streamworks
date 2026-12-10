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
last_updated: 2026-12-10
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

- [ ] Normalizar "&"/"e", acentos e pontuação antes de comparar.
- [ ] Segunda busca em en-US e com o título original quando a primeira falha.
- [ ] Usar id externo da fonte quando existir.
- [ ] Retry de falha em 7 dias, não 30.

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [ ] Teste com respostas TMDB gravadas (fixtures sintéticas): "Bob Esponja Calca Quadrada" casa com a série certa.
- [ ] Teste: busca en-US é chamada só quando a pt-BR falha.

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Chaves de filme sem correspondência | 2.135 | < 800 | cache de fichas |
| Episódios de séries sem correspondência | 11.247 | < 3.000 | idem |

- [ ] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui.
- [ ] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [ ] Merge no `main` com o `CI ok` verde.

## Notas

- Fase 1 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
