---
id: ADD-02
title: "Registro de addons no servidor: instalar, ordenar, saúde e cache"
status: To Do
assignee: bernardopg
parent: ADD-00
priority: High
milestone: M8
tags: [addons, control-room]
related_tasks: [ADD-01, CFG-03]
last_updated: 2026-12-06
---
## Descrição

O Control Room guarda os addons instalados e responde por eles. URL de addon configurado costuma carregar token: é segredo.

## Passos de implementação

- [ ] `data/addons.db` (SQLite): addon, URL, manifesto, ordem, habilitado, adulto liberado, última checagem, falhas seguidas.
- [ ] `POST /api/addons` instala por URL (token de controle); `PATCH`/`DELETE /api/addons/{id}`; `GET /api/addons` sem URL nem segredo.
- [ ] Atualização do manifesto a cada 24 h e sob pedido; troca de `id` vira addon novo, desabilitado.
- [ ] Saúde: addon com 5 falhas seguidas sai das agregações por 15 min (circuito), visível na lista.
- [ ] Cache em disco por addon e recurso, com `Cache-Control` do addon limitado a um teto.
- [ ] CLI: `streamworks addons list|add|remove|enable|disable` (em `iptv_ops.build_parser`).
- [ ] Rota do gateway com o bearer do aparelho para leitura; escrita só com token de controle.

## Critérios de aceite

- [ ] Instalar, desabilitar e remover um addon sintético pela API e pela CLI, com o estado persistido após reinício.
- [ ] Nenhuma URL de addon ou token em log, resposta de API ou HTML.
- [ ] Cobertura das linhas novas ≥ 80% e gate de 93% mantido.

## Notas

Desenho, decisões e limites em [addons.md](../../docs/architecture/addons.md).
