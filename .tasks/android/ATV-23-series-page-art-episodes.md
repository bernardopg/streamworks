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
last_updated: 2026-12-27
---
## Descrição

A página da série abre sem capa e lista os episódios só por número. A sinopse já foi resolvida no `main`. (Achado 15.)

## Passos de implementação

- [ ] Achar onde a informação se perde: metadados do run, rota do servidor ou app.
- [ ] Servir a capa da série e o nome do episódio quando a fonte ou o TMDB tiverem.
- [ ] Sem capa, usar a arte gerada; sem nome, "Episódio N".

## Critérios de aceite

- [ ] Exemplo de contrato em `tests/fixtures/contracts/` com capa e nome de episódio.
- [ ] Teste Compose da página com e sem os dados.
- [ ] Conferido na caixa com uma série do catálogo.
- [ ] Gates do `AGENTS.md` verdes e merge no `main` com o `CI ok`.
