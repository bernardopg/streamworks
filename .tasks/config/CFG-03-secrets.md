---
id: CFG-03
title: "Segredos fora de texto cru: definido/ausente, trocar e revogar"
status: To Do
assignee: bernardopg
parent: CFG-00
priority: High
milestone: M6
sprint: S09
tags: [config, security]
related_tasks: [CFG-02]
last_updated: 2026-12-26
---
## Descrição

Tokens (Telegram, TMDB, playlist, catálogo, controle) não podem voltar em
claro para a UI nem para logs.

## Passos de implementação

- [x] Armazenamento em arquivo `0600` separado (ou `.env`), nunca em `runtime_settings.json`.
- [x] API e UI mostram só "definido/ausente"; trocar e revogar com auditoria mascarada.
- [x] Teste que varre respostas de API, logs e HTML atrás de segredos de teste.

## Critérios de aceite

- [x] Nenhum segredo de teste aparece em resposta de API, log ou HTML.

## Notas

- 2026-12-26: `data/runtime_secrets.json` (0600, fora do rsync de `config/`), `GET` e `POST /api/secrets` só com metadados e auditoria "definido/ausente". O cookie da PWA deixou de carregar o token de controle. Exceção escrita no código: `/api/playlists` devolve o link do gateway com o `PLAYLIST_TOKEN` do ambiente, porque "Copiar link" serve a players externos. No Hub desktop o token de controle não é trocável, porque o Electron sorteia um a cada início. Falta a tela de trocar e revogar no Hub.

- 2026-12-26: a tela de segredos mostra definido ou ausente, a origem e a data, e permite trocar e revogar. O valor digitado não volta à tela nem aparece em mensagem de erro.
