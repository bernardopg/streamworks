---
id: CFG-07
title: "Documentação, E2E e demonstração da configuração ao vivo"
status: To Do
assignee: bernardopg
parent: CFG-00
priority: Medium
milestone: M6
sprint: S10
tags: [config, docs, e2e]
related_tasks: [CFG-02, COV-12]
last_updated: 2026-12-09
---
## Descrição

Fechar o épico com documentação em `docs/operations/` e prova ponta a ponta de
que mudar uma chave, uma fonte ou um host pela UI vale sem `docker compose up`.

## Passos de implementação

- [ ] Guia em `docs/operations/` com catálogo, precedência, segredos e auditoria.
- [ ] E2E contra backend real (COV-12) cobrindo mudança de chave e de fonte.

## Critérios de aceite

- [ ] E2E verde no CI; demonstração registrada no backlog local.
