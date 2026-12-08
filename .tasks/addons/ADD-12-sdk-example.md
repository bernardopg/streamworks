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
- [x] Exportador: o catálogo do Control Room exposto como addon (com o token do aparelho na URL), para uso em outros clientes compatíveis. — `src/addon_export.py`, rota `/addon/<token>/…` (gateway: `/catalog/addon/<token>/…`): filmes, séries e canais, mais streams por id do IMDb.
- [x] Guia em `docs/` e no site: como escrever, hospedar e instalar um addon; modelo de `manifest.json`. — `docs/integrations/addons.md` (escrever, conferir, rede local e usar o catálogo em outro app); o contrato do manifesto em `docs/architecture/addons.md`.

## Critérios de aceite

- [x] O addon de exemplo passa no verificador e instala no Hub e no Android. — `tests/test_addon_sdk_example.py`; instalado no Hub (PWA) e no Android nos emuladores em 2026-12-08.
- [x] O exportador responde catálogo, ficha e streams de um catálogo sintético. — `tests/test_addon_export.py`: passa no verificador e instala no agregador; conferido atrás de um Caddy real (token, codificação do caminho, sem cookie).
- [x] `site` com `npm test` e `npm run build` verdes. — 24 testes e 28 páginas em 2026-12-08.

## Notas

Desenho, decisões e limites em [addons.md](../../docs/architecture/addons.md).

2026-12-07: o exemplo existe e é instalado de ponta a ponta em
`tests/test_addon_sdk_example.py`. Guia em `docs/integrations/addons.md`.
Faltam o verificador (`addons check`) e o exportador do catálogo.

2026-12-08: verificador pronto, conferido com o Cinemeta real (6 catálogos, 2 ignorados, 50 de 50 itens aceitos). Falta o exportador do catálogo.

2026-12-08 (tarde): exportador pronto. Achado no caminho: o gateway devolvia o cookie do token de controle em toda resposta JSON; corrigido no servidor e no Caddyfile, com teste de regressão.
