---
id: PIPE-09
title: "Placa de aviso não passa como canal no ar"
status: In Progress
assignee: bernardopg
parent: PIPE-00
priority: High
milestone: M5
sprint: S15
tags: [pipeline, validacao]
related_tasks: [CAT-10]
last_updated: 2026-12-27
---
## Descrição

Canais que só mostram "OFFLINE", "Stream Not on Air" ou o encerramento da Pluto TV passavam na validação, somando cerca de 5% da lista com as playlists vazias. (Achado 20.)

## Passos de implementação

- [x] Reconhecer a placa pelo primeiro quadro-chave e a playlist terminada sem trecho (PR #297).
- [x] Contar as placas em separado na trava de publicação (PR #297).
- [ ] Conferir um daily completo com a mudança no contêiner do pipeline.

## Critérios de aceite

- [x] Nenhuma recusa errada em 600 canais no ar.
- [ ] Daily publicado, com as placas contadas e sem disparar a trava.
- [ ] Merge no `main` com o `CI ok` verde.
