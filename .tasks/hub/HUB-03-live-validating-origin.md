---
id: HUB-03
title: "Player ao vivo do Hub parado em "Validando origem""
status: To Do
assignee: bernardopg
parent: HUB-00
priority: High
milestone: M7
sprint: S02
tags: [hub, player, bug]
related_tasks: [SITE-01]
last_updated: 2026-12-09
---
## Descrição

Durante as capturas do site (SITE-01), o player ao vivo do Hub desktop ficou
parado em "Validando origem", embora a sonda IPC respondesse. Pode ser
regressão do fluxo de validação de origem; precisa de reprodução e teste.

## Passos de implementação

- [ ] Reproduzir com backend local e canal sintético; registrar em `testing/BUGS.md`.
- [ ] Teste que falha antes da correção (Vitest ou E2E Electron).
- [ ] Corrigir preservando os fallbacks de `docs/architecture/playback.md`.

## Critérios de aceite

- [ ] Ao vivo toca no Hub desktop; teste de regressão verde.
