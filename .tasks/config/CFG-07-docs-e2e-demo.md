---
id: CFG-07
title: "Documentação, E2E e demonstração da configuração ao vivo"
status: Done
assignee: bernardopg
parent: CFG-00
priority: Medium
milestone: M6
sprint: S10
tags: [config, docs, e2e]
related_tasks: [CFG-02, COV-12]
last_updated: 2026-12-27
---
## Descrição

Fechar o épico com documentação em `docs/operations/` e prova ponta a ponta de
que mudar uma chave, uma fonte ou um host pela UI vale sem `docker compose up`.

## Passos de implementação

- [x] Guia em `docs/operations/` com catálogo, precedência, segredos e auditoria.
- [x] E2E contra backend real (COV-12) cobrindo mudança de chave e de fonte.

## Critérios de aceite

- [x] E2E verde no CI; demonstração registrada no backlog local. PR #262, `6541f0ca`.

## Notas

- 2026-12-27: guia em `docs/operations/live-configuration.md`, publicado no site. `apps/hub/e2e/realBackend.spec.ts` altera pela interface um ajuste e um item de cada uma das seis listas, confere o arquivo gravado, desfaz e lê o histórico.
