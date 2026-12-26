---
id: HUB-13
title: "Biblioteca e descoberta no Cinema"
status: Done
assignee: bernardopg
parent: HUB-00
priority: High
milestone: M7
sprint: S02
tags: [hub, pwa, ux]
related_tasks: [HUB-12]
last_updated: 2026-12-26
---
## Descrição

Biblioteca e descoberta no Cinema no desktop e na PWA, preservando a biblioteca e a reprodução.

## Passos de implementação

- [x] Minha lista para filmes, séries e addons, retomada, favoritos e histórico.
- [x] Fileiras por seção, novidades, populares e expansão Ver tudo.
- [x] Unificar títulos por identificador confiável preservando opções de reprodução.

## Critérios de aceite

- [x] Validar os fluxos com dados isolados e testes de regressão.
- [x] Conferir a navegação em tela estreita e larga.
- [x] Integrar no main com CI ok. PR #221, publicada na 1.26.0.

## Notas

A validação do dispositivo físico permanece separada da simulação.

### Validação local de 2026-12-20

Minha lista admite até 100 referências. Ao abrir um filme salvo, o Hub
consulta o catálogo novamente, sem guardar o endereço de reprodução na lista.
Para a mesma obra, a grade prioriza IMDb e TMDB e mostra outras fontes do
filme na ficha. A lista compartilhada usa IMDb e tipo para conciliar addons e
VOD. A busca mantém as opções de cada addon. A identificação por título e
ano continua como fallback local quando não há identificador externo.

Os testes de CinemaPanel e NavigationEditor cobrem homônimos, remoção,
catálogo indisponível e abertura de fichas. O E2E publica um snapshot VOD
sintético com manifesto e confere o avanço do vídeo MP4 no player.

Hub com 803 testes unitários e 32 testes Playwright aprovados. Integração
pendente do CI e do merge. O S02 já excede o limite de trabalho em andamento.
