---
id: ADD-05
title: "Android e TV: addons com servidor e standalone, instalação por QR e código"
status: In Progress
assignee: bernardopg
parent: ADD-00
priority: High
milestone: M8
tags: [addons, android, tv]
related_tasks: [ADD-01, ADD-03, ATV-11]
last_updated: 2026-12-08
---
## Descrição

No celular e na TV, com o controle. Com servidor o app usa o agregador; standalone ele chama os addons direto com as mesmas regras.

## Passos de implementação

- [ ] `addons/AddonRepository`: fonte com servidor (agregador) e fonte local (registro cifrado no aparelho).
- [ ] Tela Addons na gaveta: lista, estado, habilitar, remover; tudo com foco visível e operável pelo D-pad.
- [ ] Instalar na TV sem digitar: a TV mostra um QR e um código curto; o celular (ou o Hub) envia a URL para o aparelho pelo servidor.
- [ ] Instalar no celular: colar URL, ler QR e abrir links `streamworks://addon` e `stremio://`.
- [x] Fileiras dos addons no Cinema e ficha com streams; `infoHash` sem resolvedor aparece desabilitado com o motivo. — aba Addons do Cinema (`AddonTitles.kt`, `RemoteHubViewModel.playAddon`): as fileiras viram uma grade; os streams tocáveis entram como fontes do título, e quando nada toca a ficha mostra o motivo que o servidor deu.
- [ ] Orçamento na caixa de 1 GB: fileiras paginadas, imagens no mesmo `ImageLoader` de baixo consumo.

## Critérios de aceite

- [ ] Na caixa MXQ, só com o controle: instalar por código, abrir um título e tocar um stream `url`.
- [ ] Standalone (sem servidor) instala e toca o mesmo addon sintético.
- [ ] `testDebugUnitTest lintDebug assembleDebug` verdes; testes instrumentados da tela com addon sintético local.
- [ ] PSS e quadros lentos na caixa sem regressão frente à linha de base da ATV-09.

## Notas

Desenho, decisões e limites em [addons.md](../../docs/architecture/addons.md).

2026-12-08: modo com servidor pronto, só leitura. Conferido no emulador de TV
(API 24) com o addon de exemplo, só com teclas: a aba aparece, a grade lista
os dois títulos, a ficha abre e o vídeo toca. Não conferido na caixa MXQ nem
no Moto G7: os dois apontam para o homelab, que ainda não tem a API de addons.
Faltam o registro local (standalone), a tela de gestão, a instalação por QR e
código, o validador Kotlin do contrato e as legendas (ADD-06). Achado de
navegação, anterior a esta tarefa: com a grade vazia, "baixo" a partir do
botão Buscar pula as abas e vai para "Tentar novamente".
