---
id: UX-07
title: "Busca dedicada com resultados instantâneos"
status: To Do
assignee: bernardopg
parent: UX-00
priority: Medium
milestone: M4
sprint: S05
tags: [android, design, search]
related_tasks: [UX-05, ATV-11]
last_updated: 2026-12-27
---
## Descrição

A busca precisa ser uma seção própria: resultados enquanto digita, agrupados
por tipo, com buscas recentes e estado vazio útil.

## Passos de implementação

- [x] Resultados agrupados (canais, filmes, séries) com debounce e sem travar a digitação. Canais locais após 120 ms, fora da thread principal; Cinema após 300 ms, com cancelamento da busca anterior (`CinemaSearchTest`).
- [x] Buscas recentes e sugestões por categoria quando o campo está vazio.
- [x] Estado sem resultado com sugestão de termos.

## Critérios de aceite

- [x] Teste do filtro com catálogo sintético de 30 mil itens: resposta ≤ 100 ms fora da thread principal.

## Notas

- 2026-12-27: filtro com 30 mil canais em 25 ms na JVM (`CatalogResultsTest`). Tela conferida no emulador de celular com fonte 1,3×: recentes, categorias, qualidade e resultados.
