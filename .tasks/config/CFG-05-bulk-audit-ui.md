---
id: CFG-05
title: "Ações em lote e tela do histórico de auditoria"
status: To Do
assignee: bernardopg
parent: CFG-00
priority: Medium
milestone: M6
sprint: S10
tags: [config, hub, audit]
related_tasks: [CFG-04]
last_updated: 2026-12-26
---
## Descrição

A API já grava auditoria (`audit=1`), mas não há tela. Listas grandes de
fontes pedem ações em lote (quarentena, reativar, bloquear, apagar).

## Passos de implementação

- [x] Seleção múltipla e ações em lote com confirmação e desfazer.
- [x] Tela de histórico: quem, quando, chave, antes e depois (segredo mascarado), com filtro.

## Critérios de aceite

- [x] Testes do Hub para lote e histórico; auditoria Playwright em 1440, 820 e 390 px sem rolagem horizontal.

## Notas

- 2026-12-26: seleção múltipla em Fontes, Filtros e Hosts bloqueados, com confirmação para apagar, desfazer e aviso dos itens que falharam. A aba Histórico filtra as últimas 100 mudanças por tipo e mascara URL e segredo. `e2e/settings.spec.ts` confere 1440, 820 e 390 px sem rolagem horizontal.
