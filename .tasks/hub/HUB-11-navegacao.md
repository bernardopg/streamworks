---
id: HUB-11
title: "Navegação adaptativa e administração"
status: Done
assignee: bernardopg
parent: HUB-00
priority: High
milestone: M7
sprint: S02
tags: [hub, pwa, ux]
related_tasks: [HUB-10]
last_updated: 2026-12-26
---
## Descrição

Navegação adaptativa e administração no desktop e na PWA, preservando a biblioteca e a reprodução.

## Passos de implementação

- [x] Sidebar retrátil, grupos recolhíveis, busca e perfil fixo.
- [x] Menu móvel em tela inteira com atalhos e barra de cinco destinos.
- [x] Separar entretenimento de configurações, diagnósticos, integrações e operações.

## Critérios de aceite

- [x] Validar os fluxos com dados isolados e testes de regressão.
- [x] Conferir a navegação em tela estreita e larga.
- [x] Integrar no main com CI ok. PR #221, publicada na 1.26.0.

## Notas

A validação do dispositivo físico permanece separada da simulação.

### Validação local de 2026-12-20

O menu agrupa Principal, Explorar, Biblioteca e Fontes. A administração
reúne estatísticas, diagnóstico e integrações. Operações depende do Electron.
O menu móvel omite os atalhos que já estão na barra inferior. O tablet
mantém a faixa de ícones. A preferência de recolher no desktop é local.

Conferido em 375 × 812, 820 × 960 e 1440 × 960 no Chromium, e no Safari
simulado a 402 × 874. O teste de área segura cobre o iPhone XS. A gravação
do fluxo no simulador registrou 1.622 quadros em 27,02 s, 60 fps e zero
perdas segundo o sim-fps.

Hub com 803 testes unitários e 32 testes Playwright aprovados. Integração
pendente do CI e do merge. O S02 já excede o limite de trabalho em andamento.
