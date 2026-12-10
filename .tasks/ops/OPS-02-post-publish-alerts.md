---
id: OPS-02
title: "Aviso no Telegram quando os derivados do snapshot falham"
status: To Do
assignee: bernardopg
parent: OPS-00
priority: Medium
milestone: M10
sprint: S03
tags: [ops, telegram, catalog]
related_tasks: [CAT-03]
last_updated: 2026-12-09
---
## Descrição

`post_publish.sh` nunca reprova o run: se o índice ou a playlist do país
falham, o Hub cai no catálogo antigo e ninguém fica sabendo. O resultado de
cada passo vai só para o log do run.

## Passos de implementação

- [ ] Gravar o resultado dos passos no estado do run (`run-state`).
- [ ] Aviso no Telegram e no Control Room quando um passo falha ou quando o
      índice publicado é de outro run.
- [ ] Teste do aviso com o `post_publish.sh` falhando.

## Critérios de aceite

- [ ] Índice que não sai num run gera aviso no mesmo run.
