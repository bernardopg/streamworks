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
last_updated: 2026-12-29
---
## Descrição

Continuar assistindo em qualquer aparelho e, para quem usa, scrobble em serviços externos.

## Passos de implementação

- [x] Progresso de VOD e de títulos de addon no documento de preferências sincronizado (`src/watch_progress.py`, campo `progress`), no Hub e na PWA.
- [ ] Android: ler e gravar o progresso pelo contrato de [library-sync.md](../../docs/architecture/library-sync.md).
- [x] Trakt e SIMKL: login por código de dispositivo, scrobble de início/pausa/fim, lista "para assistir" (`src/tracking.py`), provados contra serviço sintético.
- [x] Fileira "Próximos episódios" a partir do progresso.
- [x] Exportar e importar a biblioteca (JSON) e a lista de addons.

## Critérios de aceite

- [ ] Pausar no celular e continuar na TV do mesmo ponto.
- [x] Conflito entre aparelhos resolvido pela marca de tempo, sem perder progresso (`tests/test_watch_progress.py`, `tests/test_preferences_never_lose_data.py`).
- [x] Tokens de terceiros guardados como segredo (`test_secrets_never_leave_the_server`).
- [ ] Trakt e SIMKL conferidos com uma conta real do dono: login, renovação, scrobble de episódio e lista.

## Notas

Desenho, decisões e limites em [library-sync.md](../../docs/architecture/library-sync.md).

- 2026-12-29, PR #329, três revisões independentes. A última reproduziu duas
  corridas: a cópia da biblioteca perdia um favorito liberado entre duas
  leituras, e pausar e religar a conta durante a renovação do token ainda
  entregava o evento que a pausa tinha apagado. As duas têm teste que falha sem
  a correção.
- Os recentes ainda sincronizam a URL do filme e do addon: tirá-la faria o app
  Android 1.28 apagá-los. Registrado em [BUGS.md](../testing/BUGS.md).
