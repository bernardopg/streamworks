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
last_updated: 2026-12-09
---
## Descrição

A ficha atual é um bottom sheet de meia tela, sem fundo nem programa atual, e
mostra as fontes pelo nome técnico. Trocar por uma página de detalhes em tela
cheia, a mesma no celular e na TV.

## Passos de implementação

- [ ] Backdrop (arte do VOD ou arte gerada), título, metadados e "Assistir" primário.
- [ ] Canal: EPG agora/a seguir com barra de progresso.
- [ ] Fontes como "Fonte 1 · FHD · estável"; nome técnico só no diagnóstico.
- [ ] Série: temporadas e episódios; filme: sinopse, duração, ano.
- [ ] "Mais como este" com fileira da mesma categoria.
- [ ] Foco inicial em "Assistir" na TV (resolve junto com ATV-04).

## Critérios de aceite

- [ ] Nenhum nome técnico de fonte visível fora do diagnóstico (teste de UI).
- [ ] Toque até a página aberta ≤ 150 ms em release no celular.
