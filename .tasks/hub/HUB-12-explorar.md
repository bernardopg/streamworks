---
id: HUB-12
title: "Explorar canais, programação e fontes"
status: Done
assignee: bernardopg
parent: HUB-00
priority: High
milestone: M7
sprint: S02
tags: [hub, pwa, ux]
related_tasks: [HUB-11]
last_updated: 2026-12-26
---
## Descrição

Explorar canais, programação e fontes no desktop e na PWA, preservando a biblioteca e a reprodução.

## Passos de implementação

- [x] Guia por horário e canal, esportes ao vivo, próximos eventos, ligas e países.
- [x] Rádio, Infantil, Cinema e gerenciamento de addons e playlists com contadores.
- [x] Tratar guia vazio sem inventar partidas nem perder canais.

## Critérios de aceite

- [x] Validar os fluxos com dados isolados e testes de regressão.
- [x] Conferir a navegação em tela estreita e larga.
- [x] Integrar no main com CI ok. PR #221, publicada na 1.26.0.

## Notas

A validação do dispositivo físico permanece separada da simulação.

### Validação local de 2026-12-20

O Guia usa os blocos atuais e seguintes de /api/guide/now, conforme a
programação disponível. O teste LivePanel cobre programas e seleção do canal.
No Safari simulado, o cenário sem grade mostrou a ação para ver canais.
Esportes usa as modalidades e ligas classificadas pelo servidor e o filtro de
país. Uma playlist ativa não garante direitos de transmissão nem jogos no ar.

O teste com MP4 revelou que o catálogo sem índice contava VOD no menu de TV
ao vivo. A correção aplica o mesmo filtro aos grupos e às contagens. O teste
test_legacy_menu_counts_only_selected_live_groups cobre a regressão.
O Playwright testou duas entradas ao vivo em uma playlist de três itens,
com o MP4 preservado no arquivo e reproduzido pelo Cinema.

Hub com 803 testes unitários e 32 testes Playwright aprovados. Integração
pendente do CI e do merge. O S02 já excede o limite de trabalho em andamento.

Suíte Python de 2026-12-20 com 4.127 testes aprovados e cobertura de
99,39% incluindo ramificações. Ruff e mypy aprovados.

Em 2026-12-20, corrigida a aba Rádio sem índice nem perfil de rádio.
A consulta passou a retornar apenas a estação de teste e respeita a seleção
vazia. No Safari do iPhone XS, o MP3 tocou com um toque até a última
amostra em 8,70 s. Ver o caso de Rádio em BUGS.md.
