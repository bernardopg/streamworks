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
last_updated: 2026-12-09
---
## Descrição

A busca precisa ser uma seção própria: resultados enquanto digita, agrupados
por tipo, com buscas recentes e estado vazio útil.

## Passos de implementação

- [ ] Resultados agrupados (canais, filmes, séries) com debounce e sem travar a digitação.
- [ ] Buscas recentes e sugestões por categoria quando o campo está vazio.
- [ ] Estado sem resultado com sugestão de termos.

## Critérios de aceite

- [ ] Teste do filtro com catálogo sintético de 30 mil itens: resposta ≤ 100 ms fora da thread principal.
