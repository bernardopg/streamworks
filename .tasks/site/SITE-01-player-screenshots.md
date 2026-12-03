---
id: SITE-01
title: "Site: capturas novas com o player do StreamWorks em destaque"
status: To Do
assignee: bernardopg
priority: Medium
tags: [site, docs, screenshots, player]
last_updated: 2026-12-03
---
## Descrição

O site público (`site/`, https://streamworks.bebitterbebetter.com.br) só mostra
a parte de operação: a galeria da página inicial usa as quatro capturas da
Control Room em `docs/assets/screenshots/` (visão geral, fontes, histórico e
celular), todas sobre pipeline e monitoramento. Quem chega ao site não vê o
que o StreamWorks entrega para quem assiste: o player.

Refazer as capturas e a narrativa da página inicial com o player em primeiro
plano (Hub desktop, PWA e Android/TV), deixando o pipeline e a Control Room
como o "como funciona", não como a vitrine.

## Passos de implementação

- [ ] Roteiro de capturas do player: catálogo e busca, canal ao vivo tocando, guia de programação (EPG), VOD, favoritos e categorias, fallback de playback em ação.
- [ ] Capturas do Hub desktop (Electron) e do PWA no navegador, em tamanho de tela comum e no celular.
- [ ] Capturas do app Android no celular e na TV (Leanback), com controle remoto.
- [ ] Dados de demonstração sintéticos: nenhuma URL de fonte real, credencial ou canal identificável do homelab nas imagens.
- [ ] Salvar as capturas em `docs/assets/screenshots/` em PNG otimizado, com nomes por plataforma e tela.
- [ ] Página inicial: galeria com abas do player primeiro; hero e destaques falando de assistir, com o pipeline como seção de bastidores.
- [ ] Atualizar o README e as páginas de `docs/` que usam as capturas antigas, se for o caso.

## Critérios de aceite

- [ ] A galeria da página inicial abre numa captura do player, e pelo menos metade das abas mostra o player.
- [ ] Hub, PWA e Android aparecem em pelo menos uma captura cada.
- [ ] Nenhuma captura expõe URL de fonte, token, IP ou nome de host real.
- [ ] `cd site && bun install && npm test && npm run build` passa, com links e imagens conferidos pelo `check-dist`.
- [ ] Site publicado pelo workflow `Site` e conferido no ar em 1440 px e 390 px sem rolagem horizontal.

## Notas

- As capturas atuais da Control Room continuam úteis na página de
  documentação da Control Room; não precisam sair do repositório.
- As artes geradas (`site/src/assets/art/`) já mostram plataformas; o que
  falta é o produto de verdade em uso.
