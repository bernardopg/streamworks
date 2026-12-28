---
id: ADD-11
title: "Progresso, listas e histórico: Trakt/SIMKL e sincronização entre aparelhos"
status: To Do
assignee: bernardopg
parent: ADD-00
priority: Low
milestone: M8
sprint: S12
tags: [addons, sync]
related_tasks: [ADD-06]
last_updated: 2026-12-09
---
## Descrição

Continuar assistindo em qualquer aparelho e, para quem usa, scrobble em serviços externos.

## Passos de implementação

- [ ] Progresso de VOD e de títulos de addon no documento de preferências sincronizado (hoje só favoritos e recentes).
- [ ] Trakt e SIMKL: login por código de dispositivo, scrobble de início/pausa/fim, lista "para assistir".
- [ ] Fileira "Próximos episódios" a partir do progresso.
- [ ] Exportar e importar a biblioteca (JSON) e a lista de addons.

## Critérios de aceite

- [ ] Pausar no celular e continuar na TV do mesmo ponto.
- [ ] Conflito entre aparelhos resolvido pela marca de tempo, sem perder progresso.
- [ ] Tokens de terceiros guardados como segredo.

## Notas

Desenho, decisões e limites em [library-sync.md](../../docs/architecture/library-sync.md).
