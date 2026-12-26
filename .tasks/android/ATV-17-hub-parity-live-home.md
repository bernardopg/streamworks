---
id: ATV-17
title: "Paridade com o Hub: "No ar agora" e início com favoritos e recentes"
status: To Do
assignee: bernardopg
parent: ATV-00
priority: Medium
milestone: M4
sprint: S04
tags: [android, tv, ui, epg]
related_tasks: [ATV-05, UX-04, CAT-02, HUB-10]
last_updated: 2026-12-26
---
## Descrição

Em 2026-12-13 o Hub ganhou a página "No ar agora" (esportes ao vivo e a
seguir, programação por categoria, rota `GET /api/guide/now`), o início só
com favoritos e assistidos recentemente, e "Continue assistindo" dentro do
Cinema. O Android continua com herói, chips e fileiras por categoria, sem
programação.

## Passos de implementação

- [x] Cliente de `/api/guide/now` no modo conectado, com o bearer do aparelho e cache curto.
- [x] Destino "Ao vivo" (trilho da TV na ATV-05, barra do celular na UX-05): Esportes no ar e a seguir, depois categorias com programa atual e barra de progresso.
- [x] Início: favoritos e assistidos recentemente primeiro; sem nenhum dos dois, o estado vazio leva a "Ao vivo" e ao Cinema.
- [x] "Continue assistindo" de filmes e séries no Cinema.
- [x] Sem servidor ou sem guia: a tela mostra as categorias sem programação, sem erro.
- [x] Orçamento na caixa: lista paginada, sem imagem fora da tela.

## Critérios de aceite

- [ ] Na caixa, só com o controle: do início a um jogo ao vivo em ≤ 5 teclas.
- [ ] PSS e quadros sem regressão frente à linha de base da bancada (ATV-13).
- [ ] Capturas antes/depois no celular e na TV.
- [ ] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [ ] Merge no `main` com o `CI ok` verde.

## Notas

- 2026-12-26: "Ao vivo" abre com os chips de categoria no topo e as fileiras do guia abaixo. Na primeira versão os chips ficavam no fim: quando o guia chegava, o foco puxava a tela para baixo e escondia os jogos. No emulador de TV, do início a um jogo ao vivo são 4 teclas (OK, baixo, OK, OK). Conferido com servidor sintético em TV API 24 e celular API 37. Faltam a caixa de referência, PSS e quadros.
