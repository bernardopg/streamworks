---
id: ATV-23
title: "Página da série com capa e nome dos episódios"
status: Done
assignee: bernardopg
parent: ATV-00
priority: High
milestone: M4
sprint: S15
tags: [android, cinema, series]
related_tasks: [UX-06, ADD-23]
last_updated: 2026-12-28
---
## Descrição

A página da série abre sem capa e lista os episódios só por número. A sinopse já foi resolvida no `main`. (Achado 15.)

## Passos de implementação

- [x] Achar onde a informação se perde: metadados do run, rota do servidor ou app. — capa que o app não desenhava, nome do episódio que a rota não mandava e TMDB nunca consultado para episódios.
- [x] Servir a capa da série e o nome do episódio quando a fonte ou o TMDB tiverem. — `episode_title` em `/api/vod/series/<id>/episodes`.
- [x] Sem capa, usar a arte gerada; sem nome, "Episódio N". — `RemoteHubScreen.kt` e `episodeLabel`.

## Critérios de aceite

- [x] Exemplo de contrato em `tests/fixtures/contracts/` com capa e nome de episódio. — `vod-series-episodes.json` e `vod-series-episodes-unnamed.json`.
- [x] Teste Compose da página com e sem os dados. — `CatalogFeedbackTest`.
- [x] Conferido na caixa com uma série do catálogo. — 2026-12-28, candidata 1.28.0 na caixa, só com teclas: capa, sinopse, temporadas e episódio aberto.
- [x] Gates do `AGENTS.md` verdes e merge no `main` com o `CI ok`. — PRs #306 e #307, CI verde.
