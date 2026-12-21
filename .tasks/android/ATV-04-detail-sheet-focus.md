---
id: ATV-04
title: "Ficha do canal e overlays operáveis só com o D-pad"
status: Done
assignee: bernardopg
parent: ATV-00
priority: High
milestone: M4
sprint: S02
tags: [android, tv, ui, focus, bug]
related_tasks: [ATV-03, ATV-06]
last_updated: 2026-12-21
---
## Descrição

`ChannelDetailSheet` é um `Box` desenhado sobre a grade, na mesma composição,
sem `FocusRequester`. Ao abrir, o foco fica no cartão de trás: setas e OK agem
na tela escondida e "Assistir agora" não é acionável pelo controle.
Reproduzido na caixa de referência (2026-12-03) e no emulador API 24
(2026-12-04). Hoje não dá para tocar um canal na TV.

## Passos de implementação

- [x] Testes instrumentados com teclas reais que falham no código antigo (4 de 6 falharam com o `HEAD` anterior): foco em "Assistir agora", setas presas na ficha, OK toca, favorito e fonte alternativa pelo controle.
- [x] `FocusRequester` em "Assistir agora" com `requestFocus()` ao abrir, só com entrada D-pad/teclado.
- [x] `focusGroup()` + `focusProperties { onExit = { cancelFocusChange() } }` na coluna da ficha; véu e corpo trocados de `clickable` vazio para `pointerInput` (o toque fora continua fechando: `touchOutsideClosesSheetButTouchInsideDoesNot`).
- [x] `BackHandler` fecha a ficha e `OverlayFocusHost` devolve o foco ao cartão que a abriu, também dentro de `LazyRow` e depois do player (bug do foco indo ao menu registrado em `BUGS.md`).
- [x] Foco visível em favorito e nos chips de fontes (`VariantChip`).
- [x] Mesma revisão em `PlayerSettingsSheet` (`ModalBottomSheet`), drawer e overlays de `RemoteHubScreen`:
      a folha de ajustes abre com o foco na qualidade que está tocando e, na TV,
      sem o puxador (que roubava o foco da primeira linha); a gaveta toma o foco
      em "Início", prende as setas, recusa o foco quando fechada e devolve o
      foco ao botão de menu no voltar; os overlays de `RemoteHubScreen` já
      usavam o `FocusTrap` da ATV-11. `TvOverlayFocusTest` (2 testes que
      reprovam no código antigo).

## Critérios de aceite

- [x] OK no cartão abre a ficha com foco em "Assistir agora"; OK toca (teste e app real no emulador TV).
- [x] Setas não saem da ficha; voltar fecha e o foco volta ao mesmo cartão (teste; app real: "Valparaiso Sporting" focado antes e depois).
- [x] Regressão verde no API 24 TV (`OK (21 tests)` na suíte, `TvFocusTest` 3× seguidas sem falha) e no Moto G7; registros em `testing/BUGS.md`.

## Notas

- 2026-12-10: fechada no S01. Suíte instrumentada no emulador TV API 24:
  `OK (28 tests)`. No app real (debug, mesmo emulador): seta para a
  esquerda a partir do menu não entra mais na gaveta fechada; OK abre com
  "Início" focado; direita e baixo ficam na gaveta; voltar fecha e o foco
  volta a "Abrir navegação". A folha de ajustes não foi aberta no app real:
  o emulador não toca stream e os controles do player não aparecem com erro;
  o teste instrumentado cobre a folha.
- 2026-12-10: no CI (emulador de celular API 34) o teste da gaveta reprovou
  porque o harness empurrava o botão de menu 400 dp para a direita, fora da
  tela do celular. Menu alinhado à direita; `TvOverlayFocusTest` 3× seguidas
  verde no emulador de celular API 37 e a suíte inteira verde no celular e na
  TV API 24 (`OK (28 tests)` em cada).
- 2026-12-21 — Após as falhas alternadas da release 15, os dois testes do
  Cinema esperam a janela ativa, a saída do modo de toque e o foco inicial
  sem enviar teclas. No emulador API 34 passaram 8 rodadas de 2 testes e
  a suíte de 33 testes. A confirmação no runner hospedado continua pendente.
