---
id: CAT-09
title: "Cinema e Programas abrem pelo que interessa, não por símbolos"
status: Done
assignee: bernardopg
parent: CAT-00
priority: High
milestone: M9
sprint: S15
tags: [catalogo, vod]
related_tasks: [ADD-23, AUD-28]
last_updated: 2026-12-28
---
## Descrição

Cinema abre em ordem alfabética, começando por títulos com "#". Programas começa por comerciais dos anos 50. (Achado 18.)

## Passos de implementação

- [x] Definir a ordem padrão com o que o catálogo já tem: capa, nota, ano e data de entrada. Título que começa por símbolo não ganha a frente. — capa, nota ponderada pelos votos e ano, em `src/vod_order.py`. A data de entrada ficou fora: o catálogo é refeito a cada geração e não a guarda.
- [x] Aplicar no servidor, para Hub e Android receberem a mesma ordem. — coluna `list_order` no snapshot de VOD.
- [x] Manter a ordem A–Z como opção e a paginação estável. — `sort=title` e seletor "Ordem" no Hub.

## Critérios de aceite

- [x] Teste: a primeira página só tem título com capa, quando houver bastante. — `test_first_page_has_only_covers_when_there_are_enough`.
- [x] Teste: nenhuma repetição ou falta entre páginas. — `test_pages_neither_repeat_nor_skip`.
- [x] Hub e Android mostram a mesma primeira página. — o app usa a ordem do servidor e oferece Destaques e A–Z.
- [x] Gates do `AGENTS.md` verdes e merge no `main` com o `CI ok`. — PRs #306, #307 e #310, CI verde.

## Notas

- 2026-12-28: no catálogo de verdade, Destaques abria por títulos obscuros com nota 9 no IMDb e poucas dezenas de votos. A nota do IMDb passou a pesar pelos votos do TMDB, e o voto neutro subiu de 100 para 500. A primeira página agora traz títulos conhecidos em Filmes e em Séries.
