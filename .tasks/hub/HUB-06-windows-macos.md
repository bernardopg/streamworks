---
id: HUB-06
title: "Avaliar Hub para Windows e macOS"
status: To Do
assignee: bernardopg
parent: HUB-00
priority: Low
milestone: M7
sprint: S12
tags: [hub, electron, distribution]
related_tasks: [HUB-04]
last_updated: 2026-12-30
---
## Descrição

O electron-builder empacota para Windows e macOS, mas exige assinatura (custo
de certificado) e CI próprio. Decidir pela demanda antes de investir.

## Passos de implementação

- [x] Levantar custo de assinatura e de CI. — [hub-windows-macos.md](../../docs/architecture/hub-windows-macos.md); parte dos preços veio de extrato de busca e está marcada lá.
- [x] Build não assinado de teste para medir o esforço. — `zip` dos dois sistemas montado no Linux; o instalador `nsis` não montou e nada foi executado em Windows ou macOS.

## Critérios de aceite

- [ ] Decisão registrada (fazer ou não) com custo estimado.

## Notas

- 2026-12-30: a análise recomenda não fazer agora. Falta a decisão do dono.
