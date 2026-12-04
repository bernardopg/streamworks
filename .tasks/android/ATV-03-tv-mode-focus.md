---
id: ATV-03
title: "Modo TV e destaque de foco visível em todas as telas"
status: In Progress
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

- [x] `isTelevision`: `UiModeManager` em modo televisão, `FEATURE_LEANBACK` ou `android.software.leanback_only`, separado do `Context` e testado na JVM (`TvModeTest`, três caminhos e os negativos).
- [x] `LocalFormFactor` (`PHONE`, `TV`) ao lado do `LocalDeviceProfile`, resolvido uma vez em `StreamworksApp`. `TABLET` fica para o UX-02 (densidades).
- [x] `TvFocusIndication` (`IndicationNodeFactory`): véu claro (22%) no foco e mais forte (32%) ao pressionar, desenhado dentro do recorte do componente (respeita círculos e cantos). O contorno branco de 3 dp vem do `focusHalo`, que conhece o raio. A escala no foco foi para o UX-02: depois do `clip`, ela seria cortada.
- [x] Indicação provida na raiz só na TV. Revisados os `clickable(indication = null)`: os dois do herói eram alvos de foco mortos (bug, ver `BUGS.md`) e viraram `pressTracking`; os da ficha viraram `pointerInput` (ATV-04). `focusHalo` acrescentado nos botões do herói, favoritos, cabeçalho, drawer, chips e ficha.
- [x] Testes instrumentados com teclas reais (`TvFocusTest`): D-pad chega ao "Assistir" do herói (não a um contêiner), herói pausa com foco e continua girando sem foco, herói compacto, toque segurando no celular. Rodados no emulador TV API 24 e no Moto G7.

## Critérios de aceite

- [x] No app real (emulador TV API 24, pelo painel do T3 e `agent-device tv-remote`): chips, herói, cartões e ficha mostram véu e contorno branco a cada seta. Player e telas de texto ficam para ATV-06 e ATV-11.
- [x] Celular: indicação e `focusHalo` só mudam com `FormFactor.TV`; a suíte inteira passa no Moto G7 (`OK (21 tests)`).
- [x] Sem animação de foco nesta entrega: o destaque é desenho (véu e borda), sem relayout. Escala animada fica para o UX-02.

## Notas

Rascunho de `TvFocus.kt` existe fora do Git (patch da caixa de referência); compilar e revisar antes de aproveitar.

Cobertura (2026-12-04): linhas de produção alteradas em ATV-01/03/04 cobertas em 91,5% (151/165) somando JVM e instrumentados no emulador TV API 24 e no Moto G7; total unitário do Android 22,48% (piso 22,4%).
