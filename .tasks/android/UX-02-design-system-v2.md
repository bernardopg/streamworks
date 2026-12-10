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
last_updated: 2026-12-09
---
## Descrição

Os componentes atuais foram crescendo tela a tela (glass, neon, halos,
selos). Consolidar tokens de cor, tipografia, espaço, forma e movimento, três
densidades (`compact`, `medium`, `tv`) e os componentes base que celular e TV
vão usar. Especificação no [design](../../docs/platforms/android-design.md).

## Passos de implementação

- [ ] Tokens em `ui/theme/` (cor por elevação, escala tipográfica, espaço de 4 dp, raios, durações) substituindo valores soltos.
- [ ] `LocalDensityClass` derivada de largura e modo TV, ao lado do `LocalDeviceProfile`.
- [ ] Componentes: herói, cartão 16:9, cartão 2:3, fileira, botão primário/secundário, chip, selo, cabeçalho, esqueleto e estados vazio/erro.
- [ ] Previews Compose de cada componente nas três densidades e no tier `LOW`.
- [ ] Teste de contraste AA dos pares de cor usados em texto.

## Critérios de aceite

- [ ] Nenhuma tela nova usa cor, tamanho ou duração fora dos tokens (revisão no PR).
- [ ] Previews conferidos em celular, tablet e TV; celular sem regressão de abertura.
