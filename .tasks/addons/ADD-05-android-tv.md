---
id: ADD-05
title: "Android e TV: addons com servidor e standalone, instalação por QR e código"
status: To Do
assignee: bernardopg
parent: ADD-00
priority: High
milestone: M8
tags: [addons, android, tv]
related_tasks: [ADD-01, ADD-03, ATV-11]
last_updated: 2026-12-06
---
## Descrição

No celular e na TV, com o controle. Com servidor o app usa o agregador; standalone ele chama os addons direto com as mesmas regras.

## Passos de implementação

- [ ] `addons/AddonRepository`: fonte com servidor (agregador) e fonte local (registro cifrado no aparelho).
- [ ] Tela Addons na gaveta: lista, estado, habilitar, remover; tudo com foco visível e operável pelo D-pad.
- [ ] Instalar na TV sem digitar: a TV mostra um QR e um código curto; o celular (ou o Hub) envia a URL para o aparelho pelo servidor.
- [ ] Instalar no celular: colar URL, ler QR e abrir links `streamworks://addon` e `stremio://`.
- [ ] Fileiras dos addons no Cinema e ficha com streams; `infoHash` sem resolvedor aparece desabilitado com o motivo.
- [ ] Orçamento na caixa de 1 GB: fileiras paginadas, imagens no mesmo `ImageLoader` de baixo consumo.

## Critérios de aceite

- [ ] Na caixa MXQ, só com o controle: instalar por código, abrir um título e tocar um stream `url`.
- [ ] Standalone (sem servidor) instala e toca o mesmo addon sintético.
- [ ] `testDebugUnitTest lintDebug assembleDebug` verdes; testes instrumentados da tela com addon sintético local.
- [ ] PSS e quadros lentos na caixa sem regressão frente à linha de base da ATV-09.

## Notas

Desenho, decisões e limites em [addons.md](../../docs/architecture/addons.md).
