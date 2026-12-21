---
id: HUB-08
title: "Toque extra para tocar no Safari do iPhone"
status: To Do
assignee: bernardopg
parent: HUB-00
priority: Medium
milestone: M7
sprint: S02
tags: [hub, pwa, ios, player]
related_tasks: [HUB-01, HUB-02]
last_updated: 2026-12-20
---
## Descrição

No Safari do iOS o stream carrega (resolução detectada) e o player para no
botão de play: o toque no card não conta como gesto para tocar com som. Visto
no simulador em 2026-12-09.

## Passos de implementação

- [x] Iniciar o `play()` no mesmo gesto do toque no card, ou começar mudo e
      oferecer "ativar som".
- [x] Teste no iPhone real.

## Critérios de aceite

- [x] No iPhone, um toque no card toca o canal sem segundo toque.

### Conferência local de 2026-12-20

O player tenta tocar com som e, se o navegador recusar o gesto, tenta mudo com a opção Ativar som. No Safari do simulador, a rádio avançou mais de 27 s e um toque em Assistir no Cinema iniciou o MKV convertido com `muted=false`, largura 480 e relógio em movimento. O simulador não comprova som no alto-falante nem o gesto no iPhone físico.

No iPhone XS físico com iOS 18, o Safari recebeu uma sequência de toque
por WebDriver com `click.isTrusted=true`. O canal HLS de teste abriu com
um toque, largura 320, uma faixa de áudio, `muted=false` e relógio de
1,85 a 4,91 s. O filme MKV convertido chegou a 10,80 s e, após posicionar o
vídeo em 60 s, a 63,60 s. A rádio MP3 chegou a 8,70 s. Nenhum dos três
elementos reportou erro de mídia. O teste não mede o som no alto-falante.
As 16 telas inspecionadas no Safari em pé tinham 375 pontos de largura,
sem transbordamento horizontal do documento.
