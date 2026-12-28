---
id: ADD-24
title: "Addon lento avisa e entra quando responde"
status: Done
assignee: bernardopg
parent: ADD-00
priority: High
milestone: M8
sprint: S15
tags: [addons, android, hub]
related_tasks: [ADD-03, ADD-05]
last_updated: 2026-12-28
---
## Descrição

Na aba Addons, a primeira abertura trouxe 222 títulos e a segunda 443: o catálogo que estoura o prazo some sem aviso. (Achado 11.)

## Passos de implementação

- [x] No agregador, devolver quais addons passaram do prazo ou falharam, sem quebrar os clientes atuais. — campo `unanswered` em `/api/addons/catalog`, `/search` e `/catalogs` (`src/addon_late.py`).
- [x] No Hub e no Android, dizer qual addon não respondeu e oferecer nova tentativa. — `AddonRetry.kt` no Android.
- [x] Trazer o catálogo atrasado sem refazer os que já vieram. — só a fileira ausente é pedida de novo.

## Critérios de aceite

- [x] Teste do agregador com um addon sintético lento e um que falha. — `test_search_names_the_slow_and_the_broken_addon`.
- [x] Exemplo de contrato em `tests/fixtures/contracts/`. — `addons-catalog-late.json`, `addons-search-late.json`, `addons-catalogs-paused.json`.
- [x] Teste do aviso no Hub e no Android. — `AddonRetryTest` no Android; testes da busca e do Cinema no Hub.
- [x] Gates do `AGENTS.md` verdes e merge no `main` com o `CI ok`. — PRs #306 e #307, CI verde.
