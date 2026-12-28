---
id: ADD-05
title: "Android e TV: addons com servidor e standalone, instalação por QR e código"
status: In Progress
assignee: bernardopg
parent: ADD-00
priority: High
milestone: M8
sprint: S05
tags: [addons, android, tv]
related_tasks: [ADD-01, ADD-03, ATV-11]
last_updated: 2026-12-28
---
## Descrição

No celular e na TV, com o controle. Com servidor o app usa o agregador; standalone ele chama os addons direto com as mesmas regras.

## Passos de implementação

- [x] `addons/AddonRepository`: fonte com servidor (agregador) e fonte local (registro cifrado no aparelho). — interface `data/AddonBackend` com duas implementações: `RemoteHubClient` (servidor) e `addons/LocalAddonBackend` (registro `EncryptedSharedPreferences`, rede por `AddonNet` com a guarda de rede da casa, ordem de streams e filtro adulto do servidor).
- [x] Tela Addons na gaveta: lista, estado, habilitar, remover; tudo com foco visível e operável pelo D-pad. — `AddonsScreen.kt`, no modo com servidor. Escrita exige o escopo `addons` do token do aparelho.
- [x] Instalar na TV sem digitar: a TV mostra um QR e um código curto; o celular (ou o Hub) envia a URL para o aparelho pelo servidor. — `AddonPairDialog.kt` e `AddonPairService.kt`; o QR é gerado no aparelho.
- [x] Instalar no celular: colar URL, ler QR e abrir links `streamworks://addon` e `stremio://`. — `AddonLink.kt` e filtros de intent na `MainActivity`; o QR é lido pela câmera do sistema, que abre o link. O link só preenche o campo. Addon com `configurationRequired` mostra "Abrir página de configuração" (navegador) e o configurável ganha "Configurar".
- [x] Fileiras dos addons no Cinema e ficha com streams; `infoHash` sem resolvedor aparece desabilitado com o motivo. — aba Addons do Cinema (`AddonTitles.kt`, `RemoteHubViewModel.playAddon`): as fileiras viram uma grade; os streams tocáveis entram como fontes do título, e quando nada toca a ficha mostra o motivo que o servidor deu.
- [ ] Orçamento na caixa de 1 GB: fileiras paginadas, imagens no mesmo `ImageLoader` de baixo consumo.

## Critérios de aceite

- [x] Na caixa MXQ, só com o controle: instalar por código, abrir um título e tocar um stream `url`. — 2026-12-28: addon público instalado por código, 243 títulos no Cinema, ficha aberta e filme tocando na quarta fonte, com troca automática; fonte reportada e addon removido.
- [x] Standalone (sem servidor) instala e toca o mesmo addon sintético. — 2026-12-08, emulador de celular API 37: addon de exemplo recusado com a rede local bloqueada, instalado depois de liberar, filme tocando (PLAYING).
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

2026-12-08 (gestão): o aparelho instala, habilita e remove addons pelo
servidor quando o token tem o escopo `addons` (`device_tokens.SCOPES`,
`_DEVICE_SCOPED_PATHS`, bloco `@device_addons` no Caddyfile). No emulador de
celular (API 37), com um token de escopo `addons` num servidor isolado:
instalou o addon de exemplo por URL, desabilitou, habilitou e removeu com
confirmação. No emulador de TV (API 24), só com teclas: a tela abre pela
gaveta, lista o addon e volta. Não conferido: os botões de gestão na TV com
um token de escopo `addons` (colar o token na TV depende da ATV-11) e os
aparelhos físicos. Instalar na TV sem digitar (QR e código) deixou de ser
necessário no modo com servidor, porque o registro é do servidor; continua
valendo para o standalone. Colar a URL no celular está feito; ler QR e abrir
links `streamworks://addon` e `stremio://` não.

2026-12-08: links de instalação no celular. `streamworks://addon?url=…` e
`stremio://…` abrem a tela Addons com a URL preenchida. Conferido no
emulador com addon sintético: link por `am start`, instalação recusada com a
página de configuração, página aberta no Chrome, link da página de volta ao
app, instalado, "Configurar" trazendo a página atual, título tocando.

2026-12-08: modo standalone no Android. Sem servidor configurado, o Cinema
mostra só a aba Addons e a tela Addons instala addon, lista M3U e conta Xtream
no próprio aparelho. Legendas de addon são baixadas para o cache em UTF-8 e
lidas de arquivo pelo player. A guarda de rede barra `localhost`, `.local`,
IP literal privado (que não passa pelo `Dns` do OkHttp) e redirecionamento
para a rede da casa até o usuário liberar. Falta instalar na TV sem digitar
(código e QR), conferir na caixa MXQ e medir PSS.

- 2026-12-28: instalação por QR ou código curto pronta no app, no servidor e no Hub (`AddonPairTest`). Falta conferir na caixa.
