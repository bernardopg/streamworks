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
last_updated: 2026-12-26
---
## Descrição

Hoje os ajustes valem no início do próximo run, e o bot, a Control Room e o
runner só releem o `.env` quando o contêiner é recriado. Gravar um ajuste
precisa valer para todos sem deploy, respeitando a precedência `.env` <
compose < UI.

## Passos de implementação

- [x] Acessor comum lido por versão/mtime do arquivo de ajustes.
- [x] Control Room relê no próximo request; bot e scheduler por polling barato ou sinal.
- [x] Run em execução não muda no meio; registra a versão usada.
- [x] UI mostra, por chave, onde e quando passou a valer.

## Critérios de aceite

- [x] Teste: mudar uma chave pela API vale no próximo request, no próximo comando do bot e no próximo run.
- [x] Precedência documentada preservada (teste com chave fixada no compose).

## Notas

- 2026-12-26: `runtime_settings.get` relê o arquivo quando muda a data, o tamanho ou o inode. A Control Room e o bot usam o valor novo no pedido seguinte; cada job congela o ambiente no início e registra `STREAMWORKS_SETTINGS_VERSION`. A API expõe `version`, `updated_at` e `run_version`; mostrar isso por chave fica com a tela do Hub (CFG-05).

- 2026-12-26: a tela de Ajustes mostra quem lê cada chave, quando ela passa a valer e se o último run usou a versão atual.
