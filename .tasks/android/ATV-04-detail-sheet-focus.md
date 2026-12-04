---
id: ATV-04
title: "Ficha do canal e overlays operáveis só com o D-pad"
status: To Do
assignee: bernardopg
parent: ATV-00
priority: High
milestone: M4
tags: [android, tv, ui, focus, bug]
related_tasks: [ATV-03, ATV-06]
last_updated: 2026-12-04
---
## Descrição

`ChannelDetailSheet` é um `Box` desenhado sobre a grade, na mesma composição,
sem `FocusRequester`. Ao abrir, o foco fica no cartão de trás: setas e OK agem
na tela escondida e "Assistir agora" não é acionável pelo controle.
Reproduzido na caixa de referência (2026-12-03) e no emulador API 24
(2026-12-04). Hoje não dá para tocar um canal na TV.

## Passos de implementação

- [ ] Teste instrumentado que falha hoje: abrir a ficha com OK e conferir que o foco está em "Assistir agora".
- [ ] `FocusRequester` em "Assistir agora" com `requestFocus()` ao abrir.
- [ ] `focusGroup()` + `focusProperties { onExit = { cancelFocusChange() } }` na coluna da ficha.
- [ ] `BackHandler` fecha a ficha e devolve o foco ao cartão que a abriu.
- [ ] Foco visível em favorito e nos chips de fontes (`VariantChip`).
- [ ] Mesma revisão em `PlayerSettingsSheet` (`ModalBottomSheet`), drawer e overlays de `RemoteHubScreen`.

## Critérios de aceite

- [ ] OK no cartão abre a ficha com foco em "Assistir agora"; OK toca.
- [ ] Setas não saem da ficha; voltar fecha e o foco volta ao mesmo cartão.
- [ ] Teste de regressão verde no API 24 TV, com registro em `testing/BUGS.md`.
