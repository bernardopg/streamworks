---
id: HUB-02
title: "Validação manual do PWA no iPhone e iPad"
status: To Do
assignee: bernardopg
parent: HUB-00
priority: Medium
milestone: M7
sprint: S10
tags: [hub, pwa, ios, validation]
related_tasks: [HUB-01, COV-14]
last_updated: 2026-12-09
---
## Descrição

Safe-area do notch, VOD por conexão sequencial e escala mobile/tablet foram
implementados, mas falta conferir no aparelho: portrait/landscape, Safari e PWA
instalada, play, pausa longa e busca adiante no VOD.

## Passos de implementação

- [ ] Roteiro manual em 375×812, 390×844, 768×1024, 1024×768 e 1440×900.
- [ ] VOD de origem sem bloqueio de CDN: play, pausa longa, busca adiante.
- [ ] Registrar evidência (capturas) na tarefa e defeitos em `testing/BUGS.md`.

## Critérios de aceite

- [ ] Roteiro completo executado com capturas, sem rolagem horizontal.
