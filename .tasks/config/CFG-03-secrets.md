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
last_updated: 2026-12-09
---
## Descrição

Tokens (Telegram, TMDB, playlist, catálogo, controle) não podem voltar em
claro para a UI nem para logs.

## Passos de implementação

- [ ] Armazenamento em arquivo `0600` separado (ou `.env`), nunca em `runtime_settings.json`.
- [ ] API e UI mostram só "definido/ausente"; trocar e revogar com auditoria mascarada.
- [ ] Teste que varre respostas de API, logs e HTML atrás de segredos de teste.

## Critérios de aceite

- [ ] Nenhum segredo de teste aparece em resposta de API, log ou HTML.
