---
id: CFG-02
title: "Acessor comum e recarga ao vivo na Control Room, scheduler e Telegram"
status: To Do
assignee: bernardopg
parent: CFG-00
priority: High
milestone: M6
sprint: S09
tags: [config, backend, telegram]
related_tasks: [CFG-01]
last_updated: 2026-12-09
---
## Descrição

Hoje os ajustes valem no início do próximo run, e o bot, a Control Room e o
runner só releem o `.env` quando o contêiner é recriado. Gravar um ajuste
precisa valer para todos sem deploy, respeitando a precedência `.env` <
compose < UI.

## Passos de implementação

- [ ] Acessor comum lido por versão/mtime do arquivo de ajustes.
- [ ] Control Room relê no próximo request; bot e scheduler por polling barato ou sinal.
- [ ] Run em execução não muda no meio; registra a versão usada.
- [ ] UI mostra, por chave, onde e quando passou a valer.

## Critérios de aceite

- [ ] Teste: mudar uma chave pela API vale no próximo request, no próximo comando do bot e no próximo run.
- [ ] Precedência documentada preservada (teste com chave fixada no compose).
