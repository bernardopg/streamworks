---
id: UX-11
title: "Acessibilidade: leitor de tela, escala de fonte e contraste"
status: To Do
assignee: bernardopg
parent: UX-00
priority: Medium
milestone: M4
sprint: S06
tags: [android, design, a11y]
related_tasks: [UX-02]
last_updated: 2026-12-27
---
## Descrição

Qualidade premium inclui funcionar com TalkBack, fonte grande e alto
contraste, no celular e na TV.

## Passos de implementação

- [x] Descrições e ordem de leitura em cartões, herói, player e navegação.
- [x] Fonte 1,3× sem texto cortado nas telas principais.
- [x] Alvos de toque ≥ 48 dp.

## Critérios de aceite

- [ ] Testes de semântica Compose e roteiro manual com TalkBack registrado.

## Notas

- 2026-12-27: testes de semântica em `CatalogAccessibilityTest` e roteiro em [android-review.md](../../docs/platforms/android-review.md). A conferência com fonte 1,3× no emulador achou o texto dos botões, dos chips e do campo de busca colado no topo do alvo de 48 dp; corrigido com `phoneTextTarget`. Falta executar o roteiro de TalkBack no aparelho e registrar o resultado.
