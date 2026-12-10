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
last_updated: 2026-12-09
---
## Descrição

No Safari do iOS o stream carrega (resolução detectada) e o player para no
botão de play: o toque no card não conta como gesto para tocar com som. Visto
no simulador em 2026-12-09.

## Passos de implementação

- [ ] Iniciar o `play()` no mesmo gesto do toque no card, ou começar mudo e
      oferecer "ativar som".
- [ ] Teste no iPhone real (o simulador da VM não reproduz vídeo).

## Critérios de aceite

- [ ] No iPhone, um toque no card toca o canal sem segundo toque.
