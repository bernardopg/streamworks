---
id: ADD-24
title: "Addon lento avisa e entra quando responde"
status: To Do
assignee: bernardopg
parent: ADD-00
priority: High
milestone: M8
sprint: S15
tags: [addons, android, hub]
related_tasks: [ADD-03, ADD-05]
last_updated: 2026-12-27
---
## Descrição

Na aba Addons, a primeira abertura trouxe 222 títulos e a segunda 443: o catálogo que estoura o prazo some sem aviso. (Achado 11.)

## Passos de implementação

- [ ] No agregador, devolver quais addons passaram do prazo ou falharam, sem quebrar os clientes atuais.
- [ ] No Hub e no Android, dizer qual addon não respondeu e oferecer nova tentativa.
- [ ] Trazer o catálogo atrasado sem refazer os que já vieram.

## Critérios de aceite

- [ ] Teste do agregador com um addon sintético lento e um que falha.
- [ ] Exemplo de contrato em `tests/fixtures/contracts/`.
- [ ] Teste do aviso no Hub e no Android.
- [ ] Gates do `AGENTS.md` verdes e merge no `main` com o `CI ok`.
