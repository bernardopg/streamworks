---
id: ATV-03
title: "Modo TV e destaque de foco visível em todas as telas"
status: To Do
assignee: bernardopg
parent: ATV-00
priority: High
milestone: M4
tags: [android, tv, ui, focus]
related_tasks: [ATV-04, ATV-05]
last_updated: 2026-12-04
---
## Descrição

No D-pad o usuário não vê onde está: o ripple do Material 3 no foco é um véu
quase transparente sobre o fundo escuro, e só três componentes usam
`focusHalo`. Detectar a TV de forma robusta (há caixas que não declaram
`android.software.leanback`) e dar a todo `clickable` um foco claro, sem mudar
o celular.

## Passos de implementação

- [ ] `isTelevision(context)`: `UiModeManager` em modo televisão, `FEATURE_LEANBACK` ou `android.software.leanback_only`; teste unitário dos três caminhos.
- [ ] `LocalFormFactor` (`PHONE`, `TABLET`, `TV`) ao lado do `LocalDeviceProfile`.
- [ ] `TvFocusIndication` (`IndicationNodeFactory`): escala 1,06 por `graphicsLayer`, contorno branco de 3 dp e véu claro no foco; véu ao pressionar.
- [ ] Prover a indicação na raiz só quando `TV`; revisar os `clickable(indication = null)` que precisam de foco.
- [ ] Teste Compose: na TV, focar um cartão desenha o contorno (captura ou semântica); no celular, a indicação é a padrão.

## Critérios de aceite

- [ ] Em toda tela do emulador TV, cada seta move um destaque visível (capturas anexadas).
- [ ] Snapshots do celular sem diferença antes/depois.
- [ ] Animação de foco ≤ 150 ms, só em `graphicsLayer` (sem relayout).

## Notas

Rascunho de `TvFocus.kt` existe fora do Git (patch da caixa de referência); compilar e revisar antes de aproveitar.
