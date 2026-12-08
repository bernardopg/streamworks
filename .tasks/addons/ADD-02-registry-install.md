---
id: ADD-02
title: "Registro de addons no servidor: instalar, ordenar, saúde e cache"
status: Done
assignee: bernardopg
parent: ADD-00
priority: High
milestone: M8
tags: [addons, control-room]
related_tasks: [ADD-01, CFG-03]
last_updated: 2026-12-08
---
## Descrição

O Control Room guarda os addons instalados e responde por eles. URL de addon configurado costuma carregar token: é segredo.

## Passos de implementação

- [x] `data/addons.db` (SQLite): addon, URL, manifesto, ordem, habilitado, adulto liberado, última checagem, falhas seguidas. — `src/addon_registry.py`, arquivo 0600.
- [x] `POST /api/addons` instala por URL (token de controle); `PATCH`/`DELETE /api/addons/{id}`; `GET /api/addons` sem URL nem segredo. — alterar e remover são `POST /api/addons/update|remove|refresh`: o Control Room só fala GET e POST.
- [x] Atualização do manifesto a cada 24 h e sob pedido; troca de `id` vira addon novo, desabilitado. — `AddonRegistry.refresh` e `AddonHub._refresh_stale`.
- [x] Saúde: addon com 5 falhas seguidas sai das agregações por 15 min (circuito), visível na lista. — `record_failure`; estado `paused` na lista.
- [x] Cache em disco por addon e recurso, com `Cache-Control` do addon limitado a um teto. — `data/cache/addons/<addon>/`, tetos em `addon_hub.CACHE_TTL`.
- [x] CLI: `streamworks addons list|add|remove|enable|disable` (em `iptv_ops.build_parser`). — `_cmd_addons`; há também `refresh`.
- [x] Rota do gateway com o bearer do aparelho para leitura; escrita só com token de controle. — `/catalog/api/addons*` no Caddyfile e `/api/addons` em `GATEWAY_PROTECTED_PREFIXES`.

## Critérios de aceite

- [x] Instalar, desabilitar e remover um addon sintético pela API e pela CLI, com o estado persistido após reinício. — `test_install_persists_and_never_exposes_the_url`, `test_addons_command`.
- [x] Nenhuma URL de addon ou token em log, resposta de API ou HTML. — os testes procuram o segredo da URL em toda resposta e no cache.
- [x] Cobertura das linhas novas ≥ 80% e gate de 93% mantido. — 97% nos módulos novos; gate em 99,79%.

## Notas

Desenho, decisões e limites em [addons.md](../../docs/architecture/addons.md).

2026-12-07: implementado. Fecha como `Done` depois do merge com o `CI ok`.

2026-12-08: mergeado no PR #60 com o `CI ok` verde.
