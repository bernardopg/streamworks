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
last_updated: 2026-12-27
---
## Descrição

Transições explicam de onde vem a tela; estados de carregamento, vazio, erro e
offline precisam parecer produto, não falha.

## Passos de implementação

- [ ] Transição de elemento compartilhado do cartão para a página de detalhes. Espera a página de detalhes (UX-06).
- [x] Crossfade de imagens; esqueleto estático no `LOW`.
- [x] Estados vazio, erro e offline com mensagem curta e ação.
- [x] Nenhuma animação infinita ociosa (verificação automática com `uiautomator dump`). Com a tela inicial parada o comando termina em 3,8 s no emulador.

## Critérios de aceite

- [ ] Gravações sem quadro em branco, salto de layout ou piscada entre telas.

## Notas

- 2026-12-27: crossfade de 160 ms só no celular MID/HIGH; no LOW o esqueleto é sólido e os destaques não giram. Faltam a transição para a ficha e as gravações revistas quadro a quadro.
