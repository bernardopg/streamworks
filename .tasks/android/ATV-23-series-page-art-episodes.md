---
id: ATV-23
title: "Página da série com capa e nome dos episódios"
status: To Do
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
- [ ] Sem capa, usar a arte gerada; sem nome, "Episódio N".

## Critérios de aceite

- [x] Exemplo de contrato em `tests/fixtures/contracts/` com capa e nome de episódio. — `vod-series-episodes.json` e `vod-series-episodes-unnamed.json`.
- [ ] Teste Compose da página com e sem os dados.
- [ ] Conferido na caixa com uma série do catálogo.
- [ ] Gates do `AGENTS.md` verdes e merge no `main` com o `CI ok`.
