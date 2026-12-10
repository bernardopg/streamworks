---
id: UX-09
title: "Movimento e estados: transições, esqueletos, vazio, erro e offline"
status: To Do
assignee: bernardopg
parent: UX-00
priority: Medium
milestone: M4
sprint: S06
tags: [android, design, motion]
related_tasks: [UX-02]
last_updated: 2026-12-09
---
## Descrição

Transições explicam de onde vem a tela; estados de carregamento, vazio, erro e
offline precisam parecer produto, não falha.

## Passos de implementação

- [ ] Transição de elemento compartilhado do cartão para a página de detalhes.
- [ ] Crossfade de imagens; esqueleto estático no `LOW`.
- [ ] Estados vazio, erro e offline com mensagem curta e ação.
- [ ] Nenhuma animação infinita ociosa (verificação automática com `uiautomator dump`).

## Critérios de aceite

- [ ] Gravações sem quadro em branco, salto de layout ou piscada entre telas.
