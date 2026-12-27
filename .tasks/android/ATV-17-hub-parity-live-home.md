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
last_updated: 2026-12-27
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

- [x] Na caixa, só com o controle: do início a um jogo ao vivo em ≤ 5 teclas.
- [ ] PSS e quadros sem regressão frente à linha de base da bancada (ATV-13).
- [ ] Capturas antes/depois no celular e na TV.
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [x] Merge no `main` com o `CI ok` verde. PR #261, `320ad149`.

## Notas

- 2026-12-26: "Ao vivo" abre com os chips de categoria no topo e as fileiras do guia abaixo. Na primeira versão os chips ficavam no fim: quando o guia chegava, o foco puxava a tela para baixo e escondia os jogos. No emulador de TV, do início a um jogo ao vivo são 4 teclas (OK, baixo, OK, OK). Conferido com servidor sintético em TV API 24 e celular API 37. Faltam a caixa de referência, PSS e quadros.

- 2026-12-26, caixa de referência: 4 teclas do início ao jogo tocando (OK, baixo, OK, OK). A primeira medição reprovou a fluidez: 55–70% de quadros lentos em "Ao vivo" contra 36–40% da 1.27.1. Depois da correção são 36%, com a mesma mediana (30–31 ms). O critério de PSS e quadros continua aberto: o p90 é de 42–44 ms contra 38 ms e o PSS de 82 MB contra 75–78 MB. As telas comparadas são diferentes (a 1.27.1 não tinha guia nos cartões). Números em [android-benchmarks.md](../../docs/platforms/android-benchmarks.md).
