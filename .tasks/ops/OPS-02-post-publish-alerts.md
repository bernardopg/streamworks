---
id: OPS-02
title: "Aviso no Telegram quando os derivados do snapshot falham"
status: Done
assignee: bernardopg
parent: OPS-00
priority: Medium
milestone: M10
sprint: S01
tags: [ops, telegram, catalog]
related_tasks: [CAT-03]
last_updated: 2026-12-09
---
## Descrição

`post_publish.sh` nunca reprova o run: se o índice ou a playlist do país
falham, o Hub cai no catálogo antigo e ninguém fica sabendo. O resultado de
cada passo vai só para o log do run.

## Passos de implementação

- [x] Gravar o resultado dos passos no estado do run (`run-state`):
      `run_state.py post-publish` grava `post_publish.steps`, `status` e
      `failed_steps` no run; `publish_status.py` leva o resultado do run mais
      recente ao host como `derivatives` no `pipeline-status.json`.
- [x] Aviso no Telegram e no Control Room quando um passo falha ou quando o
      índice publicado é de outro run: novo passo `index-check`
      (`channel_index_build.py --verify`, exit 2 com índice de outro run);
      `post_publish.sh` manda "Derivados do snapshot falharam" pela outbox com
      a chave `<run_id>:post-publish-failed` (respeita `--no-notify`); o card
      "Versões" da aba Operações mostra os passos e o aviso.
- [x] Teste do aviso com o `post_publish.sh` falhando:
      `tests/test_post_publish.py` (passo falhando grava `failed` no
      run-state real e chama o Telegram falso com a chave do run; sem falha
      ou com `STREAMWORKS_POST_PUBLISH_NOTIFY=0` não avisa; run manual sem
      chave; falha de gravação e de envio vão ao log).

## Critérios de aceite

- [x] Índice que não sai num run gera aviso no mesmo run:
      `test_failed_step_is_recorded_and_warned_in_the_same_run` (conferência
      do índice com rc=4 vira `post_publish.status = failed` e aviso com
      `run-ops02:post-publish-failed`). Gates em 2026-12-09: pytest 3196
      passed, cobertura 99,22%, exit 0; ShellCheck 0.12 limpo.

## Notas

- O `status: Done` entra no `main` com o merge do PR #82, que exige o
  `CI ok` verde.
