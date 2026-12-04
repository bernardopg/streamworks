# Bugs encontrados na ampliação de cobertura

Registro de defeitos que os testes do épico [COV-00](COV-00-test-coverage.md)
expuseram. Cada entrada também fica na tarefa dona e na memória Headroom do
repositório. Formato:

```markdown
## <Sintoma visível em uma frase>

- Onde: `caminho/do/arquivo`, em `símbolo`.
- Ambiente: SO, versão do Python/Node/JDK, runner.
- Esperado x observado, com o impacto para o usuário.
- Causa confirmada.
- Correção (data, PR) e o teste de regressão que falha sem ela.
- Limites que continuam (plataforma não testada, caso adjacente aberto).
```

Não registre aqui credencial, URL de fonte real, IP ou caminho pessoal: o
repositório é público.

## Nenhum defeito de produto até 2026-12-03

A subida de `src/` para 100% (PR #33) não encontrou defeito de produto. Os
testes novos cobriram ramos de erro, fallbacks e bootstrap que funcionavam como
documentado.

## Daily morria por OOM no fim da etapa de logos

- Onde: `src/iptv_pipeline.py`, em `_apply_logo_overrides`.
- Ambiente: produção em Docker, runner com 7 GiB de RAM e 7 GiB de swap,
  Python 3.14. O daily de 2026-12-03 tinha 3,9 milhões de entradas entre
  canais e VOD, depois da inclusão de novas fontes.
- Esperado: a adoção de logos regravar as playlists correntes com memória
  limitada. Observado: o processo passou de 13 GiB e o kernel o matou
  (exit 137) depois de 31 h, sem publicar nada. O cliente seguiu com o
  catálogo anterior.
- Causa confirmada: cada `*.m3u` de `current/` era lido com `read_text`,
  quebrado com `splitlines` e regravado com `join`, o que mantinha três cópias
  do arquivo em memória. Uma reprodução com o `master.m3u` de produção
  (650 MB) levou a RSS de 968 MB a 4,4 GB dentro dessa função.
- Correção (2026-12-04): a função passou a ler em streaming. Uma primeira
  passagem procura uma adoção, e só os arquivos com adoção são reescritos via
  arquivo temporário e `os.replace`. Com o mesmo `master.m3u` e o
  `vod-normalized.m3u`, o pico ficou em 69 MB. O teste
  `test_apply_logo_overrides_streams_files_without_loading_them` falha sem a
  correção, porque proíbe a leitura integral da playlist.
- Limites: o preload de variantes do catálogo continua carregando todas as
  variantes em memória (cerca de 0,7 GB com 5,4 milhões). Isso cabe hoje, mas
  cresce com o catálogo.

## Teste de dedup dependia da versão do Python (defeito de teste)

- Onde: `tests/test_coverage_pipeline.py`, teste de dedup com arquivo ilegível.
- Ambiente: job `Pytest 3.11` do CI; passava no Python 3.14 local.
- No 3.11, `Path.is_file` e `Path.exists` passam por `Path.stat`, que o teste
  substituía para simular `PermissionError`; o teste falhava com
  `PermissionError: sem acesso` antes de chegar ao código medido.
- Correção em `65827c4`: o teste usa `os.path` para as próprias verificações.
  Validado com a suíte inteira no 3.11 (TOTAL 100%).
- Lição registrada na skill: rodar a suíte no piso (3.11) quando o teste
  substitui métodos de `pathlib`.

## Na TV, a ficha do canal abria sem foco e o controle não tocava o canal

- Onde: `apps/android/.../ui/PlayerOverlay.kt`, em `ChannelDetailSheet`.
- Ambiente: emulador Android TV API 24 (1280×720, D-pad) e a caixa de
  referência (Android 7.1.2); JDK 27 no build.
- Esperado: OK no cartão abre a ficha com "Assistir agora" focado. Observado:
  o foco ficava no cartão de trás; setas e OK agiam na grade escondida e não
  havia como tocar um canal pelo controle (ATV-04).
- Causa confirmada: a ficha é um overlay na mesma composição, sem pedir foco;
  o véu de fundo e o corpo da ficha eram `clickable` vazios, focáveis e sem
  destaque.
- Correção (2026-12-04, ATV-04): `FocusRequester` em "Assistir agora" quando
  a entrada é D-pad, `focusGroup` com saída cancelada, `BackHandler`, e véu e
  corpo com `pointerInput` (toque continua fechando, sem virar alvo de foco).
  Testes `TvFocusTest.detailSheetTakesFocusTrapsDpadAndBackRestoresFocusToCard`
  e `detailSheetPlayFavoriteAndAlternativeSourceWorkWithRemote` falham sem a
  correção (rodados contra o código antigo: 4 de 6 falhas).
- Limites: `PlayerSettingsSheet` e overlays do `RemoteHubScreen` ficam para a
  ATV-06/ATV-11.

## No herói, o D-pad parava num alvo invisível e o canal trocava sob o foco

- Onde: `apps/android/.../ui/HeroCarousel.kt`, em `HeroCarousel` e
  `HeroCompact`.
- Ambiente: emulador Android TV API 24 e Moto G7 (Android 15).
- Esperado: seta para baixo leva ao "Assistir", e OK abre o canal mostrado.
  Observado: o foco parava no contêiner do herói (um `clickable` vazio usado
  só para pausar no toque), sem destaque e sem ação; com o foco no "Assistir",
  o carrossel seguia trocando a cada 5 s e o OK abria outro canal.
- Causa confirmada: `clickable(indication = null) {}` no contêiner e pausa só
  no toque.
- Correção (2026-12-04, ATV-03): `pressTracking` (toque sem foco) e pausa
  enquanto houver foco dentro do herói. Testes
  `dpadFromAboveLandsOnHeroPlayButtonNotOnAnInvisibleContainer`,
  `heroCarouselStopsRotatingWhileFocusIsInside` e
  `compactHeroIsReachableByDpadAndPausesWithFocus` falham sem a correção.

## Ao fechar a ficha, o foco ia para o botão de menu em vez do cartão

- Onde: `apps/android/.../ui/TvMode.kt`, em `OverlayFocusHost`.
- Ambiente: emulador Android TV API 24, app completo com o catálogo real.
- Esperado: voltar fecha a ficha e o foco volta ao cartão que a abriu.
  Observado: o foco ia para "Abrir navegação", no topo da tela.
- Causa confirmada (três camadas): `focusRestorer` só guarda o filho em
  movimento por seta; `saveFocusedChild` guarda o filho imediato do grupo (o
  contêiner da `LazyRow`, não o cartão); e, quando a ficha sai da árvore, o
  nó dela que tinha foco chama `clearFocus()` no `onDetach`, e os chips da
  `LazyRow` da ficha saem quadros depois e repetem a limpeza.
- Correção (2026-12-04, ATV-04): cada item com `focusHalo` registra o próprio
  `FocusRequester` numa `FocusMemory`; o alvo é guardado no `SideEffect` que
  abre o overlay e reafirmado por quadro até ficar estável. Teste
  `backFromSheetReturnsFocusToSameCardInsideLazyRow` (cartões `PosterCard`
  reais numa `LazyRow`) falha com as duas abordagens anteriores.

## No Android 7, o player mostrava um botão de PiP que não fazia nada

- Onde: `apps/android/.../ui/PlayerOverlay.kt` e `PlayerPip.kt`.
- Ambiente: build release com R8 no emulador Android TV API 24.
- Esperado: sem PiP no aparelho, sem botão. Observado: o botão aparecia e o
  toque não tinha efeito (PiP com parâmetros só existe a partir da API 26).
- Correção (2026-12-04, ATV-01): `isPipSupported` (API 26+ e
  `FEATURE_PICTURE_IN_PICTURE`) esconde o botão. Testes `PipSupportTest`
  (JVM) e `PipCompatTest` (no aparelho: API 24 sem PiP; Moto G7 entra em PiP).

## `tools/android_device.sh install` travava no Android 7

- Onde: `tools/android_device.sh`, comando `install`.
- Ambiente: emulador API 24; `adb` do platform-tools atual.
- Esperado: instalar e voltar. Observado: `adb install` em modo streaming
  ficou parado mais de 10 minutos, sem erro.
- Correção (2026-12-04): abaixo da API 26 o script copia o APK com `push` e
  instala com `pm install -r -t`, conferindo "Success" no texto (o `pm`
  antigo sai 0 mesmo quando falha). Sem teste automatizado (script de
  operação); verificado instalando app e testes no API 24 e no Moto G7.
