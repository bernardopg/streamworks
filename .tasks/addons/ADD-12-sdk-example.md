---
id: ADD-12
title: "SDK e addon de exemplo: o catálogo do StreamWorks como addon"
status: In Progress
assignee: bernardopg
parent: ADD-00
priority: Low
milestone: M8
tags: [addons, docs, sdk]
related_tasks: [ADD-03]
last_updated: 2026-12-08
---
## Descrição

Quem quiser escrever um addon precisa de um modelo e de um verificador. O próprio catálogo publicado vira o exemplo.

## Passos de implementação

- [x] `streamworks addons check <url>`: valida manifesto e respostas e aponta o que o app vai ignorar. — `src/addon_check.py`; roda também por `python src/addon_registry.py check`, sem o pipeline.
- [x] Addon de exemplo em Python (stdlib + `aiohttp`) servindo um catálogo sintético; base dos testes de contrato. — `tools/addon_sdk/example_addon.py`, só stdlib: serve uma pasta de vídeos.
- [ ] Exportador: o catálogo do Control Room exposto como addon (com o token do aparelho na URL), para uso em outros clientes compatíveis.
- [ ] Guia em `docs/` e no site: como escrever, hospedar e instalar um addon; modelo de `manifest.json`.

## Critérios de aceite

- [ ] O addon de exemplo passa no verificador e instala no Hub e no Android.
- [ ] O exportador responde catálogo, ficha e streams de um catálogo sintético.
- [ ] `site` com `npm test` e `npm run build` verdes.

## Notas

Desenho, decisões e limites em [addons.md](../../docs/architecture/addons.md).

2026-12-07: o exemplo existe e é instalado de ponta a ponta em
`tests/test_addon_sdk_example.py`. Guia em `docs/integrations/addons.md`.
Faltam o verificador (`addons check`) e o exportador do catálogo.

2026-12-08: verificador pronto, conferido com o Cinemeta real (6 catálogos, 2 ignorados, 50 de 50 itens aceitos). Falta o exportador do catálogo.
