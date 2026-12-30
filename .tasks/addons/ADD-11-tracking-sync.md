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
- [x] Android: ler e gravar o progresso pelo contrato de [library-sync.md](../../docs/architecture/library-sync.md).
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

- 2026-12-29, Android, JVM. `SharedProgressTest` confere os exemplos de
  preferências e os desempates nas duas ordens. O servidor sintético
  interrompe a resposta da pausa, o cliente recriado reenvia e o segundo
  retoma em 42,1 s. `CatalogViewModelTest` cobre a rota compartilhada,
  `ResumePointTest` a ficha aberta e `PlaybackControllerPlaybackTest` a
  retomada no player, a saída após exclusão remota e o canal ao vivo.
  A prova entre aparelhos físicos e as medições continuam pendentes.

- Revisão de 2026-12-29. Sete regressões reproduzidas na JVM antes da
  correção em `SharedProgressTest` e `CatalogViewModelTest`: isolamento por
  servidor, campos privados, três casos da migração do ponto legado, exclusão
  por outra fonte e poda sem servidor. Conferir também no roteiro abaixo
  que trocar o endereço não publica o progresso anterior.

- Segunda e terceira revisões independentes, 2026-12-29. Corrigidos, cada um
  com teste que falha sem a correção: ponto migrado que voltava depois de o
  servidor corrigir o relógio; recomeço ignorado no primeiro pareamento;
  exclusão que não alcançava a cadeia de fontes; exclusão que alcançava outro
  episódio por uma lista antiga ou de outro servidor; fonte com data no futuro
  que protegia as demais; poda que descartava um ponto ainda não enviado.
- Quarta revisão, 2026-12-29, também com regressões: fonte comum que levava a
  exclusão de um episódio a outro; ligação antiga que voltava depois de uma
  exclusão; poda que desfazia a ligação de um título aberto no mesmo instante.
- Quinta revisão, 2026-12-29: a exclusão parte da identidade do ponto que a tela
  mostrou. Antes, a primeira fonte citada podia levar a outro episódio.

### Prova em aparelhos (pendente)

1. Parear celular e TV com o mesmo servidor isolado, catálogo, addon e
   vídeos sintéticos. Pausar um filme em 01:12 no celular, voltar à TV e
   conferir o ponto na ficha e no primeiro quadro do player.
2. Repetir da TV para o celular com episódio e título de addon. Sem rede,
   pausar, sair e reabrir o app. Conferir o ponto local, religar a rede e
   verificar a retomada no outro aparelho.
3. Concluir um título e remover outro no Hub isolado. Reconectar o aparelho
   atrasado e conferir que nenhum ponto voltou. Tocar um canal ao vivo e
   verificar que o mapa de progresso não mudou.
