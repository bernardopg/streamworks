---
id: UX-02
title: "Design system v2: tokens, densidades e componentes base"
status: To Do
assignee: bernardopg
parent: UX-00
priority: High
milestone: M4
sprint: S03
tags: [android, design, compose]
related_tasks: [UX-01, ATV-05]
last_updated: 2026-12-28
---
## Descrição

Os componentes atuais foram crescendo tela a tela (glass, neon, halos,
selos). Consolidar tokens de cor, tipografia, espaço, forma e movimento, três
densidades (`compact`, `medium`, `tv`) e os componentes base que celular e TV
vão usar. Especificação no [design](../../docs/platforms/android-design.md).

## Passos de implementação

- [x] Tokens em `ui/theme/` (cor por elevação, escala tipográfica, espaço de 4 dp, raios, durações) substituindo valores soltos.
- [x] `LocalDensityClass` derivada de largura e modo TV, ao lado do `LocalDeviceProfile`.
- [x] Componentes: herói, cartão 16:9, cartão 2:3, fileira, botão primário/secundário, chip, selo, cabeçalho, esqueleto e estados vazio/erro.
- [x] Previews Compose de cada componente nas três densidades e no tier `LOW`.
- [x] Teste de contraste AA dos pares de cor usados em texto.

## Critérios de aceite

- [x] Nenhuma tela nova usa cor, tamanho ou duração fora dos tokens (revisão no PR).
- [ ] Previews conferidos em celular, tablet e TV; celular sem regressão de abertura.

## Notas

- 28/12/2026: tokens em `ui/theme/`, `LocalDensityClass` (`compact`, `medium`,
  `tv`), componentes base com prévias nas três densidades e nos níveis `MID` e
  `LOW`, e teste de contraste. As cores não mudaram: nove pares ficam abaixo de
  AA e estão na tabela de [android-design.md](../../docs/platforms/android-design.md);
  corrigi-los é da UX-11.
- Na caixa MXQ, Início, Ao vivo, ficha e Cinema ficaram iguais às da 1.28.0.
- Falta para fechar: conferir em celular e tablet, e medir a abertura no
  Moto G7 antes e depois. Continua `To Do` pelo limite de duas tarefas em
  andamento da sprint.
