---
id: SITE-01
title: "Site: capturas novas com o player do StreamWorks em destaque"
status: In Progress
assignee: bernardopg
priority: Medium
milestone: M7
sprint: S06
tags: [site, docs, screenshots, player]
last_updated: 2026-12-28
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

- [x] Roteiro de capturas do player: catálogo e busca, canal ao vivo tocando, guia de programação (EPG), VOD, favoritos e categorias, fallback de playback em ação. Feito: catálogo e busca, canal ao vivo tocando (Android), VOD tocando (Hub), ficha de filme, grades por categoria e modalidade, fontes alternativas do canal. Em 2026-12-28, o guia e a sequência Principal → Reserva foram registrados no Hub (evidência nas notas).
- [x] Capturas do Hub desktop (Electron) e do PWA no navegador, em tamanho de tela comum e no celular. Hub a 1440×900 @2x (`hub-*.png`); PWA no iPhone 390×844 @3x e no iPad em paisagem 1180×820 @2x (`pwa-*.png`).
- [x] Capturas do app Android no celular e na TV (Leanback), com controle remoto. Celular feito num Moto G7 físico (`android-*.png`, inclusive o player em paisagem). TV feita em 2026-12-28 numa caixa de 1 GB com Android 7.1, só por teclas (`android-tv-{inicio,busca,guia,cinema}.png`).
- [x] Dados de demonstração sintéticos: nenhuma URL de fonte real, credencial ou canal identificável do homelab nas imagens. As primeiras capturas usam o catálogo real, mas os nomes de fontes privadas foram apagados das telas, e o endereço do backend no topo do Hub virou "backend local". Ficaram só canais abertos e a lista pública `iptv-org`.
- [x] Salvar as capturas em `docs/assets/screenshots/` em PNG otimizado, com nomes por plataforma e tela. A primeira leva teve 16 PNGs com paleta, de 40 a 510 KB. As cinco composições com molduras de aparelho e a logo estão em `docs/assets/mockups/*.webp`.
- [x] Página inicial: galeria com abas do player primeiro; hero e destaques falando de assistir, com o pipeline como seção de bastidores. O hero mostra a composição "todas as telas", a nova seção `#assistir` traz as quatro composições, a galeria tem dez abas (nove do player e a Control room por último) e "Como funciona" virou bastidores.
- [x] Atualizar o README e as páginas de `docs/` que usam as capturas antigas, se for o caso. O README abre com as composições; `docs/platforms/hub.md` e `docs/platforms/android.md` ganharam capturas reais.

## Critérios de aceite

- [x] A galeria da página inicial abre numa captura do player, e pelo menos metade das abas mostra o player. A aba inicial é "Player", e 9 de 10 abas mostram o player.
- [x] Hub, PWA e Android aparecem em pelo menos uma captura cada.
- [x] Nenhuma captura expõe URL de fonte, token, IP ou nome de host real. Os nomes de fontes privadas e o endereço do backend foram apagados, e o resultado foi conferido tela a tela.
- [x] `cd site && bun install && npm test && npm run build` passa, com links e imagens conferidos pelo `check-dist`. Resultado local em 2026-12-28: 74 testes, 29 páginas, `dist/ ok`.
- [x] Site publicado pelo workflow `Site` e conferido no ar em 1440 px e 390 px sem rolagem horizontal. Workflow `Site` verde em `3c27f2b` (PR #39). No ar em 2026-12-03: `scrollWidth` igual à largura da janela nas duas larguras, galeria abrindo em "Player" com 7 abas, seção `#assistir` presente e nenhuma imagem quebrada.

## Notas

- As capturas atuais da Control Room continuam úteis na página de
  documentação da Control Room; não precisam sair do repositório.
- As artes geradas (`site/src/assets/art/`) já mostram plataformas; o que
  falta é o produto de verdade em uso.
- As composições saem de um HTML com molduras em CSS, renderizado a 2x pelo
  Playwright e convertido para WebP pelo `sharp` do site. Para refazer, capture
  de novo e mantenha os mesmos nomes de arquivo.
- Em 2026-12-28, o Chromium abriu o renderer do Hub em 1440×900 @2x.
  Uma cópia temporária da fixture de `apps/hub/e2e/realBackend.ts` serviu
  o backend real em porta livre, com índice de canais, guia e HLS sintéticos.
  O guia em `hub-guia.png` mostra nove canais. O endereço foi substituído
  por “backend local”. Os três PNGs com paleta foram conferidos visualmente.
- Ao abrir Prisma Lunar pelo guia, a fonte Principal respondeu 404.
  Sem selecionar outra fonte, o player pediu o manifesto e cinco segmentos
  HLS da Reserva, gerados com FFmpeg. O vídeo avançou até 0,649 s em 720p
  e continuava tocando. A marca Atual muda de linha entre
  `hub-fonte-principal.png` e `hub-fallback.png` em `docs/platforms/hub.md`.
  “Validando origem” foi transitório no navegador. O caso do Electron
  está registrado em [HUB-03](../hub/HUB-03-live-validating-origin.md).
- No build local, o Chromium abriu as abas Guia e Troca de fonte com imagens
  carregadas e sem rolagem horizontal em 1440 e 390 px. A publicação acima
  corresponde à versão anterior.
- As capturas de TV usam o build de publicação do código da 1.28.0, ligado a um
  servidor de demonstração isolado: 26 canais, 12 filmes, logos, pôsteres e
  guia inventados. Substituem as da interface anterior ao menu lateral.
