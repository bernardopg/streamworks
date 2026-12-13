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
last_updated: 2026-12-13
---
## Descrição

Em 2026-12-13 o Hub ganhou a página "No ar agora" (esportes ao vivo e a
seguir, programação por categoria, rota `GET /api/guide/now`), o início só
com favoritos e assistidos recentemente, e "Continue assistindo" dentro do
Cinema. O Android continua com herói, chips e fileiras por categoria, sem
programação.

## Passos de implementação

- [ ] Cliente de `/api/guide/now` no modo conectado, com o bearer do aparelho e cache curto.
- [ ] Destino "Ao vivo" (trilho da TV na ATV-05, barra do celular na UX-05): Esportes no ar e a seguir, depois categorias com programa atual e barra de progresso.
- [ ] Início: favoritos e assistidos recentemente primeiro; sem nenhum dos dois, o estado vazio leva a "Ao vivo" e ao Cinema.
- [ ] "Continue assistindo" de filmes e séries no Cinema.
- [ ] Sem servidor ou sem guia: a tela mostra as categorias sem programação, sem erro.
- [ ] Orçamento na caixa: lista paginada, sem imagem fora da tela.

## Critérios de aceite

- [ ] Na caixa, só com o controle: do início a um jogo ao vivo em ≤ 5 teclas.
- [ ] PSS e quadros sem regressão frente à linha de base da bancada (ATV-13).
- [ ] Capturas antes/depois no celular e na TV.
- [ ] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [ ] Merge no `main` com o `CI ok` verde.
