---
id: UX-06
title: "Página de detalhes de canal, filme e série"
status: To Do
assignee: bernardopg
parent: UX-00
priority: High
milestone: M4
sprint: S05
tags: [android, design, details]
related_tasks: [UX-02, ATV-04]
last_updated: 2026-12-27
---
## Descrição

A ficha atual é um bottom sheet de meia tela, sem fundo nem programa atual, e
mostra as fontes pelo nome técnico. Trocar por uma página de detalhes em tela
cheia, a mesma no celular e na TV.

## Passos de implementação

- [x] Backdrop (arte do VOD ou arte gerada), título, metadados e "Assistir" primário.
- [x] Canal: EPG agora/a seguir com barra de progresso.
- [x] Fontes como "Fonte 1 · FHD · estável"; nome técnico só no diagnóstico.
- [x] Série: temporadas e episódios; filme: sinopse, duração, ano.
- [x] "Mais como este" com fileira da mesma categoria.
- [x] Foco inicial em "Assistir" na TV (resolve junto com ATV-04).

## Critérios de aceite

- [x] Nenhum nome técnico de fonte visível fora do diagnóstico (teste de UI). `TvFocusTest.detailsPageShowsGuideAndOpensSimilarChannelWithFocusOnPlay` e `DetailsPageTest`.
- [ ] Toque até a página aberta ≤ 150 ms em release no celular.

## Notas
- 2026-12-27: `ChannelDetailsPage` substitui a folha do canal, e a página do
  título ganhou duração, classificação, fontes e "Mais como este". A série
  mostra a sinopse acima dos episódios. As fontes viraram cartões numa fileira,
  para a seta para baixo chegar aos parecidos sem passar por todas elas.
  "Mais como este" usa o que o app já carregou, sem pedido novo ao servidor.
  Conferido nos emuladores de TV (API 24) e celular (API 37) com dados
  sintéticos; `TvFocusTest` com 25 casos nos dois. Falta medir a abertura em
  build release num celular físico. A transição do cartão para a página é da
  [UX-09](UX-09-motion-states.md).
