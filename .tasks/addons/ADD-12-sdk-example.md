---
id: ADD-12
title: "SDK e addon de exemplo: o catálogo do StreamWorks como addon"
status: To Do
assignee: bernardopg
parent: ADD-00
priority: Low
milestone: M8
tags: [addons, docs, sdk]
related_tasks: [ADD-03]
last_updated: 2026-12-06
---
## Descrição

Quem quiser escrever um addon precisa de um modelo e de um verificador. O próprio catálogo publicado vira o exemplo.

## Passos de implementação

- [ ] `streamworks addons check <url>`: valida manifesto e respostas e aponta o que o app vai ignorar.
- [ ] Addon de exemplo em Python (stdlib + `aiohttp`) servindo um catálogo sintético; base dos testes de contrato.
- [ ] Exportador: o catálogo do Control Room exposto como addon (com o token do aparelho na URL), para uso em outros clientes compatíveis.
- [ ] Guia em `docs/` e no site: como escrever, hospedar e instalar um addon; modelo de `manifest.json`.

## Critérios de aceite

- [ ] O addon de exemplo passa no verificador e instala no Hub e no Android.
- [ ] O exportador responde catálogo, ficha e streams de um catálogo sintético.
- [ ] `site` com `npm test` e `npm run build` verdes.

## Notas

Desenho, decisões e limites em [addons.md](../../docs/architecture/addons.md).
