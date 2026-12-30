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

## Na TV, o voltar não fechava o player, nem na tela de erro

- Onde: `apps/android/.../ui/PlayerOverlay.kt`, no `BackHandler` de rotação.
- Ambiente: caixa MXQ Pro 4K 5G (Android 7.1.2, 1 GB), build release.
- Esperado: voltar esconde os controles e, sem eles, fecha o player. Observado:
  nenhum voltar fechava o player, com vídeo ou na tela de erro. O usuário só
  saía pelo HOME. Ao reabrir o app, ele voltava ao player, e da tela de erro
  só se saía forçando a parada.
- Causa confirmada: `immersive = landscape && !isInPip` é sempre verdadeiro
  na TV, e o `BackHandler` que tira da tela cheia girando a tela engolia
  todo voltar. Na TV a tela não gira.
- Correção (2026-12-04, ATV-06): o handler de rotação fica desligado na TV.
  Os controles ganharam um `BackHandler` próprio, que os esconde. Também na TV,
  todo BACK vai direto ao `OnBackPressedDispatcher`: o Compose convertia o
  BACK em `FocusDirection.Exit` quando havia item focado, o que engolia o
  primeiro voltar e fazia a raiz pedir três toques para sair.
  Verificado na caixa: voltar esconde os controles, depois fecha o player, e
  na raiz pede confirmação. `PlayerKeysTest` cobre o mapa de teclas na JVM.
- Limites: não há teste instrumentado do voltar. O emulador não roda junto
  com a caixa, e o `connectedDebugAndroidTest` troca a assinatura do app.

## Na TV, o D-pad não chegava ao player e os botões de erro não tinham foco

- Onde: `apps/android/.../ui/PlayerControls.kt` e `PlayerOverlay.kt`.
- Ambiente: caixa MXQ, build release.
- Esperado: OK ou setas mostram os controles; na tela de erro, o foco está em
  "Próxima fonte" ou "Tentar de novo". Observado: as setas andavam pelos
  cartões do catálogo escondido atrás do player. Os botões de erro não
  tinham contorno de foco nem recebiam o foco inicial.
- Causa confirmada: o player é desenhado sobre o catálogo, na mesma
  composição, e não pedia foco. O `PlayerTextButton` não tinha `focusHalo`.
- Correção (2026-12-04, ATV-06): o player pede o foco ao abrir e prende o
  D-pad (`focusProperties { onExit = cancelFocusChange() }`). O foco do
  play/pausa é pedido só depois que os controles entram na árvore, porque no
  mesmo quadro do OK o pedido falhava em silêncio. A tela de erro foca a ação
  principal. Todos os botões do player e da folha de ajustes têm
  `focusHalo`. Verificado na caixa por captura HDMI.

## Servidor configurado fora do ar deixava o indicador girando por minutos

- Onde: `apps/android/.../catalog/PublishedCatalogClient.kt` e
  `CatalogRepository.sync`.
- Ambiente: caixa MXQ e emulador API 24, servidor configurado e parado.
- Esperado: dizer que o servidor falhou e seguir com o catálogo local.
  Observado: o app esperava até 60 s por chamada, no v2 e depois no v1. Em
  seguida reconstruía o catálogo das 88 fontes embarcadas, o que levava
  minutos com o indicador girando e sem nenhuma mensagem.
- Correção (2026-12-04, ATV-07): o prazo de conexão é de 8 s e o de leitura,
  de 12 s, com teto total de 180 s. Host inalcançável não tenta o v1. Com
  catálogo em cache, a sincronização para com `ServerUnavailableException`,
  e um aviso mostra "Sem servidor · catálogo local de <data>" com "Tentar de
  novo". O teste `silentServerFailsFastWithReasonAndSkipsV1` falha sem a
  correção, porque espera erro em menos de 5 s e uma única requisição.
- Limites: sem cache, o fallback para as fontes embarcadas continua igual.

## Caixa de 1 GB caía ao baixar o catálogo publicado

- Onde: `apps/android/.../catalog/PublishedCatalogClient.kt` (pedaços do
  catálogo v2) e no `AndroidManifest.xml`.
- Ambiente: caixa MXQ (Android 7.1.2, 1 GB), heap padrão de 192 MB, catálogo
  publicado com 42.142 canais (113 pedaços, 60 MB de JSON).
- Esperado: trocar o catálogo local pelo publicado. Observado:
  `OutOfMemoryError` ("failed due to fragmentation") durante a decodificação,
  e o app fechava.
- Causa confirmada: cada pedaço (até 7,5 MB) era lido inteiro como `String`
  (cerca de 15 MB em UTF-16) por cima do catálogo de 30 mil canais já na
  tela, num heap de 192 MB com GC que não compacta.
- Correção (2026-12-05): os pedaços são decodificados em streaming
  (`decodeFromStream`), e o app pede `largeHeap`, o que nessa caixa sobe o
  teto para 512 MB. Na caixa, o catálogo publicado carregou em 2 min 47 s,
  com heap de 250 MB e PSS de 300 MB. Não há teste automatizado de memória;
  os testes do cliente (`PublishedCatalogClientTest`) cobrem o resultado.
- Limites: o catálogo publicado e o anterior ainda coexistem na memória
  durante a troca. Reduzir isso é trabalho da ATV-09.

## Tela "Conexões" inalcançável pelo controle

- Onde: `apps/android/.../ui/Screens.kt` (overlay de configurações) e
  `SyncScreen.kt` (`ControlRoomPanel`).
- Ambiente: caixa MXQ, build release.
- Esperado: chegar ao endereço e ao token pelo D-pad. Observado: nenhum item
  recebia foco, e setas e TAB não faziam nada. Era impossível configurar o
  servidor na TV sem toque.
- Correção (2026-12-05, parte da ATV-11): a tela pede o foco ao abrir
  (botão fechar), prende o D-pad e põe `focusHalo` nos campos e botões.
  Verificado na caixa: URL e token gravados só com teclas.
- Limites: num campo de texto de uma linha, a seta para baixo não sai do
  campo, e com o teclado na tela as setas ficam com o teclado. Para ir ao
  próximo campo é preciso fechar o teclado com voltar e usar TAB, ou
  confirmar no teclado. Navegação por setas entre campos continua na ATV-11.

## Busca na TV sem como digitar pelo controle

- Onde: `apps/android/.../ui/TopSearchBars.kt` (`SearchBar`) e a busca do
  Cinema em `RemoteHubScreen.kt`.
- Ambiente: caixa MXQ (Android 7.1.2), build release do `main` em 2026-12-06.
- Esperado: digitar um termo com o D-pad. Observado: o campo abre o teclado
  de toque do sistema (LatinIME), que não tem navegação por teclas; as setas
  não digitam e a seta para baixo não sai do campo.
- Causa: a caixa não tem teclado Leanback, só LatinIME e Pinyin. O app
  dependia do teclado do sistema.
- Correção (2026-12-06, parte da ATV-11): na TV o campo é só leitura e a
  digitação é pelo `TvKeyboard`, um teclado do próprio app em que cada tecla
  recebe foco. Regras cobertas por `TvKeyboardTest`.
- Limites: ainda não verificado num aparelho. "Conexões" (endereço e token)
  continua com o campo do sistema.

## Cobertura do Android abaixo do piso no `main`

- Onde: workflow `Coverage`, job "Pisos de cobertura", commit `6a4a113`.
- Observado: Android unitário em 22,11% (1458 de 6595 linhas), piso de 22,4%.
  As telas novas de Estatísticas e Cinema entraram sem teste na JVM
  proporcional; o gate do PR não mede o Android.
- Correção (2026-12-06): testes novos de lógica que roda na JVM
  (`GuideTest`, `TvKeyboardTest` e a decodificação completa das
  estatísticas em `RemoteHubContractsTest`). O número precisa ser conferido
  no próximo run do `Coverage`.

## "Testar conexão" do Android dava HTTP 404 pelo gateway

- Onde: `apps/android/app/src/main/java/com/streamworks/android/data/ServerReachability.kt`,
  em `ServerReachability.check`.
- Ambiente: Moto G7 (Android 15) com o release 1.21.0, endereço do homelab
  pelo Tailscale (`/catalog` atrás do gateway Caddy), 2026-12-07.
- Esperado: o botão confirmar que o servidor responde e aceita o aparelho.
  Observado: "Servidor respondeu HTTP 404 · serviço indisponível ou rota
  incorreta" com o catálogo sincronizando normalmente. O usuário era levado a
  achar que o endereço estava errado.
- Causa confirmada: a sonda pedia `/api/status`, que o gateway não expõe
  (traz o log de atualização). Só o Control Room direto na LAN a respondia.
- Correção (2026-12-07): a sonda pede `/api/catalog-v2/manifest`, presente
  nos dois caminhos, com o token do próprio aparelho, e distingue "liberado"
  de "token recusado". Regressão em `ConnectionAndPlaybackTest`
  (`reachabilityUsesReadOnlyRouteWithoutCredentialsOrRedirects` confere a
  rota; `reachabilitySendsDeviceTokenAndReportsRejection` confere o token).
- Limites: o release publicado (1.21.0) segue com a sonda antiga até a
  próxima versão.

## PWA abria em branco depois que o app Android sincronizava um canal sem logo

- Onde: `apps/hub/src/renderer/src/components/ChannelLogo.tsx`, em
  `uniqueLogos`, e `apps/android/.../data/PreferencesSync.kt`, em
  `PreferencesDocument.build`.
- Ambiente: PWA servida pelo control-room em Docker, Chromium headless;
  app Android 1.21.0 num celular físico.
- Esperado x observado: a PWA devia abrir com os favoritos e recentes
  compartilhados. Ela abria em branco, sem erro de rede, para todo aparelho
  que usa o mesmo documento de preferências.
- Causa confirmada: o Android serializa `Channel` omitindo campo no valor
  padrão, então um canal sem logo ia para `/api/preferences` sem `logo`. O Hub
  trata o campo como texto obrigatório e fazia `logo.trim()` em `undefined`
  no primeiro render, o que derrubava a árvore inteira do React.
- Correção (2026-12-07): o Hub completa os campos de texto e a qualidade ao
  ler o documento e o `ChannelLogo` aceita valor ausente
  (`library.test.ts`, "completa canais vindos de outro cliente";
  `ChannelLogo.test.tsx`, "não quebra com canal sem logo"). O Android passa a
  enviar sempre os campos (`PreferencesSyncTest`,
  `buildAlwaysSendsTheTextFieldsTheHubRequires`).
- Limites que continuam: o servidor segue tratando o documento como opaco; um
  terceiro cliente que escreva outro formato depende da tolerância do Hub.

## Hub desktop parava de atualizar a playlist quando ela passava de 64 MiB

- Onde: `src/control_room_server.py`, em `_sync_remote_playlist_once`.
- Ambiente: Hub Electron 1.21.0 com o backend embarcado, Linux.
- Esperado x observado: a sincronização da playlist remota devia trazer o
  catálogo do dia. Com a `functional.m3u` em 86 MB ela recusava a resposta
  ("excede 64 MiB") e o Hub seguia com a playlist antiga, sem aviso na tela.
- Causa confirmada: teto fixo de 64 MiB, definido quando a playlist tinha
  9 MB.
- Correção (2026-12-07): teto de 256 MiB
  (`test_control_room_server.py`, teste da playlist remota, confere a folga).
- Limites que continuam: a playlist é lida inteira em memória; o Hub desktop
  só recebe os canais ao vivo por esse caminho, não o Cinema.

## Watchdog dizia "reagendado" e o job nunca rodava na máquina de cálculo

- Onde: `tools/ci/watchdog.sh`, seção 4d, e `tools/ci/laptop_job.sh`.
- Ambiente: jobs por timer do systemd, cada um num contêiner de um job só.
- Esperado x observado: job auxiliar adiado pelo lock devia ser relançado. O
  watchdog registrava "reagendado: source-health" a cada 12 h e o job não
  rodava; o aviso "adiado pelo lock" se repetiu por três dias.
- Causa confirmada: o relançamento era um processo em segundo plano dentro do
  contêiner do watchdog, que morre quando o watchdog termina.
- Correção (2026-12-07): no contêiner de um job só o pedido vai para
  `data/run-state/aux-reschedule.list` e `laptop_job.sh` dispara a unit do
  job (`test_aux_job_state.py`,
  `test_watchdog_in_ephemeral_container_hands_reschedule_to_the_host`).
- Limites que continuam: a leitura do arquivo em `laptop_job.sh` não tem
  teste automatizado; foi conferida à mão.

## Player do Hub podia ficar para sempre em "Validando origem"

- Onde: `apps/hub/src/renderer/src/lib/streamProbe.ts`, em `runProbe`, e
  `apps/hub/src/main/liveRelay.ts`, em `createOriginHlsNegotiator`
  ([HUB-03](../hub/HUB-03-live-validating-origin.md)).
- Ambiente: Hub desktop (Electron) e PWA; reprodução em Vitest (jsdom e
  Node) e conferência no Electron real sob `xvfb`, com backend local e
  origem sintética, em 2026-12-10.
- Esperado x observado: a sonda da origem tem prazo e, vencido, o player
  tenta a próxima fonte ou mostra o erro. O renderer esperava a sonda sem
  prazo e guardava a promessa pendente no cache por 3 minutos: uma IPC
  `stream:probe` (ou `/api/probe`) que não respondesse prendia o player em
  "Validando origem", e também a próxima abertura do mesmo canal. A
  negociação de HLS da origem no main também esperava o `fetchHead` sem
  prazo próprio.
- Causa: falta de prazo no renderer e na negociação. O sintoma de SITE-01
  (Hub parado em "Validando origem" com a IPC respondendo) **não foi
  reproduzido**: no Electron real, uma origem Xtream cujo `.m3u8` manda os
  headers e para responde à IPC em 3,0 s, porque o abort encerra a leitura;
  o canal sintético toca em 4 s com e sem a correção. O `App` passa
  callbacks estáveis ao player, então também não há laço de recarga.
- Correção (2026-12-10, PR da HUB-03): `PROBE_RENDERER_TIMEOUT_MS` (15 s)
  no renderer, sem guardar a falha no cache, e `HLS_NEGOTIATION_TIMEOUT_MS`
  (4 s) na negociação. Testes que falham sem ela:
  `sonda que nunca responde vira timeout e não fica no cache (HUB-03)`,
  `desiste da origem que para depois dos headers (HUB-03)` e
  `sonda pendurada não prende o player em "Validando origem" (HUB-03)`.
- Limites: se o sintoma voltar com a sonda respondendo, a causa está depois
  da sonda; capture o log do renderer (`getServerLogs`) e o estado do
  player nesse momento.

## Rádios e filmes publicados no gênero errado na playlist

- Onde: `src/iptv_catalog.py`, em `classify_category` (hoje `classify_genre`).
- Ambiente: daily de produção em Docker, run `48dc5477` de 2026-12-10,
  medido com Python 3.14 sobre as 199.597 URLs do índice.
- Esperado x observado: o `group-title` da playlist (e o Android offline)
  diz o gênero do canal. As regras corriam sobre título, grupo e fonte
  concatenados, e a primeira regra da lista vencia em qualquer parte do
  texto: 27 mil rádios do grupo "BrightWall Technology (FM Radio)" saíam como
  Ciência (`tech` vem antes de `radio`), 150 filmes do grupo "Filmes - Animação"
  saíam como Esportes ("Barbie e os Golfinhos Mágicos" casava `golf`,
  "Combatentes da Liberdade" casava `combate`) e "MTV Jersey Shore" saía como
  Música. A concordância com o índice era de 49% em Música e 51% em Infantil.
- Causa confirmada: ordem das evidências, não a lista de palavras.
- Correção (2026-12-10, PR da CAT-04): rádio primeiro, grupo de filme ou
  série antes do título, título antes do grupo e da fonte, e palavra de luta
  ou automobilismo sem força em VOD. Testes que falham sem ela (15 de 26):
  `tests/test_pipeline_genre.py`, entre eles
  `test_vod_movie_group_is_never_published_as_sports`.
- Limites: o índice ainda discorda em canais que a base de referência põe em
  outra categoria (AXN e Sony Channel em Filmes, MTV de programa em
  Entretenimento); a auditoria de cada run mede essa diferença.

## Filtro ou fonte gravados pela UI quebravam em várias linhas

- Onde: `src/config_entities.py`, em `_validate_filter`, `_validate_source`
  e `_validate_host`.
- Ambiente: fuzzing com Atheris (`tools/fuzz/fuzz_config.py`), Python 3.14,
  2026-12-10.
- Esperado x observado: um item aceito pela aba de configuração é gravado
  como uma linha e volta igual. A validação só recusava `\n`, mas o arquivo
  é relido com `splitlines`, que também quebra em `\r`, `\v`, `\f`,
  `\x1c`–`\x1e`, `\x85`, `\u2028` e `\u2029`. Um filtro "a\r.*" virava dois
  filtros, e o `.*` descartava o catálogo inteiro. O host passava com um
  `\n` antes da porta ("cdn.test\n:8080") porque o `$` do regex aceita um
  `\n` final.
- Causa confirmada: checagem de quebra de linha incompleta e regex com
  `match` + `$` em vez de `fullmatch`.
- Correção (2026-12-10, PR da COV-15): `_breaks_line` recusa qualquer valor
  que o `splitlines` partiria, e os regex de nome, host e grupo usam
  `fullmatch`. Testes que falham sem ela em `tests/test_fuzz_regressions.py`
  (`test_filter_with_any_line_break_is_rejected`,
  `test_source_field_with_carriage_return_is_rejected`,
  `test_host_with_newline_before_port_or_path_is_rejected`).
- Limites: arquivo editado à mão com esses caracteres continua sendo lido
  linha a linha, como sempre foi.

## URL com IPv6 malformado derrubava a validação e o relay HLS

- Onde: `src/config_entities.py` (`_validate_host`, `_validate_source`) e
  `src/control_room_server.py` (`HlsRelay.rewrite_manifest`).
- Ambiente: fuzzing com Atheris (`fuzz_config.py`, `fuzz_hls.py`), Python
  3.14, 2026-12-10.
- Esperado x observado: `urlparse("http://[x")` e `urljoin` levantam
  `ValueError: Invalid IPv6 URL`. Na configuração isso escapava do
  `ConfigItemError` e virava erro 500 em vez de mensagem na UI. No relay,
  uma linha dessas num manifesto de terceiro derrubava a reescrita inteira e
  o canal parava por causa de um segmento.
- Correção (2026-12-10, PR da COV-15): a validação traduz o `ValueError` em
  `ConfigItemError`; o relay troca a linha inválida por linha em branco (e
  `URI=""` no atributo), e o resto do manifesto segue. Testes:
  `test_malformed_ipv6_url_is_a_validation_error` e
  `test_bad_manifest_line_does_not_break_the_rewrite`.

## Ajuste numérico infinito ou NaN derrubava runtime_settings

- Onde: `src/runtime_settings.py`, em `_normalize`.
- Ambiente: fuzzing com Atheris (`fuzz_config.py`), Python 3.14, 2026-12-10.
- Esperado x observado: "1e999", "Infinity" e "NaN" viram `float`.
  Infinito derrubava o `int()` com `OverflowError`, fora dos erros que
  `validate` traduz (a aba de ajustes recebia erro 500), e NaN passava por
  todos os limites e era salvo.
- Correção (2026-12-10, PR da COV-15): valor não finito é recusado com
  "esperado número finito". Teste:
  `test_non_finite_numbers_are_rejected_not_raised`.

## Gaveta fechada recebia o foco do controle remoto na TV

- Onde: `apps/android/.../ui/CatalogDrawer.kt` (e a folha de ajustes do player
  em `PlayerOverlay.kt`).
- Ambiente: emulador Android TV API 24 (`streamworks-atv-api24`), build
  debug, 2026-12-10.
- Esperado x observado: fechada, a gaveta de navegação fica fora da tela.
  Com o foco no botão de menu, a seta para a esquerda levava o foco para os
  itens da gaveta invisível, e o halo sumia da tela. Aberta pelo menu, a
  gaveta não tomava o foco. A folha de ajustes do player (tecla MENU) abria
  sem foco em nenhuma linha.
- Causa confirmada: a gaveta do Material 3 fica composta mesmo fechada, sem
  `focusProperties` que recusem a entrada, e nenhuma das duas pedia o foco ao
  abrir.
- Correção (2026-12-10, PR da ATV-04): fechada, cada item da gaveta recusa o
  foco (`canFocus = open`); aberta, `onExit` prende as setas e o foco inicial
  vai para "Início"; voltar devolve o foco ao menu. Um `onEnter` cancelado na
  gaveta inteira deixava a primeira tecla sem foco nenhum. A folha
  pede o foco na qualidade atual e não tem puxador na TV. Teste que falha sem
  ela: `TvOverlayFocusTest` (`drawerTakesFocusTrapsDpadAndBackReturnsToMenu`,
  `playerSettingsOpenOnCurrentQualityAndBackReturnsToGear`).

## Exportação do `main` deixava arquivo velho quando dois commits saíam no mesmo segundo

- Onde: `tools/ci/export_main.sh`, no `rsync` da árvore exportada.
- Ambiente: Linux, bash, rsync 3.x; teste
  `test_jobs_run_the_main_export_not_the_working_branch` da AUD-13.
- Esperado: a exportação refletir a revisão nova do `main`. Observado: em
  cerca de uma rodada a cada três, o arquivo continuava com o conteúdo da
  revisão anterior. Na produção, o job ou o host rodariam um script velho com
  o `.revision` dizendo que estava atualizado.
- Causa confirmada: o `git archive` grava o mtime do commit nos arquivos, e o
  `rsync -a` compara tamanho e mtime. Dois commits no mesmo segundo com o
  arquivo do mesmo tamanho passavam como iguais.
- Correção (2026-12-10, AUD-13): `rsync --checksum`, que só roda quando a
  revisão muda. O teste falhava de forma intermitente sem a correção e passou
  em seis rodadas seguidas com ela.

## Funil da validação contava o DRM duas vezes

- Onde: `src/run_funnel.py`, nas perdas da validação.
- Ambiente: Python 3.11; teste
  `test_funnel_closes_entrada_equals_saida_plus_perdas` da AUD-19.
- Esperado: entrada = saída + perdas. Observado: no daily `48dc5477`, 284
  URLs a mais nas perdas, as mesmas 284 com DRM sem suporte.
- Causa confirmada: o relatório do validate lista o DRM em
  `not_tested_reasons` e em `failure_classes`; o funil somava os dois.
- Correção (2026-12-10, AUD-19, PR #103): `unsupported_drm` fora das classes
  de falha somadas. O teste de fechamento falha sem a correção.

## Publicação recopiava as fichas do Cinema a cada ciclo sem mudança

- Onde: `tools/ci/publish_to_host.sh`, bloco 5d (AUD-07).
- Ambiente: Python 3.14 no CI (`Pytest 3.14`), SQLite em WAL.
- Esperado: o `vod_metadata.db` ir ao host só quando muda. Observado: o
  segundo ciclo sem mudança copiava de novo; na produção seriam ~64 MB a cada
  5 minutos sempre que um escritor tivesse fechado o banco antes.
- Causa confirmada: a cópia abre o banco em modo somente leitura, e o SQLite
  cria um `-wal` vazio mais novo que o banco. O teste do 3.11 não via porque a
  conexão do próprio teste ficava aberta (`with sqlite3.connect` não fecha).
- Correção (2026-12-10, PR #104): só um `-wal` com conteúdo conta como
  mudança. `test_publish_ships_vod_metadata_cache_when_it_changes` falha sem
  ela no 3.14.

## Relay HLS levantava exceção com URL de IPv6 malformado

- Onde: `src/control_room_server.py`, em `HlsRelay._is_http_url`.
- Ambiente: job `Atheris (hls)` do workflow `Fuzzing`, Python 3.14, no PR #110.
- Esperado: URL inválida pedida ao `/hls-proxy` é recusada. Observado: com um
  colchete de IPv6 malformado (`http://[::1`), o `urlparse` levanta
  `ValueError: Invalid IPv6 URL` e a exceção escapa de `is_allowed`, derrubando
  o tratamento do pedido em vez de responder que a URL não é permitida.
- Causa confirmada: `urlparse` sem tratamento de `ValueError`.
- Correção (2026-12-11, PR #110): URL que o `urlparse` rejeita não é HTTP.
  `test_relay_rejects_malformed_ipv6_url_without_raising` falha sem ela.

## Busca do desktop abria com uma faixa vazia de 48 px no topo

- Onde: `apps/hub/src/renderer/src/components/SearchOverlay.tsx`, no
  espaçador `native-titlebar-spacer`.
- Ambiente: Hub no Electron 1.23.0 (Linux, X11), revisão visual de
  2026-12-11.
- Esperado: a busca começar logo abaixo da barra de título. Observado: uma
  faixa escura e vazia de 48 px entre a barra de título e o campo de busca.
- Causa confirmada: o PR #129 passou a abrir a busca abaixo da TitleBar, para
  não esconder os botões da janela. O espaçador que reservava a altura da
  TitleBar quando a busca a cobria ficou sobrando.
- Correção (2026-12-11, COV-07): espaçador removido. O teste
  `abre abaixo da TitleBar, sem faixa vazia duplicada no desktop` confere a
  posição e falha com o espaçador.
- Limites: a posição foi conferida só no Electron do Linux.

## Estatísticas e presets mostravam decimal com ponto

- Onde: `apps/hub/src/renderer/src/components/StatsPanel.tsx` (duração e
  throughput por etapa), `StatusOverview.tsx` (taxa do benchmark no card de
  preset) e `RemoteStatusPanel.tsx` (progresso da validação remota, achado no
  lote 3).
- Ambiente: Hub 1.23.0, renderer em Vitest 4 e Electron.
- Esperado: decimal com vírgula, como no resto da UI em pt-BR. Observado:
  "12.3s", "100789.5/s", "(18.1%)" e "1.84%".
- Causa confirmada: `toFixed(1)` no lugar da formatação `pt-BR`. O PR #129
  corrigiu os cards de métricas e o histórico, mas não esses dois pontos.
- Correção (2026-12-11, COV-07): `toLocaleString('pt-BR')` com uma casa. Os
  testes `etapas sem denominador e sem duração mostram o que falta` e
  `mostra métricas, presets do backend...` conferem o texto com vírgula.
- Limites: o texto dos alertas vem do backend, corrigido no PR #129.

## Busca global não achava canal quando a busca vinha sem acento

- Onde: `src/control_room_server.py`, em `ChannelStore.get_channels` e
  `ChannelStore.get_channel_groups` (rotas `/api/channels` e o caminho sem
  índice de `/api/channel-groups`).
- Ambiente: `control_room_server.py` real numa raiz temporária, playlist
  sintética, Hub web no Chromium do Playwright (E2E da COV-12, 2026-12-11).
- Esperado: "noticias" achar "Notícias do Dia" e "sao paulo" achar "São
  Paulo TV", como já fazem a busca do Cinema e a do índice de canais.
  Observado: zero resultados; só a grafia com acento achava.
- Causa confirmada: as duas funções comparavam com `lower()`/`casefold()`,
  sem tirar o acento.
- Correção (2026-12-11, COV-12): `_search_fold` (sem acento e sem caixa,
  memorizado) nos dois filtros. Os testes
  `test_search_ignores_accents_and_case_in_channels_and_groups` (pytest, falha
  sem a correção) e `busca global consulta o servidor e acha pelo nome sem
  acento` (E2E) cobrem o caso.
- Limites: a busca do índice de canais (`channel_index`) não foi alterada; ela
  já dobrava acento.

## Publish parava no run-state por arquivo de root no host

- Onde: `tools/ci/publish_to_host.sh`, no rsync do `data/run-state/`.
- Ambiente: timer `streamworks-job@publish` da máquina de cálculo, em
  2026-12-11, logo depois do merge do AUD-42 (PR #137).
- Esperado: o publish levar os `run-*.json` e seguir até o deploy do host.
  Observado: `rsync: [generator] chgrp ".../run-79c04a2b-….json" failed:
  Operation not permitted (1)`, saída 23, e o `set -e` parou o script antes
  do marcador `publish-source.json`, da fila e do `deploy_host.sh`. O host
  ficou em `76e750d`.
- Causa confirmada: dois `run-*.json` do host eram de root, de quando o
  pipeline rodava lá. Com o conteúdo igual, o `rsync -a` só tenta ajustar o
  grupo do arquivo existente, e o usuário do SSH não pode.
- Correção (2026-12-11): o rsync do run-state vai sem dono, grupo e modo, e
  uma falha nele vira aviso. Os dois arquivos, idênticos aos da máquina de
  cálculo, foram apagados no host para destravar o timer antes do merge.
  `test_publish_run_state_leaves_host_owner_and_mode_alone` e
  `test_publish_continues_when_run_state_copy_fails` falham sem a correção.
- Limites: o teste não cria arquivo de root; confere que modo e grupo do
  arquivo do host não mudam.

## Cache local ilegível no Android fazia o app pedir o catálogo v1 inteiro em memória

- Onde: `apps/android/app/src/main/java/com/streamworks/android/catalog/PublishedCatalogClient.kt`,
  em `fetchPublishedSnapshotV2`, `fetchPublishedSnapshotV1` e
  `pruneChunkCache`; `CatalogRepository.kt`, em `loadCached`.
- Ambiente: caixa MXQ Pro 4K 5G (Android 7.1.2, 1 GB, heap de 192 MB),
  release 1.24.0, medições de 2026-12-13 (ATV-13). Testes na JVM com JDK 27
  e MockWebServer.
- Esperado: com o `catalog.json` truncado, o app refazer o catálogo pelos
  chunks v2 que já estão no disco, e `files/catalog-v2-chunks` guardar só o
  run atual. Observado: o ETag do manifesto continuava guardado, o servidor
  respondia 304, o cliente não tinha snapshot completo para devolver e caía em
  `GET /api/catalog-snapshot`, que lê até 64 MiB em `ByteArray` e converte em
  `String`. No disco, `catalog-v2-chunks` tinha 113 MB para um catálogo de
  ~40 MB. Impacto: numa caixa de 1 GB, o caminho do v1 é o do
  `OutOfMemoryError`, e o cache crescia a cada run.
- Causa confirmada: (1) o `If-None-Match` saía sempre que o arquivo do ETag
  existia, sem conferir se o snapshot em memória era completo e do mesmo run;
  (2) o 304 sem snapshot devolvia `null`, e `fetch()` tratava qualquer `null`
  do v2 como "v2 indisponível" e pedia o v1; (3) o v1 era lido inteiro em
  `ByteArray` e depois em `String`; (4) a poda só apagava além de 256
  arquivos, e um run tem poucas dezenas. O corpo de cada chunk leva o
  `run_id`, então o hash muda a cada run e chunk antigo nunca volta a servir.
- Correção (2026-12-13, ATV-15): o ETag fica guardado com o run e só é
  enviado com o snapshot completo desse run em memória; o 304 só devolve o
  snapshot se ele ainda for do run do ETag enviado, senão o manifesto é
  refeito uma vez sem o cabeçalho; o v1 só é pedido quando o manifesto
  responde 404, 406, 501 ou 503 (servidor sem v2), e é decodificado em stream,
  com limite de 64 MiB contado nos bytes descomprimidos; a poda mantém só os
  chunks do manifesto que fechou (os do run anterior ficam enquanto o novo
  não termina) e apaga os temporários; o `run_id` do manifesto é validado
  antes de entrar no path dos chunks. O teste
  `v2_unreadableLocalCacheRefetchesV2WithoutEtagAndNeverAsksV1` falha sem a
  correção (`expected:<[/api/catalog-v2/manifest]> but was:<[/api/catalog-v2/manifest, /api/catalog-snapshot]>`).
  Acompanham, em `PublishedCatalogClientTest`:
  `v2_keepsOnlyTheCurrentRunChunksAfterThreeRuns`,
  `v2_reusesUnchangedChunkAndDropsTheOneThatLeftTheManifest`,
  `v2_interruptedSyncKeepsPreviousRunChunksAndEtag`,
  `v2_legacyEtagFileWithoutRunCostsOneRefetchThenSteady304`,
  `v2_304WithoutUsableSnapshotRetriesOnceWithoutEtag`,
  `v2_304ForAnotherRunThanTheOneInMemoryRetriesWithoutEtag`,
  `v2_etagWriteFailureStillReturnsTheSnapshotAndPrunes`,
  `v2_rejectsRunIdThatLeavesTheChunksPath`,
  `v1_refusesBodyAboveTheLimitMidStreamWithoutContentLength` e
  `v1_gzipBodyIsDecodedAndTheLimitCountsDecompressedBytes`.
- Limites: o `OutOfMemoryError` foi lido no código, não reproduzido em
  aparelho, e a correção ainda não foi conferida na caixa (tamanho de
  `catalog-v2-chunks` depois de três runs e abertura com o `catalog.json`
  corrompido). Durante a sincronização de um run novo o disco guarda dois
  runs. O `catalog.json` continua duplicando os chunks (AUD-15/CAT-02). O v1
  em stream não guarda mais o corpo, mas os objetos do catálogo decodificado
  continuam em memória junto com o catálogo da tela; não foi medido em
  aparelho. Com falha no meio do v2, o app mantém o catálogo que já tinha e
  mostra o motivo; na primeira instalação, sem catálogo nenhum, ele monta o
  catálogo pelas fontes embarcadas, como antes.

## Fonte esvaziada derrubou 85% do catálogo publicado pelo daily

- Onde: `src/iptv_pipeline.py`, em `_fetch_manifest_entry` e
  `_newest_cached_raw`.
- Ambiente: daily de 2026-12-15 na máquina de cálculo (Docker), run
  `909aa9a5`.
- Esperado x observado: uma fonte de pesquisa com cerca de 109 mil entradas
  passou a responder HTTP 200 com só `#EXTM3U` (8 bytes). O fetch contou como
  sucesso, o pool caiu de 205 mil para 156 mil entradas e o daily publicou
  8.261 streams contra 54.761 na véspera. A trava de qualidade só vale para a
  full, então nada segurou a publicação.
- Causa confirmada: `_looks_like_playlist_content` aceita qualquer arquivo
  com `#EXTM3U`, e só a falha do fetch aciona o espelho e o cache de
  `_recover_failed_fetch`. O mesmo arquivo vazio, gravado no raw do dia,
  ainda serviria de cache no dia seguinte (`st_size > 0`).
- Correção (2026-12-15): `_playlist_without_entries` reprova a playlist só
  com cabeçalho e comentários; o fetch vira falha ("rejeitado: playlist sem
  nenhuma entrada") e `_newest_cached_raw` pula dias com raw vazio.
  Regressão: `test_header_only_playlist_fails_the_fetch` e
  `test_recover_skips_an_emptied_day_and_uses_the_last_good_one` em
  `tests/test_ops_hardening.py`.
- Limites: o cache vale por 7 dias; se a fonte continuar vazia depois disso,
  ela sai do catálogo e entra na quarentena como qualquer fonte fora do ar.
  Uma queda grande de publicados no daily continua sem trava própria
  ([AUD-52](../audit/AUD-52-daily-publishes-large-drop.md)).
- Produção: o daily manual de 2026-12-15 (`c208589e`, 54.486 publicados) e o
  daily de 2026-12-16 (`46d08b0f`, imagem no `main` `98836c1`, que contém a
  correção) recuperaram a fonte do cache ("cache reutilizado de 2026-12-14" e
  "… de 2026-12-15"). No daily de 2026-12-16 o normalize manteve 205.001
  entradas e o validate publicou 54.770 de 63.793, contra 8.261 de 15.299 no
  `909aa9a5` e 54.761 de 63.716 no `fd50a00d`.
- Achado da conferência de 2026-12-16, ainda aberto: a janela de 7 dias não
  expira para uma fonte que continua vazia. O arquivo recuperado é copiado
  para o raw do dia (`_recover_failed_fetch`), e no dia seguinte
  `_newest_cached_raw` acha essa cópia como se fosse um download de ontem. A
  fonte vazia desde 2026-12-15 seguiria entrando no catálogo com os dados de
  2026-12-14 indefinidamente, sem chegar à quarentena
  ([AUD-56](../audit/AUD-56-fetch-cache-never-expires.md)). Confirmado no
  daily manual `a5bddcb1` do mesmo dia: a fonte voltou como "cache reutilizado
  de 2026-12-15", que já era uma cópia. Corrigido na AUD-56: a cópia grava o
  dia do download real em `<fonte>.m3u.origin` e a janela conta a partir dele
  (`tests/test_ops_hardening.py`, `test_recovery_window_counts_from_the_real_download`
  e vizinhos).

## Primeiro manifesto por país depois de uma publicação estourava o tempo do app

- Achado em 2026-12-14, na caixa de TV, durante a medição da
  [ATV-14](../android/ATV-14-country-scope-catalog.md): uma abertura logo
  depois de um run novo terminou em `SocketTimeoutException` (12 s de
  leitura); as seguintes sincronizaram.
- Causa: a troca de run esvazia a geração v2 e os recortes, e o que faltava
  era remontado dentro do primeiro pedido, no host de publicação. O passo de
  publicação já pede o manifesto completo depois de trocar o run, então o que
  sobrava para o aparelho era o recorte do país, ou tudo, se ele chegasse
  antes desse passo. Qual etapa passou dos 12 s não foi conferido no log do
  host.
- Correção: `ChannelStore.warm_catalog_v2`, chamada a cada 30 s por
  `_catalog_v2_warm_loop`, remonta a geração do run vigente e os recortes dos
  últimos países pedidos. Não monta nada num processo que nunca serviu o v2.
- Regressão: `test_warm_rebuilds_the_run_and_the_asked_scopes_after_a_publication`
  em `tests/test_catalog_v2_country.py` (o pedido depois da ronda não monta
  nada), com `test_warm_builds_nothing_before_any_device_asked_for_v2`,
  `test_warm_remembers_only_the_last_asked_countries`,
  `test_warm_skips_a_country_missing_from_the_new_run`,
  `test_idle_warm_round_checks_the_playlist_once_and_builds_nothing` e
  `test_warm_loop_survives_an_error_and_stops_on_shutdown`.
- Limites: depois de reiniciar o servidor (cada implantação) a lista de
  países pedidos se perde e o primeiro pedido monta sob demanda; um aparelho
  que sincroniza antes de a ronda terminar (até 30 s para começar, mais a
  montagem) ainda pode esperar. O tempo de leitura do app não mudou.
- Medição em produção em 2026-12-15, na caixa de TV: a primeira abertura
  depois do run novo sincronizou em 10,4 s, sem estouro, e a segunda em
  0,31 s. A ronda não pôde ser confirmada: uma implantação reiniciou o
  servidor às 03:27, depois do último pedido v2 da caixa, e nada registra a
  ronda no log. Detalhes em
  [`android-benchmarks.md`](../../docs/platforms/android-benchmarks.md),
  seção "Primeira sincronização depois de uma publicação".
- Segunda e terceira tentativas (2026-12-15 e 2026-12-16): também sem prova
  da ronda. O host reiniciou sozinho às 16:47 de 2026-12-15 e uma implantação
  recriou o control-room às 01:32 de 2026-12-16; nos dois casos a lista de
  países pedidos se perdeu e o daily `46d08b0f` só teve a montagem do
  aquecimento. Enquanto essa lista viver só na memória, a ronda some a cada
  reinício ([AUD-54](../audit/AUD-54-v2-round-forgets-scopes.md)).
- Quarta tentativa (2026-12-16, daily manual `a5bddcb1`): ronda provada. A
  caixa pediu BR às 10:42, o snapshot foi publicado às 11:42 sem reinício no
  meio, e o log mostra `v2 montado pela ronda: run a5bddcb1, escopo BR,
  1656 ms` 2 s depois da geração completa do aquecimento, sem pedido de
  aparelho. A ronda fica dependente da AUD-54 para sobreviver a reinícios.
- Dailies agendados de 2026-12-21 (`a9794d86`) e 2026-12-22 (`d41c313f`),
  no mesmo processo do control-room: nas duas publicações, o log mostra
  `v2 montado pela ronda`, escopo BR, 1 a 2 s depois do aquecimento do
  publicador, em 1250 e 1810 ms, sem pedido de aparelho depois da publicação.
  O tempo de sincronização no app não foi medido, porque a caixa de TV estava
  fora do ar em 2026-12-22.

## Filtro "sem país" vinha vazio nas emissoras e na playlist do índice

- Achado em 2026-12-14, no QA da fase 1 da
  [CAT-02](../catalog/CAT-02-android-index.md), por um teste do cliente
  Android contra as respostas do servidor para um índice sintético.
- Causa: `country=__UNKNOWN__` é o marcador de "sem país". Só
  `_index_channel_groups` o trocava por país vazio; `_index_category_brands`
  e `_index_m3u` procuravam um país chamado `__UNKNOWN__` e não achavam card
  nenhum. Com o mesmo filtro, a lista tinha canais e as emissoras, as
  modalidades e a playlist vinham vazias.
- Correção: `_index_filters` em `src/control_room_server.py` monta os filtros
  das três rotas e faz a troca num ponto só.
- Regressão: `test_unknown_country_marker_means_no_country_on_every_index_route`
  em `tests/test_channel_index.py` (falha sem a correção), e
  `brandsOfChannelsWithoutCountryComeFilled` em `ChannelIndexClientTest`.
- Limites: o Hub só manda `category` para `/api/category-brands` e não usa
  `/api/catalog.m3u` com esse marcador, então o defeito não aparecia nele.

## Barra de busca do player parava no meio do arraste

- Achado em 2026-12-14, no bump do jsdom 31.0.1 para 31.3.0 (PR #182),
  pelos testes de `SeekBar.test.tsx`.
- Onde: `apps/hub/src/renderer/src/components/SeekBar.tsx`, em
  `onPointerDown` e `onPointerUp`.
- Ambiente: Node 24 local, Vitest 5 com jsdom 31.3.0.
- Esperado x observado: clicar e arrastar deve pausar, buscar e retomar o
  vídeo. Com o jsdom 31.3, `setPointerCapture` lançou `NotFoundError` ("No
  active pointer with the given id (0) is found") antes do seek, e nem a
  busca nem a retomada aconteciam. Nos navegadores o mesmo erro sai quando o
  ponteiro já não está ativo, por exemplo depois de um `pointercancel`.
- Causa: a captura do ponteiro era chamada sem tratamento de erro, como se
  nunca falhasse.
- Correção: PR #182 (`3f8b7bb`); a captura passa a ser opcional e o erro é
  ignorado.
- Regressão: os testes "clicar pausa, arrastar busca e soltar retoma o que
  estava tocando" e "não retoma vídeo que já estava pausado e ignora botão
  direito" em `SeekBar.test.tsx`, que falham com o jsdom 31.3 sem a correção.
- Limites: não foi reproduzido num navegador real; a evidência é o
  comportamento do jsdom e a especificação de Pointer Events.

## Vitrine do índice não se identificava como índice

- Achado em 2026-12-14, no QA da fase 1 da
  [CAT-02](../catalog/CAT-02-android-index.md).
- Causa: `/api/channel-groups?category=destaque` respondia pelo índice sem o
  campo `source`, que as outras páginas trazem. O cliente não tinha como
  distinguir essa vitrine da do servidor sem índice, cujos cards vêm sem
  saúde nem formato, e aceitava as duas.
- Correção: a vitrine do índice traz `"source": "channel_index"`; o cliente
  Android exige o campo também nela.
- Regressão: `test_routes_serve_from_the_index` em
  `tests/test_channel_index.py` e
  `featuredShelfOfAServerWithoutIndexIsNotTakenForTheIndex` em
  `ChannelIndexClientTest`.
- Limites: o Hub não lê o campo. O arquivo
  `groups-featured.json` dos testes do app é conferido contra o servidor por
  `tests/test_android_index_fixtures.py`.

## A categoria completa não permitia repetir uma atualização que falhou

- 2026-12-14, CAT-02, Linux e JDK 27, teste JVM. Em
  `catalog/IndexCategoryPager.kt`, `retry` procurava a próxima página da
  lista antiga. Quando a nova publicação falhava no primeiro pedido e a
  anterior já estava completa, o botão não fazia nada.
- `failedRefreshOfCompleteListRetriesFirstPage` falhou com dois pedidos
  em vez de três. O pager agora guarda o offset que falhou e repete a
  primeira página sem misturar publicações. Falha simulada na JVM.

## A bancada aceitava a MXQ executando o APK em modo interpretado

- 2026-12-14, CAT-02, Android 7.1.2 (API 25), release. Após a
  reinstalação, o pacote estava em `interpret-only` e a rodada de 303
  quadros registrou p90 de 57 ms. O roteiro exigia compilação antecipada,
  mas `tools/android_bench.sh` iniciava a medição independentemente dela.
- `test_tv_bench_rejects_unverified_aot_before_launch` reproduziu quatro
  casos em que a bancada gravava resultado inválido. Para TV física API 25,
  agora exige `speed` e `kOatUpToDate` no pacote medido antes de parar ou
  abrir o app. Os demais aparelhos mantêm o comportamento anterior.

## Cinema perdia o foco e repetia páginas no controle remoto

- Em 2026-12-14, ATV-11, MXQ API 25 com release. Abrir Séries, entrar
  em uma série, abrir o segundo episódio e voltar duas vezes. A seleção
  continuava em Séries, mas o contorno aparecia em Filmes. Na busca
  seguinte, digitar 1 e 2 deixava só 1 e movia o foco para Filmes.
- A ficha e a série compartilhavam o destino do foco. A volta recarregava
  a primeira página e o identificador do episódio continuava pendente.
  Agora a grade preserva posição, consulta e página. A volta consome o
  destino depois de focar o cartão. O teste de interface
  `cinemaReturnsFromEpisodeToSeriesAndThenItsPoster` verifica as duas voltas.
- Quatro regressões reproduzidas na JVM em `CinemaStateTest`. A paginação
  usava o número de pôsteres únicos como deslocamento, IDs iguais com
  nomes diferentes entravam na mesma grade, a temporada informada pela API
  era descartada e o nome da série era removido até no meio do título.
  A paginação conta linhas recebidas, a grade elimina IDs repetidos,
  a temporada respeita a resposta e o rótulo remove apenas o prefixo.
- Mais dois defeitos da ficha, achados ao rodar esse teste de interface no
  celular. Título sem URL tocável mostra "Indisponível" num botão
  desabilitado, que não aceita foco: a ficha abria sem nada focado e o
  controle ficava sem dono. O foco inicial vai agora para "Voltar"
  (`cinemaDetailWithoutPlayableUrlFocusesBack`). E o botão de título de
  addon era desabilitado em "Buscando streams…", largando o foco; ele segue
  habilitado e só ignora o clique enquanto busca (sem teste próprio).
- O roteamento do Voltar na TV saiu de `Screens.kt` para
  `Modifier.tvBackToHandlers()`, usado pela raiz do app e pelos testes: sem
  ele o Compose gasta o primeiro voltar tirando o foco, e o teste da tela
  isolada reprovava por isso, não por defeito do app.
- Conferido na caixa, build release, em 2026-12-14: série, ficha do
  episódio, duas voltas com o foco no episódio e depois no pôster, e a busca
  mantendo "12". Medido: `CinemaState.kt` com 100% das linhas (40/40) nos
  testes da JVM; `RemoteHubScreen.kt` continua sem medição (COV-10).
- Os três achados que tinham ficado foram corrigidos em seguida, ainda em
  2026-12-14. O cabeçalho conta o que está na tela quando tudo já carregou
  (`headerCountsWhatIsOnScreenOnceEverythingIsLoaded`). O episódio perde o
  nome da série também quando a fonte o repete depois do código, como em
  `Série S01E01 - Série - Título`, e quando as aspas mudam de forma
  (`seriesNameInDifferentQuotesIsStillRemovedFromTheEpisode`); o primeiro
  teste, escrito sem olhar o dado do servidor, passava e não corrigia a
  tela. E o botão "Cinema" do painel de conexões abre a tela do app, não o
  Hub no navegador (`connectionsPanelKeepsOnlyTheServerStateLinkWhenCinemaIsNative`).
  Conferidos na caixa, com a reprodução de um episódio.

## Busca do Hub no iPhone mostrava a página de baixo com o teclado aberto

- Achado em 2026-12-15, no Safari de um iPhone simulado (iOS 27.2),
  [HUB-10](../hub/HUB-10-pwa-touch-ui.md): com o teclado aberto, cards da
  página "Ao vivo" apareciam por cima da lista de resultados, na faixa entre
  o fim do painel da busca e o teclado.
- Causa: o painel era encolhido para terminar onde o teclado começa
  (`bottom` com a altura coberta), e a barra de acessórios do teclado do iOS
  é translúcida; a faixa que sobrava mostrava o que estava atrás.
- Correção: o painel continua cobrindo a tela e o recuo do teclado vira
  `padding-bottom` do conteúdo (`SearchOverlay.tsx`).
- Regressão: "com o teclado virtual aberto a busca cobre a tela e recua só o
  conteúdo", em `SearchOverlay.test.tsx`. O teste anterior afirmava o
  encolhimento, que era a causa.
- Conferido no simulador depois da correção. Não conferido em iPhone físico.

## Cinema na TV: foco fora da tela ao segurar a seta, e o mesmo filme em vários cards

- Achados em 2026-12-15 na caixa de TV, com a 1.25.0 publicada
  ([ATV-11](../android/ATV-11-search-settings-dpad.md)).
- Foco fora da tela: com oito teclas para cima de uma vez na grade de filmes,
  o pôster em foco ficava acima da área visível e nenhum contorno aparecia.
  O pedido do Compose para trazer o item à tela é interrompido pelo foco
  seguinte. A grade agora rola até o pôster em foco depois de ele assentar
  (`posterReveal`, teste `focusedPosterIsBroughtBackIntoTheVisibleArea`). O
  efeito na tela só foi conferido na caixa; não há teste instrumentado.
- Filme repetido: "Título" e "Título (2021)" viravam dois cards, porque a
  chave juntava só títulos idênticos com o mesmo ano. Com ou sem o ano é o
  mesmo filme; anos diferentes continuam separados, e a versão "[L]"
  também (`sameFilmWithAndWithoutTheYearIsOnePoster`).
- Capa que não carrega: a caixa ficava vazia. A inicial do título fica
  sempre por baixo da imagem (sem teste; conferido na caixa).

## Pendências da conferência da 1.25.0, revistas em 2026-12-15

- **Card de "Ao vivo" mostrava o programa que já tinha acabado**, com a barra
  cheia, até a atualização de 5 min ([HUB-10](../hub/HUB-10-pwa-touch-ui.md)).
  O cartão passa para o seguinte (`airing`) e a página busca a lista nova uma
  vez por término (`lastEnded`), sem insistir se o guia do servidor estiver
  atrasado. Teste: "programa que acabou dá lugar ao seguinte e pede a lista
  nova uma vez", em `LivePanel.test.tsx`.
- **Busca: dois filmes pareciam o mesmo.** Registrado antes como "título
  repetido de duas fontes"; era engano. O servidor devolve dez títulos
  diferentes; dois só diferem no fim e eram cortados numa linha. O título de
  filme e de série quebra em duas linhas (teste no escopo Filmes de
  `SearchOverlay.test.tsx`). Uma junção de repetidos chegou a ser escrita e
  foi desfeita antes do commit, por não ter defeito que a pedisse.
- **Minimizar o player ignorava o toque rápido**: não confirmado. No
  simulador de iOS o segundo de dois toques se perde abaixo de cerca de um
  segundo, em qualquer botão; pode ser do simulador. Entrou
  `touch-action: manipulation` no `html`, sem efeito medido. Aberto até
  haver um iPhone físico.
- **Cinema no Android: "Servidor respondeu HTTP 502"** durante uma
  reinicialização do servidor
  ([ATV-11](../android/ATV-11-search-settings-dpad.md)). 502, 503 e 504
  dizem agora que é passageiro e pedem nova tentativa
  (`remoteHubStatusMessage`, teste `gatewayErrorsSayTheyPass`). Não
  reproduzido de novo na caixa.

## Menu de TV ao vivo anunciava uma categoria vazia com um MP4

- Em 2026-12-20, o teste Playwright do Hub com o Control Room local no Linux
  e Python 3.11 reproduziu a falha com duas emissoras e um filme sintético.
- Sem índice publicado, a rota de categorias contava o catálogo integral.
  A grade aplicava a seleção de playlists e removia o MP4. A categoria
  aparecia com um item e ficava vazia ao ser aberta.
- [HUB-12](../hub/HUB-12-explorar.md) passou a filtrar os grupos no menu e
  na grade com a mesma função de seleção. A contagem de canais ativos
  preserva o total de entradas do arquivo original.
- Regressão em `tests/test_channel_index.py` com
  `test_legacy_menu_counts_only_selected_live_groups` e no Playwright
  `realBackend.spec.ts`. O MP4 toca no Cinema e fica fora da busca ao vivo.

## Rádio sem vídeo, HEVC sem imagem e Matroska sem áudio no Hub

- Em 2026-12-20 no Linux, a origem MP3 recebeu 502 porque o normalizador exigia vídeo. O Electron avançava sem imagem em HEVC e sem áudio em Matroska com AC-3. O DASH falhava ao consultar um enum ausente no JavaScript do dash.js.
- O Hub usa áudio direto, a API de interceptação do dash.js 5 e FFmpeg para converter trilhas incompatíveis. O navegador usa HLS via MSE quando não há preferência pelo player nativo da Apple.
- Regressões em `e2e/audioVideo.spec.ts`, `VideoPlayer.test.tsx` e `damagedVideo.test.ts`. A matriz local de COV-12 usa mídia sintética. O Safari simulado exige validar o MP3 por toque.

## Android interrompia canal que redireciona de HLS para TS

- Em 2026-12-20, emulador API 37, o Media3 tentou ler os bytes MPEG-TS como manifesto por causa da extensão inicial. O controlador agora reabre o canal uma vez com o extrator de TS.
- Reprodução com `LiveSoakTest` e origem HTTP 302 de M3U8 para TS. Antes não havia primeiro quadro. Depois houve vídeo de 480 px e quatro segundos de avanço sem travamento. A tentativa inicial ainda aparece no diagnóstico.
- Os testes instrumentados também precisaram preservar tipos nas preferências, remover listeners na thread do player e calcular o toque após a rotação.

## Filmes convertidos podem perder o avanço solicitado

- Em 2026-12-20 no Linux, o player integrado abriu arquivos de 24 s pelo histórico. Em HEVC e MKV/AC-3 no Electron não chegou a 17 s após pedir o salto, mesmo repetindo o teste mais tarde. Na web o HEVC falhou no salto antecipado e passou após a conversão.
- H.264 direto passou como controle. O teste mediu o intervalo de busca e a posição do elemento de vídeo. A causa no caminho do Cinema ainda precisa de confirmação.
- [HUB-15](../hub/HUB-15-avanco-retomada.md) registra a correção local e os ensaios. O relógio relativo do trecho convertido também afetava as setas do teclado. No Electron, ignorar o índice impedia alcançar um ponto distante em rede lenta. Regressões em `VideoPlayer.test.tsx`, `cinemaSeek.spec.ts` e `test_control_room_transcode.py`. Falta integração no main.

## Reabrir um filme HEVC no Histórico do Electron interrompia o áudio

Em 2026-12-20, três execuções abriram o MP4 HEVC pelo Cinema e falharam ao voltar pelo Histórico. O Chromium informou `PIPELINE_ERROR_DECODE` no primeiro pacote de áudio do fMP4. Ao usar uma URL por conversão no Electron, duas execuções consecutivas voltaram a tocar com imagem e áudio, incluindo saltos a 17 e 5 s. A regressão em `cinemaSeek.spec.ts` reabre antes de haver progresso salvo e confere as duas trilhas. Ver HUB-15.

## Rádio vazia ao publicar apenas a lista geral

Em 2026-12-20, o Safari do iPhone XS mostrou Rádio vazia com um MP3 e
um canal esportivo no catálogo sem índice. Sem perfil específico, a categoria
não aparecia no menu do servidor e a consulta direta devolvia os dois itens.
O ChannelStore agora separa as estações pelo mesmo classificador dos cards.
O teste `test_legacy_radio_is_available_without_a_radio_profile` falhou com o
canal extra antes do ajuste e passou depois. A estação tocou no aparelho.

## Pacote nativo do Arch 1.26.0 não instala com dependências

- Em 2026-12-21, no contêiner Arch atualizado, `pacman -U` falhou ao resolver
  `http-parser` da lista padrão do electron-builder. O ensaio com `-Udd`
  havia ignorado a falha. O pacote do AUR não usa essa lista.
- A lista explícita em `apps/hub/package.json` passou na instalação e no
  teste do backend via Xvfb. O job de metadados do Arch agora instala o
  pacote gerado antes de publicar. A versão já publicada permanece inalterada.

## Teste de JSON colorido dependia do terminal do runner

- Em 2026-12-21, com Python 3.11 e `TERM=dumb`, o teste de `iptv_ops.print_json`
  esperava ANSI mesmo sem suporte do terminal. Remover apenas `NO_COLOR` não
  resolveu. O JSON em pipe continuava válido.
- O teste agora configura um terminal compatível e cria um console Rich
  independente. Os 17 testes de `test_ops_utilities.py` passaram com
  `TERM=dumb NO_COLOR=1`. A saída de produção não mudou.

## Catálogo misto convertido em canal único e duplicata válida perdida

Em 2026-12-23, no Linux, reproduzimos dois defeitos no pipeline com
fixtures sintéticas. Em `_looks_like_hls_manifest`, uma diretiva HLS isolada
bastava para substituir todos os canais pela URL da lista. O detector agora
reconhece as durações negativas e os atributos de canal de IPTV. Em
`merge_playlists`, a cópia com mais metadados podia vencer e ser descartada
no normalize por um filtro de origem. O desempate e a reconstrução pelo
catálogo agora priorizam a origem que passa pelos filtros.

Os testes em `test_mixed_hls_source.py` e `test_source_recovery.py` cobrem
os dois defeitos, além da perda de sinais de edição em identificadores
numerados e bandeiras. Os casos novos falharam antes das correções.
O detector lê uma amostra limitada e os metadados de país não comprovam
o idioma do sinal.

### 2026-12-23 — COV-13 — interrupção, imagens, escopo e publicação

- Uma resposta interrompida reiniciava a transferência e uma página HTML
  podia substituir a lista útil. Em `test_fetch_interruption.py`, o servidor
  sintético permite retomar apenas com ETag forte e intervalo consistente.
  No caso medido, a retomada poupou 131.072 bytes.
- Uma leitura curta gravava só parte do logo. Os casos de 64 e 9 bytes em
  `test_logo_efficiency.py` falharam na base. A leitura agora respeita o
  limite mesmo quando a imagem chega em fragmentos.
- A normalização retirava grupos brasileiros de programação contínua.
  `test_brazilian_catalogue_groups_preserve_local_programming_only` preservava
  uma de três entradas esperadas. Grupos conhecidos do acervo em português
  podem herdar BR sem estender a regra às redes esportivas compartilhadas.
- O crescimento do total escondia variantes ausentes. Em
  `test_positive_guard.py`, a troca de uma de duas URLs por duas novas
  agora retém a publicação com limite de 10%. O alerta só apresenta contagens.

Em 2026-12-23, `test_reimported_sports_titles_keep_edition_without_guessing`
reproduziu zero de três canais brasileiros esperados. O marcador de
categoria desaparecia na conversão para ASCII antes da separação do título.
A normalização agora remove apenas o sufixo esportivo conhecido antes da
conversão, mantendo os sinais de edição e rejeitando homônimos.

### 2026-12-23 — COV-05 — socket aberto após timeout no teste HTTP

O timeout de uma requisição gerou um ResourceWarning no teste seguinte.
Em `test_request_closes_connection_on_timeout`, o método close não era
chamado. O cliente de teste agora fecha a conexão inclusive em exceções,
sem ocultar o timeout ou alterar a duração permitida.

### 2026-12-23 — COV-13 — edições sem país na reimportação

Uma transmissão sem país ficava de fora mesmo com curadoria específica.
A correção por nome afetaria homônimos. No teste
`test_variant_curated_by_url_and_title_cannot_leak_to_another_edition`,
apenas uma de três URLs esperadas passava antes do ajuste. A chave por
endereço e título recupera as outras duas sem prevalecer sobre um país
explícito. Um título novo exige nova verificação.

### 2026-12-23 — COV-13 — lugar no título de filme confundido com edição

Um nome geográfico no título eliminava versões dubladas e legendadas
mesmo com curadoria por variante. Antes da correção, nenhuma das duas
entradas esperadas passava em `test_reviewed_film_place_is_not_the_broadcast_country`.
A exceção exige revisão brasileira exata, grupo de filmes, marcador de
versão e ausência de sinais conflitantes. Canais não herdam essa exceção.

### 2026-12-23 — COV-13 e COV-17 — UFs confundidas com países e cards nacionais

O teste `test_reviewed_states_do_not_override_other_countries` retornava
zero das quatro variantes esperadas antes da correção. A sigla estadual
de uma edição brasileira revisada agora é preservada em `tvg-state`.
Uma declaração estrangeira continua impedindo a recuperação.

Em `test_state_cards_keep_only_same_state_playback_variants`, a remoção
de siglas pelo agrupador unia estados distintos. O índice gravado e
reaberto mantém seis cards para cinco UFs e a edição nacional. A mesma
UF grafada no título ou nos metadados reúne as qualidades no mesmo card.

### 2026-12-23 — COV-17 — edição esportiva confirmada fora da seleção dos EUA

O teste `test_reviewed_sports_survive_scope_and_us_view` manteve uma de seis
variantes na primeira reprodução. A seleção de redes não reconhecia todos
os nomes revisados e o índice precisava classificar o gênero como esporte.
O caso final cobre sete entradas válidas da normalização à consulta do
índice, com controles para homônimo, outro país, edição latina e país ausente.

### 2026-12-23 — COV-13 — rotação de listas, prova de mídia e publicação

Em Linux, o daily perdia variantes quando a lista trocava de conteúdo.
Os testes em `test_rotating_daily.py` cobrem a reapresentação temporária
à validação, o vencimento e o conflito de país. O filtro territorial
agora registra a evidência desta execução. `test_publish_scope.py` exige
também a revisão da edição anterior e mantém protegidas as perdas reais.

Em `validate_stream`, o FFmpeg podia encerrar com sucesso sem entregar
mídia suficiente e o detalhe com URL perdia a classe do erro. A reprodução
inicial em `test_active_media_proof.py` falhou em 17 casos. O teste com
WAV local confirma a rejeição de EOF precoce. A espera seletiva cobre
hosts com timeouts sem amostras suficientes para estimar o percentil.
`test_daily_network.py` verifica a interrupção por falha geral da saída
antes de registrar um lote de negativos.

### COV-13 • Declaração de filme em tvg-type

O classificador ignorava a declaração explícita de filme quando o caminho
não tinha extensão de vídeo. Sete falhas iniciais em test_vod_declared.py.
A leitura opcional aceita a declaração e conserva casos conflitantes.
Validar primeiro no catálogo VOD e confirmar o destino antes da migração.

## A amostragem VOD falhava depois de dois sucessos

- Em 2026-12-23, no Linux, o teste sintético `test_sampling_publish` reproduziu
  um `KeyError` antes da publicação em uma lista com mais de duas URLs.
- A contagem consultava também as reservas que não precisaram de teste.
  A correção conta só aprovações individuais. O teste confere o relatório
  e a coluna de validação no SQLite. A disponibilidade dos demais itens
  é inferida e não garante reprodução individual.

## Python 3.15 acusa conexão SQLite aberta ao encerrar o teste VOD

- Em 2026-12-23, no Linux com Python 3.15.3 e avisos como erros, a versão
  inicial de `test_sampling_publish` reproduziu o aviso da PR #240.
  O contexto da conexão finaliza a transação e deixa o fechamento pendente.
  Com `contextlib.closing`, os cinco testes de amostragem passaram em 3.15.3.

## Canal HLS encerrado pela origem não voltava sozinho

- Onde: `apps/hub/src/renderer/src/components/VideoPlayer.tsx` (`markReady` e os
  caminhos `try*`) e `PlaybackController.kt` (`reopenEndedLiveTs`).
- Ambiente: caixa MXQ Pro (Android 7.1.2, app 1.27.0) em uso real, Chromium e
  Safari do iOS 27.2 contra origem sintética.
- Esperado: o canal volta quando a transmissão recomeça. Observado: o Android
  ficava em `STATE_ENDED` no último quadro. O Hub repetia os últimos segundos da
  lista encerrada, descia para o FFmpeg e não voltava em 40 s.
- Causa confirmada: a reabertura só cobria MPEG-TS no Android. No Hub, a lista
  com `#EXT-X-ENDLIST` era tocada de novo e contava como queda instável.
- Correção (2026-12-25): `LiveRecovery.kt` e `lib/liveRecovery.ts`. Regressão em
  `LiveRecoveryTest`, `LiveRecoveryDeviceTest`, `liveRecovery.test.ts`,
  `VideoPlayer.test.tsx` e `e2e/liveRecovery.spec.ts`.
- Limites que continuam: DASH conferido só com dublê do `dash.js`.

## FFmpeg pedia a lista HLS sem pausa à origem

- Onde: `_start_transcode_session` em `src/control_room_server.py` e
  `createHlsTranscodeResponse` em `apps/hub/src/main/index.ts`.
- Ambiente: FFmpeg 7.1.6 (imagem Docker) com resposta encerrada pela conexão e
  9.1 (desktop) também com `Transfer-Encoding: chunked`.
- Esperado: um pedido por lista. Observado: cerca de 14 mil pedidos em 6 s, sem
  abrir o vídeo, com risco de a origem bloquear o endereço.
- Causa confirmada: com `-reconnect_streamed 1`, o fim de uma lista sem
  `Content-Length` parece queda, e a reabertura com sucesso não tem espera.
- Correção (2026-12-25): a opção ficou só para MPEG-TS. Regressão em
  `test_live_transcode_reconnects_without_looping_hls_segments`.

## O fallback do desktop escolhia uma qualidade menor em alguns masters HLS

- Onde: `apps/hub/src/main/iptvProtocol.ts` (antes em `index.ts`), na escolha
  da variante de maior banda.
- Ambiente: Hub Electron, todas as plataformas; achado em 2026-12-26 pelos
  testes da COV-08.
- Esperado: o conversor receber a variante de maior `BANDWIDTH`. Observado:
  com `BANDWIDTH` como primeiro atributo do `#EXT-X-STREAM-INF`, a banda era
  lida como ausente, e a escolha dependia da ordem do manifesto.
- Causa confirmada: a expressão exigia início de linha ou vírgula antes do
  nome, e o primeiro atributo vem depois de dois-pontos.
- Correção (2026-12-26): a expressão aceita o prefixo `#EXT-X-STREAM-INF:`. O
  teste `escolhe a maior banda mesmo quando BANDWIDTH é o primeiro atributo do
  master` falha sem ela. `AVERAGE-BANDWIDTH` continua fora da conta.
- Limites: a PWA não passa por esse caminho.

## O player dizia "Ao vivo" com a tela ainda preta

- Onde: `apps/hub/src/renderer/src/components/VideoPlayer.tsx`.
- Ambiente: PWA no Safari do iOS 27.2 (simulador), HLS nativo; achado em
  2026-12-26 na conferência da HUB-01. O caminho é comum aos outros motores.
- Esperado: "Abrindo stream" até o vídeo andar. Observado: selo "Ao vivo" e
  tela preta por três segundos ou mais, com `currentTime` parado em zero.
- Causa confirmada: o evento `play`, que chega no pedido e não na reprodução,
  marcava o player no ar; o `loadeddata` fazia o mesmo com o primeiro quadro
  parado, e nenhuma espera por dados aparecia na tela.
- Correção (2026-12-26): o `play` não muda mais o estado, e `waiting` e
  `playing` controlam um aviso de carregamento no vídeo e no selo. O teste
  `só diz "Ao vivo" quando o vídeo anda, não no primeiro quadro nem no play`
  falha sem ela.

## O app Android aceitava um catálogo v2 vazio

- Onde: `PublishedCatalogClient.kt`, na leitura do manifesto v2.
- Ambiente: todos os aparelhos; achado em 2026-12-26 pelos testes da COV-09.
- Esperado: um catálogo sem canais ser recusado, com o anterior na tela.
  Observado: o vazio passava por válido e substituía o catálogo gravado.
- Causa confirmada: só a quantidade de chunks era conferida, não a de canais.
- Correção (2026-12-26): manifesto sem canais ou grupos vira falha do servidor.
  O teste `emptyV2CannotReplaceCurrentCatalog` falha sem ela.

## O registro de diagnóstico do Android guardava credencial dentro da URL

- Onde: `DiagnosticsLogger.kt`, na função `redact`.
- Ambiente: todos os aparelhos; achado em 2026-12-26 pelos testes da COV-09.
- Esperado: nenhuma credencial no arquivo que a pessoa pode compartilhar.
  Observado: só `token=`, `password=`, `key=`, `secret=` e `Authorization`
  eram mascarados; usuário e senha no caminho ou antes do `@` ficavam.
- Correção (2026-12-26): o endereço inteiro vira `[URL]`. O arquivo já gravado
  no aparelho só perde as linhas antigas na rotação.

## A verificação do full quebrava sem o ponteiro do snapshot

- Onde: `tools/ci/validate_full_run.py`, em `audit_published_snapshot`.
- Ambiente: máquina de cálculo; achado em 2026-12-26 pelos testes da COV-06.
- Esperado: JSON com a falha e exit 2. Observado: exceção sem `current.json`,
  até quando o run vinha por `--run-id` e o ponteiro nem era necessário.
- Correção (2026-12-26): o identificador explícito dispensa o ponteiro, e a
  falta dele vira falha descrita. Teste em `tests/test_tools_operations.py`.

## Um contexto atrasado trocava o último run da aba Operações

- Onde: `tools/ci/run_state.py`, em `record_connection`.
- Ambiente: máquina de cálculo; achado em 2026-12-26 pelos testes da COV-06.
- Esperado: a aba mostrar o run mais novo de cada tipo. Observado: gravar a
  rede de um run antigo mudava `updated_at` e reescrevia o ponteiro.
- Correção (2026-12-26): o ponteiro só muda se já for daquele run.

## A fila do Telegram deixava a conexão aberta em resposta de erro

- Onde: `tools/ci/telegram_outbox.py`, no tratamento de `HTTPError`.
- Ambiente: Python 3.13 ou mais novo com `-W error`; achado em 2026-12-26.
- Esperado: conexão fechada em todo caminho. Observado: o corpo do erro era
  lido e a conexão ficava para o coletor de lixo.
- Correção (2026-12-26): o erro é usado como contexto e fecha ao sair.

## Um addon com redirecionamento malformado respondia HTTP 500

- Onde: `src/addon_fetch.py`, em `_get`.
- Ambiente: Control Room; achado em 2026-12-26 pelos testes da ADD-14.
- Esperado: recusa com 400, como nos outros endereços bloqueados. Observado:
  `urljoin` levantava `ValueError` antes da conferência do destino.
- Correção (2026-12-26): o erro vira recusa. Duas regressões em
  `tests/test_addon_defenses.py` falham sem ela.

## Host morto grande nunca entrava no bloqueio automático

- Onde: `src/iptv_pipeline.py`, em `suggest_blocked_hosts`.
- Ambiente: máquina de cálculo; achado em 2026-12-26 numa validação completa
  recusada com 25,6% de falhas transitórias (limite: 20%).
- Esperado: bloquear host sem nenhum canal válido em três runs. Observado: o
  critério pedia 100 canais testados, e o circuito corta o host morto depois
  de cerca de 14. Dois hosts (920 e 413 canais) escapavam sempre e somavam 8,5
  pontos percentuais de "transitórias" em cada validação completa.
- Correção (2026-12-26): o canal pulado pelo circuito conta para o tamanho do
  host, e a prova continua sendo falha testada em cada run. Regressões em
  `tests/test_ops_hardening.py`.

## A reamostra do cache conferia sempre os mesmos canais

- Onde: `src/iptv_pipeline.py`, em `validate_playlist`.
- Ambiente: máquina de cálculo; achado em 2026-12-26 ao comparar a validação
  completa com os dailies.
- Esperado: a amostra diária de 5% descobrir o host que caiu. Observado: o
  sorteio dependia só da URL. Os sorteados que morriam saíam do cache e os
  outros nunca eram conferidos: 267 canais de um host ficaram no ar até o
  prazo de 7 dias, com 0 de 130 aprovados nos testes frescos do mesmo host.
- Correção (2026-12-26): a janela do sorteio anda a cada dia, e a amostra
  pequena toda reprovada usa as falhas frescas do host para encurtar o cache.
  Regressões em `tests/test_cache_host_decay.py`.

## Na TV, o título da fileira sumia e o cartão focado encostava no trilho

- Onde: `apps/android`, fileiras de "Ao vivo" e do início, na caixa de
  referência; achado em 2026-12-26 na medição da ATV-17.
- Esperado: título visível e a folga lateral de volta no primeiro cartão.
  Observado: a rolagem do foco parava quando o cartão cabia na tela. O título
  ficava acima da borda e o cartão, colado ao trilho.
- Causa: o Compose só usa a rolagem de TV em aparelho que declara `leanback`.
  A caixa não declara, e o emulador de TV, que declara, não mostrava o defeito.
- Correção (2026-12-26): `TvFocusMargin` deixa folga antes e depois do item em
  qualquer TV. Regressão em `TvFocusTest`, com a rolagem da caixa simulada, e em
  `FocusScrollTest`.

## A bancada não achava o resultado do vídeo na caixa

- Onde: `tools/android_bench.sh --play` e `BenchActivity`; achado em 2026-12-26.
- Esperado: `bench.json` com o tempo do primeiro quadro. Observado: "sem
  primeiro quadro", com o vídeo tocando.
- Causa: a ROM guarda só avisos e erros (`persist.log.tag=W`) e a atividade
  gravava informação. A bancada também exigia AOT do APK de teste, que a caixa
  de 1 GB não termina de compilar em 20 minutos, e recusava o pacote `.debug`
  porque o `dumpsys` quebra a linha do estado.
- Correção (2026-12-26): resultado gravado como aviso; com `--play` a falta de
  AOT vira aviso; linhas do `dumpsys` juntadas. Regressões em
  `tests/test_android_bench.py`.

## Na TV, o foco sumia quando o item focado saía da tela

- Onde: `apps/android`, telas Conexões e Hub remoto; achado em 2026-12-27.
- Esperado: o controle continua navegando. Observado: ao sair do servidor, o
  botão focado deixava de existir e nenhuma tecla movia o foco.
- Causa: a armadilha de foco da tela também recebia foco e não tinha para quem
  devolvê-lo.
- Correção (2026-12-27, PR #262): `FocusTrap` deixou de receber foco e
  `recoversFocus` leva o foco a um item vivo. Regressões em `TvFocusTest`:
  `leavingTheServerKeepsFocusWhenItsButtonDisappears` e
  `trappedScreenRecoversFocusWhenTheFocusedItemDisappears`.

## Na TV, os campos de Addons prendiam o direcional

- Onde: `apps/android`, `ui/AddonsScreen.kt`; achado em 2026-12-27.
- Esperado: o direcional passa pelos campos e o OK abre o teclado do app.
  Observado: o campo de texto segurava as setas, e o vizinho de baixo era
  escolhido pela distância entre centros, não pela ordem da tela.
- Correção (2026-12-27, PR #262): `AddonField` usa o campo de TV e os vizinhos
  são ligados à mão. Regressão em
  `addonFieldsLetDpadPassAndOpenTheAppKeyboard`.

## O fuzz da configuração não conhecia as listas novas

- Onde: `tools/fuzz/fuzz_config.py`; achado no CI do PR #262 em 2026-12-27.
- Esperado: entrada aleatória de qualquer lista passa pelo analisador.
  Observado: `KeyError: 'logo_aliases'`. O defeito era do teste, não do produto.
- Correção (2026-12-27): campos de todas as listas no alvo. Regressão em
  `tests/test_fuzz_regressions.py::test_config_harness_knows_every_list`.

## Envio de lista cortado no meio era aceito

- Onde: `src/control_room_server.py`, `_addon_list_upload`; achado pela COV-04
  em 2026-12-27.
- Esperado: corpo menor que o `Content-Length` é recusado. Observado: como o
  começo de um M3U já é um M3U válido, a conexão que caía no meio instalava uma
  lista com parte dos canais e respondia 200.
- Correção (2026-12-27): o servidor confere se recebeu todos os bytes e
  responde 400 sem instalar nada. Regressão em
  `tests/test_addon_lists.py::test_truncated_upload_leaves_no_list`.

## Fechar a aba com o vídeo aberto atrasava o relato da sessão

- Onde: `VideoPlayer.tsx` e `lib/playbackReport.ts`; achado pela COV-12 em
  2026-12-27, antes de o evento `ended` ser publicado.
- Esperado: fechar a aba entrega ao servidor a abertura e o fim da sessão.
  Observado: o fim ficava na fila do navegador até a próxima visita. O player
  contava com um ouvinte de captura do `pagehide` para rodar antes do envio, e o
  Chromium chama os ouvintes de `window` na ordem de registro.
- Correção (2026-12-27): `beforePageHide`; o próprio envio chama antes quem ainda
  tem o que relatar. Regressão em `apps/hub/e2e/consumption.spec.ts` e em
  `playbackReport.test.ts`, que falham com a ordem antiga.

## O Hub tocava sempre a primeira faixa de áudio

- Onde: `VideoPlayer.tsx`, `/stream-transcode` em `src/control_room_server.py` e
  o conversor de `apps/hub/src/main/iptvProtocol.ts` (`-map 0:a:0?`).
- Ambiente: Hub no navegador e no Electron. O Android já tinha a escolha.
- Esperado: trocar entre dublado e original. Observado: nenhum controle, e a
  segunda faixa de um MKV convertido não era alcançável de forma nenhuma.
- Causa confirmada: o conversor fixava a faixa 0 e o player não lia as listas do
  `hls.js`, do `dash.js` nem de `video.audioTracks`.
- Correção (2026-12-27): menu de faixas, `audio=N` e a lista em `metadata=1`.
  Regressão em `apps/hub/e2e/tracks.spec.ts`, que mede a frequência do som que
  sai do player antes e depois da troca.
- Limites: MPEG-TS contínuo com duas faixas segue na primeira, e o Safari
  físico não foi testado.

## Host sem alterações na UI avisava falha em todo batimento

- Onde: `tools/ci/publish_to_host.sh`.
- Esperado: silêncio quando não há mudança a trazer. Observado: "mudanças de
  configuração do host indisponíveis" a cada ciclo, o que esconderia uma falha
  real.
- Causa confirmada: `config-changes/pending` só nascia na primeira alteração, e
  `--ignore-missing-args` não cobre pasta ausente com barra final.
- Correção (2026-12-27): o batimento cria a pasta. Regressão em
  `tests/test_config_sync.py`.

## Canal em MPEG-2 tocava só o som, e canal com áudio LATM ficava mudo

- Onde: `VideoPlayer.tsx`, `tryHls`; achado pela COV-12 em 2026-12-27.
- Ambiente: Hub no navegador e no Electron, HLS com segmentos MPEG-TS.
- Esperado: faixa que o navegador não decodifica passa à conversão. Observado:
  o canal era dado como no ar sem imagem (MPEG-1, MPEG-2, MPEG-4 parte 2, VC-1)
  ou sem som (LATM, DTS, AC-3 sem decoder).
- Causa confirmada: o `hls.js` 1.7.5 pula sem erro o tipo de fluxo que não
  conhece, e `BUFFER_CODECS` só lista as faixas que ele leu.
- Correção (2026-12-27): `hlsJsDropsTrack` lê a PMT do primeiro segmento.
  Regressão em `apps/hub/e2e/playbackFallbacks.spec.ts` (`Lista Antiga`,
  `Lista Muda`) e em `hlsCodecs.test.ts`.

## Origem lenta era copiada sem conferir o codec

- Onde: `src/control_room_server.py`, `/stream-transcode`; achado pela COV-12 em
  2026-12-27.
- Esperado: canal em MPEG-2 convertido para H.264. Observado: se a origem
  passava dos 12 s da sondagem, o codec ficava desconhecido, o vídeo era copiado
  e a tela ficava preta.
- Correção (2026-12-27): o primeiro segmento copiado às cegas é conferido em
  disco e a sessão recomeça com a conversão certa. Regressão em
  `tests/test_control_room_transcode.py` e no caso `Fonte Lenta` do
  `playbackFallbacks.spec.ts`.

## O Electron copiava vídeo que o Chromium não decodifica

- Onde: `apps/hub/src/main/damagedVideo.ts`, `needsVideoReencode`; achado pela
  COV-12 em 2026-12-27.
- Esperado: último recurso do desktop entrega vídeo legível. Observado: só o
  HEVC era recodificado; o MPEG-2 ia copiado para o MP4 e não abria.
- Correção (2026-12-27): só H.264, VP9 e AV1 são copiados. Regressão em
  `damagedVideo.test.ts` e no caso do Electron do `playbackFallbacks.spec.ts`.

## A conversão martelava o painel que responde com um clipe curto

- Onde: `src/control_room_server.py` e `apps/hub/src/main/iptvProtocol.ts`;
  achado pela COV-12 em 2026-12-27.
- Esperado: reabertura com intervalo. Observado: 2.387 pedidos em 10 s para um
  clipe de 10 s, o que pode fazer o provedor bloquear a conta.
- Causa confirmada: `reconnect_at_eof` do FFmpeg reabre sem pausa.
- Correção (2026-12-27): `-readrate 4`, com 5 pedidos no mesmo ensaio. Regressão
  em `tests/test_control_room_transcode.py` e `src/main/index.test.ts`.
- Limite: o FFmpeg 4.4 (Ubuntu 22.04) não tem a opção e segue como antes.

## Atualizar o app instalado não trazia listas de configuração novas

- Onde: `apps/hub/src/main/pythonBackend.ts`, `prepareBackendWorkspace`; achado
  pela COV-14 em 2026-12-27.
- Ambiente: Hub empacotado para Linux, com pasta de trabalho de versão anterior.
- Esperado: a versão nova traz os arquivos que ela criou em `config/`.
  Observado: `config/` só era copiada quando a pasta não existia, então
  `logo_aliases.txt` e os próximos nunca chegavam a quem atualiza.
- Correção (2026-12-27): só o arquivo que falta é copiado. Regressão em
  `apps/hub/e2e/packagedElectron.spec.ts` e `src/main/index.test.ts`.

## O pacote do Hub levava o código-fonte e podia levar configuração local

- Onde: `build` do `apps/hub/package.json`; achado pela COV-14 em 2026-12-27.
- Esperado: só o app compilado. Observado: sem `files`, o `app.asar` da 1.27.1
  tinha 213 MB, com `src/`, testes e `node_modules` já embutido pelo Vite. O
  pacote montado numa máquina de desenvolvimento também levava
  `config/gui_settings.json` e as listas `*.local.*`, que o Git ignora. A release
  sai de um checkout limpo e não tinha esses arquivos (conferido no zip).
- Correção (2026-12-27): `files` com `out/` e as licenças, e filtro em `config/`.
  Regressão em `packagedElectron.spec.ts`.

## O "voltar" do celular não fechava o player do Hub

- Onde: `apps/hub/src/renderer/src/App.tsx`; achado pela COV-14 (fluxo 6 do
  roteiro) em 2026-12-27.
- Ambiente: Hub no navegador ou instalado como PWA.
- Esperado: com o player, a busca ou uma ficha aberta, voltar fecha a camada e
  deixa a lista onde estava. Observado: a página de baixo mudava com o player
  ainda na tela, e com uma página só no histórico o app fechava.
- Correção (2026-12-27): `useBackToClose` dá uma entrada do histórico a cada
  camada. Regressão em `useBackToClose.test.tsx` e
  `apps/hub/e2e/backToList.spec.ts`.

## O filme recomeçava do zero ao ir para o Cast ou voltar dele

- Onde: `apps/android/app/src/main/java/com/streamworks/android/player/PlaybackController.kt`,
  em `switchTo`; achado pela COV-09 em 2026-12-27.
- Ambiente: teste JVM com dois ExoPlayer reais e mídia local. Não foi conferido
  com um receptor Cast.
- Esperado: o player que assume continua do ponto em que o outro parou.
  Observado: ele começava do início.
- Causa confirmada: o salto só era pedido se o destino já aceitasse saltos
  (`COMMAND_SEEK_IN_CURRENT_MEDIA_ITEM`), e um player que acabou de receber o
  item ainda não aceita.
- Correção (2026-12-27): o ponto vai junto do item, em `setMediaItem` e
  `setMediaSource`. Regressão em `PlaybackControllerPlaybackTest`,
  `changingThePlayerKeepsTheItemThePointAndThePause`.
- Limite: canal ao vivo não leva ponto e entra na borda do ao vivo.

## No celular, a categoria aberta era uma fileira só

- Onde: `apps/android/app/src/main/java/com/streamworks/android/ui/Interactions.kt`,
  em `resolveDeviceProfile`; achado pela COV-14 em 2026-12-27.
- Ambiente: emulador API 37, 411 dp de largura, e teste JVM.
- Esperado: a categoria aberta mostra os canais numa lista que desce. Observado:
  uma fileira horizontal com todos eles e o resto da tela vazio. Sem emissora
  reconhecida, o título da fileira era "Outros".
- Causa confirmada: abaixo de 600 dp a grade tinha uma coluna, e com uma coluna
  a tela usa a fileira.
- Correção (2026-12-27): duas colunas no celular em pé, cartão na largura da
  célula, e o nome da categoria no lugar de "Outros" quando não há outra seção.
  Regressão em `TouchNavigationTest`, `phoneCategoryIsATwoColumnGrid`, e em
  `CatalogResultsTest`, `categoryWithoutKnownBrandHasNoOthersSection`.

## O teclado da busca cobria a ficha do canal

- Onde: `apps/android/app/src/main/java/com/streamworks/android/ui/Screens.kt`,
  em `StreamworksRoot`; achado pela COV-14 em 2026-12-27.
- Ambiente: emulador de celular API 37, com o teclado do sistema.
- Esperado: abrir um resultado recolhe o teclado. Observado: ele continuava por
  cima da metade de baixo da ficha, e "buscar" no teclado também não o recolhia.
- Causa confirmada: o campo da busca seguia com o foco na tela de baixo.
- Correção (2026-12-27): a ficha, o player e o "buscar" tiram o foco do campo.
  A TV fica de fora, porque lá o texto vem do teclado do app. Regressão em
  `TouchNavigationTest`, `searchFieldLosesFocusWhenSubmittedOrCovered`.

## O app instalado não tinha como montar o Cinema

- Onde: `apps/hub/src/renderer/src/components/CinemaPanel.tsx` e
  `PipelinePanel.tsx`; achado pela COV-14 em 2026-12-27.
- Ambiente: pacote Linux do Electron, pasta pessoal vazia, backend embutido.
- Esperado: depois da coleta, a pessoa chega aos filmes pela tela. Observado: o
  Cinema vazio dizia que o conteúdo apareceria sozinho e sugeria
  `streamworks vod`, comando que o pacote não instala.
- Causa confirmada: a etapa de VOD não tinha rota no servidor nem botão no Hub;
  só o CLI e o job semanal do Docker a rodavam.
- Correção (2026-12-27): rota `/api/validate-vod`, etapa "Filmes e séries" em
  Operações e link para ela no Cinema vazio. Regressão em
  `packagedElectron.spec.ts`, no teste do filme coletado pela tela, e em
  `PipelinePanel.test.tsx` e `CinemaPanel.test.tsx`.

## O servidor que só publica aceitava rodar o pipeline

- Onde: `src/control_room_server.py`, em `_start_pipeline_cmd`; achado ao
  revisar a etapa de VOD no Hub, em 2026-12-27.
- Ambiente: servidor com a marca `publish-target` (AUD-42).
- Esperado: o Hub explica onde rodar a etapa. Observado: o servidor a iniciava,
  o resultado sumia na publicação seguinte, e a máquina não tem memória para o
  pipeline.
- Causa confirmada: só a ativação de run conferia `publish_only_host`.
- Correção (2026-12-27): validar e as etapas do pipeline são recusados com a
  explicação. Regressão em `test_run_history_publish_target.py`,
  `test_pipeline_job_on_publish_target_is_refused`.

## O proxy estragava a chave de canais HLS protegidos

- Onde: `src/control_room_server.py`, em `hls_proxy_response`; achado ao medir a
  AUD-17, em 2026-12-27.
- Ambiente: PWA no Chrome, canais reais em HLS com AES-128.
- Esperado: o canal toca pelo proxy. Observado: o player baixava segmentos sem
  mostrar imagem e, depois de 8 s, caía na conversão por FFmpeg no servidor.
- Causa confirmada: a origem entrega a chave de 16 bytes como
  `application/vnd.apple.mpegurl`. O proxy confiava no rótulo e reescrevia os
  bytes como texto. Na amostra, 7 de 154 canais HLS rotulam a chave assim.
- Correção (2026-12-27): o proxy só reescreve corpo que começa com `#EXTM3U`; o
  resto passa intacto. Regressão em `test_hls_body_hint.py`,
  `test_proxy_only_rewrites_real_manifests`.
- O app para Linux já conferia os primeiros bytes. O Android toca direto da
  origem.

## Fechar o servidor deixava a conversão rodando sozinha

- Onde: `src/control_room_server.py`, no encerramento de `main`; achado ao medir
  a AUD-17, em 2026-12-27.
- Ambiente: servidor fora do Docker (`streamworks web` e o app para Linux).
- Esperado: fechar o servidor encerra tudo. Observado: catorze FFmpeg vivos até
  25 min depois, perto de um núcleo cada, com a carga da máquina em 96.
- Causa confirmada: cada FFmpeg tem grupo de processos próprio, e o encerramento
  só parava o job do pipeline.
- Correção (2026-12-27): `_stop_transcode_sessions` encerra as conversões antes
  do job. Regressão em `test_coverage_transcode.py`,
  `test_server_shutdown_stops_the_conversion_that_is_still_running`.
- Limite: se o servidor for morto com `SIGKILL`, a conversão continua.

## Fileira do Ao vivo reabria deslocada na TV

- Onde: `CardRow`, em `apps/android/app/src/main/java/com/streamworks/android/ui/Interactions.kt`;
  visto na caixa em 2026-12-28, ao refazer as capturas do site.
- Ambiente: Android TV 7.1, catálogo de demonstração, guia com programas de uma
  hora.
- Esperado: ao voltar para Ao vivo, "Esportes a seguir" começa no primeiro
  canal. Observado: depois de a ordem mudar, a fileira abre rolada até o fim.
- Causa confirmada: a posição segue a chave do primeiro item visível.
- Correção (2026-12-28): `KeepRowAtStart` pede o começo da fileira quando ela
  já estava lá e o foco está fora. Regressão em `RowStartTest.kt`,
  `rowAtTheStartStaysAtTheStart`; conferido na caixa em 2026-12-28, com a
  ordem mudando com o app aberto
  ([ATV-26](../android/ATV-26-row-offset-after-reorder.md)).

## Aparelho atrasado apagava os favoritos feitos nos outros

- Onde: `save`, em `src/hub_preferences.py`; achado na revisão do PR #329, em
  2026-12-28. O defeito é anterior a ele.
- Ambiente: dois ou mais aparelhos no mesmo servidor.
- Esperado: abrir um canal num aparelho atrasado só mexe nos recentes. Observado:
  o documento dele, com marca mais nova, trocava a lista de favoritos inteira, e
  os feitos nos outros sumiam.
- Causa confirmada: favoritos, recentes e navegação têm uma marca só, a do
  documento.
- Correção (2026-12-28, PR #329): `/api/preferences` devolve `revision`, o Hub a
  envia de volta, e o servidor não troca nada se a lista mudou depois. Regressão
  em `test_watch_progress.py`,
  `test_late_device_does_not_replace_favorites_it_never_read`, e em
  `useLibrary.test.tsx`.
- Limite: o app Android 1.28 e o Hub anterior não mandam a revisão e seguem a
  regra antiga. Cenário: favorite um canal no Hub; no celular, sem sincronizar
  antes, abra outro canal; o envio do celular retira o favorito. Proposta: o app
  guardar a `revision` da última leitura, enviá-la e juntar as listas quando a
  resposta vier com `saved: false`, como `rebaseFavorites` no Hub.
- Correção no Android (2026-12-29): `UserPrefs.mergeRemote` junta as listas e o
  envio leva a `revision` lida. Regressões em `CatalogViewModelTest`,
  `aLateDeviceKeepsTheFavoritesMadeElsewhere` e
  `aListChangedDuringTheSendIsJoinedAndSentAgain`, e em `UserPrefsTest`. O app
  até a 1.28.0 segue a regra antiga.

## Recentes ainda sincronizam a URL de filme e de addon

- Onde: `history` de `/api/preferences`, gravado por `pushHistory` em
  `apps/hub/src/renderer/src/lib/library.ts` e pelo app Android; achado na revisão
  do PR #329, em 2026-12-28.
- Esperado: o documento guarda só o que identifica o título. Observado: o item
  leva a URL e os cabeçalhos do stream, que podem conter credencial.
- Causa confirmada: `decodeChannel`, em `PreferencesSync.kt`, descarta canal com
  `url` vazia. Se o Hub parasse de mandá-la, o app 1.28 leria a lista sem esses
  itens e, no envio seguinte, os apagaria para todos.
- Sem correção. O progresso, a exportação e a "Minha lista" não levam a URL.
- Proposta: o app passar a aceitar item de VOD e de addon sem `url`, buscando as
  fontes pelo id. Depois de essa versão ser a mínima em uso, o Hub deixa de mandar
  a URL e os cabeçalhos.

## O banner do lançador do Android TV não dizia o nome do app

- Onde: `apps/android/app/src/main/res/drawable/tv_banner.xml`; visto no
  lançador do emulador Android TV API 24, em 2026-12-28, com o APK da 1.28.0.
- Esperado: o banner traz o nome do app, porque o lançador da TV não escreve o
  título embaixo dele. Observado: o símbolo e três barras claras.
- Causa confirmada: as barras eram o esboço do texto e ficaram no arquivo.
- Correção (2026-12-28): "StreamWorks" em Space Grotesk Bold, como traçado.
  Sem teste automático: é um desenho fixo, conferido por imagem
  ([ATV-12](../android/ATV-12-distribution-android7.md)).

## Playlist lida pela metade passava sem conferir placa nem trecho

- Onde: `AsyncHttpClient.get_limited`, em `src/iptv_http.py`; achado em
  2026-12-29, ao investigar por que 29 canais publicados mostravam só um aviso.
- Ambiente: preflight HTTP, servidor que manda a playlist HLS em mais de um
  pedaço.
- Esperado: a playlist é lida inteira antes de julgar o canal. Observado: só o
  primeiro pedaço era lido. Parada no cabeçalho, o canal passava sem conferir
  trecho nem placa; parada no meio de um endereço, virava um falso HTTP 404.
- Alcance: 1 de 237 playlists de hosts diferentes chegou em pedaços (35 de 3.175
  bytes na primeira leitura). Não explica os 29 canais: eles vinham de dois
  hosts que faltavam na lista de bloqueio em uso.
- Causa confirmada: `StreamReader.read(n)` devolve o que já chegou, não `n`
  bytes, e o corte só era percebido quando a leitura batia no teto.
- Correção (2026-12-29): `_fill_playlist` lê até o fim ou até o teto; vencido
  1 s, descarta a linha incompleta. Regressão em `tests/test_notice_slates.py`,
  `test_playlist_that_stopped_at_the_header_still_shows_the_slate` e
  `test_segment_address_cut_in_half_is_not_a_false_404`
  ([PIPE-09](../pipeline/PIPE-09-notice-slates.md)).

## Teste do arquivamento de fontes ia à rede e não provava a etiqueta

- Onde: `tests/test_fetch_health.py`, em
  `test_dead_fetch_is_suggested_and_archived_with_the_operator_tag`. Defeito de
  teste, sem impacto no produto.
- Ambiente: Linux, Python 3.11, visto em 2026-12-29 na COV-21.
- Esperado: `suggest_revival` ignora a linha que o operador arquivou. Observado:
  o teste baixava uma URL sintética pela rede, esperava 1 s da nova tentativa e
  nenhuma fonte virava candidata. Ele passava mesmo com a etiqueta ignorada.
- Causa confirmada: `probe_playlist_health` não era substituído, e a falha de
  DNS deixava a lista de candidatas sempre vazia.
- Correção (2026-12-29): a sondagem é sintética e aprova toda fonte, e o teste
  afirma que só a da quarentena comum é candidata. Com a etiqueta ignorada em
  `_iter_quarantined_lines`, o teste novo falha e o antigo passava.

## Senha da fonte aparecia nas Estatísticas e no dashboard

- Onde: `fetch_sources`, em `src/iptv_pipeline.py`; achado em 2026-12-29 pela
  varredura de segredos da CFG-00.
- Ambiente: Linux, Python 3.11 e 3.15.
- Esperado: a senha de `http://usuario:senha@servidor/lista.m3u`, formato
  documentado, fica só no `sources.txt`. Observado: a URL inteira ia para
  `fetch.json`, `fetch.tsv` e `latest.json`, e dali para `/api/stats` e para o
  dashboard que o gateway serve.
- Causa confirmada: o relatório do fetch gravava `spec.url` sem sanear. O
  `catalog.db` já saneava.
- A primeira correção usou `sanitize_url`, que só conhece alguns nomes de
  parâmetro: `?pass=` continuou nos relatórios e na tabela de fontes do
  `catalog.db`. Visto na revisão do PR #347.
- Correção (2026-12-30): `src/public_url.py` mascara `usuario:senha@` e todo valor
  da consulta. O catálogo acrescenta o fingerprint da URL original, reaproveita a
  linha antiga da fonte e mascara as das fontes retiradas. Regressão em
  `test_fetch_reports_and_catalog_never_carry_the_source_credential`
  (`tests/test_http_p2.py`), `tests/test_public_url.py` e
  `tests/test_secret_sweep.py`.
- Completada na segunda revisão, no mesmo dia: `?pass=x@valor` sem barra antes, `;`,
  parâmetro sem valor, aspas no texto livre e `usuario:senha@host/` sem esquema ainda
  passavam. A migração mostrava como nome o segredo de `?segredo`, que a forma antiga
  gravara como `segredo=`. Um `#source-ref=` vindo na URL valia como fingerprint. Os
  casos estão em `tests/test_public_url.py`.
- Limites: relatório antigo continua com a URL até a retenção apagá-lo. Senha no
  caminho (`/usuario/senha/`) não dá para reconhecer e continua no relatório.
  Endereço de stream no `catalog.db` segue com `sanitize_url`: ele já está nas
  playlists, e a forma dele faz parte da identidade da variante entre runs.

## A configuração avançada devolvia o token da playlist remota

- Onde: `_config_payload`, em `src/control_room_server.py`; achado em 2026-12-29
  na CFG-00.
- Esperado: só `/api/playlists` leva o `PLAYLIST_TOKEN`. Observado:
  `GET /api/config/gui_settings` devolvia `remote_playlist.url` com o token no
  caminho, e o proxy com `usuário:senha@`, sem pedir o token de controle.
- Causa confirmada: a rota devolvia o arquivo inteiro.
- Correção (2026-12-29): a leitura mascara a credencial e a gravação a repõe
  quando volta igual. Regressão em
  `test_gui_settings_hides_and_keeps_the_credentials`
  (`tests/test_control_room_config.py`) e `tests/test_secret_sweep.py`.
- Completada em 2026-12-30, na revisão do PR #347: a máscara não entrava em listas,
  e duas gravações ao mesmo tempo repunham a senha antiga por cima da nova. Agora
  ler, repor e gravar é uma operação só, atômica e sob `runtime_config.write_lock`,
  e lista reordenada ou encurtada com `***` é recusada. Regressão em
  `test_gui_settings_refuses_ambiguous_lists` e
  `test_a_slow_save_does_not_bring_the_old_credential_back`.

## O histórico de alterações devolvia a URL inteira da fonte

- Onde: `GET /api/config-items?kind=sources&audit=1`; achado em 2026-12-29 na
  CFG-00.
- Esperado: endereço mascarado, como diz o guia de configuração ao vivo.
  Observado: só a tela mascarava; a resposta da API trazia a URL com a senha.
- Correção (2026-12-29): `config_entities.public_audit` mascara no servidor. O
  registro completo continua em `data/config_audit.jsonl`, como documentado.
  Regressão em `test_lists_http_revision_and_audit`
  (`tests/test_config_entities.py`) e `tests/test_secret_sweep.py`.

## O editor de fontes recebe a senha da fonte sem pedir credencial

- Onde: `GET /api/config/sources` e `GET /api/config-items?kind=sources`, na
  Control Room; achado em 2026-12-29 na CFG-00. As duas rotas não saem pelo
  gateway. EPGs, seeds e fontes do Cinema usam o mesmo código.
- Esperado: nenhum segredo em API. Observado: a URL inteira, com a senha, para
  quem alcança a porta da Control Room na LAN.
- Causa confirmada: o editor mostra e regrava a linha como está no arquivo, e o
  "Desfazer" de uma exclusão recria o item a partir do que a tela recebeu.
- Correção (2026-12-30): as duas rotas devolvem a forma pública. A gravação repõe a
  credencial de um endereço intocado e recusa o que mudou com `***` presente. O
  "Desfazer" manda só a identidade (`action=restore`), e o servidor usa a auditoria.
  Regressão em `test_credentials_never_reach_the_editor_and_survive_it`
  (`tests/test_config_entities.py`),
  `test_sources_text_hides_and_keeps_the_credentials`
  (`tests/test_control_room_config.py`), `ConfigListPanel.test.tsx` e
  `tests/test_secret_sweep.py`.
- Completada na segunda revisão: o "Desfazer" voltava a uma edição anterior à exclusão
  do item, e duas linhas de mesmo nome e endereço público, trocadas de lugar, trocavam
  de credencial. Regressão em `test_undo_stops_at_the_life_of_the_item` e
  `test_repeated_entries_keep_their_own_credential`.
- O `/quarantine apply` do bot respondia com a linha inteira da fonte; passou a usar
  a mesma forma. Regressão em `test_api_send_shell_and_locked_cli_helpers`.

## Credencial separada do nome por um espaço passava pela máscara

- Onde: `public_text`, em `src/public_url.py`; achado em 2026-12-29 na revisão da
  CFG-00, antes do merge.
- Esperado: `***` no lugar do valor. Observado: `Authorization: Bearer x` numa nota,
  ou `senha: x`, saía inteiro em `/api/config-items` e `/api/config/sources`.
- Causa confirmada: o texto era separado por espaços antes de procurar o nome.
- Correção (2026-12-29): nome e valor são lidos juntos, também em `;token=x` no
  caminho da URL. Regressão em `test_text_and_fields`, `test_public_url` e
  `test_no_answer_repeats_the_credential`.
- Limite: credencial solta, sem nome, esquema nem endereço ao lado, não dá para
  reconhecer.

## Salvar o "Timeout da 1ª passagem" derrubava todo run seguinte

- Onde: ajuste `IPTV_ACTIVE_FIRST_PASS_TIMEOUT`, em `src/runtime_settings.py`;
  achado em 2026-12-29 na CFG-00.
- Esperado: o valor vale no próximo run. Observado: `ValueError` ao importar
  `iptv_pipeline`, com qualquer valor salvo, e o daily e a full não rodavam.
- Causa confirmada: o catálogo dizia `float` e gravava `10.0`; o pipeline lê com
  `int()`.
- Correção (2026-12-29): o ajuste é inteiro. `10.0` já salvo vira `10`; valor
  quebrado, como `8.5`, passa a ser ignorado e vale o herdado. Regressão em
  `test_every_accepted_value_starts_the_pipeline` (`tests/test_live_reload.py`),
  que sobe o pipeline com o limite de todos os ajustes.

## O job de VOD ignorava os ajustes e segredos da interface

- Onde: `tools/ci/run_vod_remote.sh`; achado em 2026-12-29 na CFG-00.
- Esperado: valem no próximo run. Observado: o VOD rodava só com o `.env` e o
  compose, inclusive a chave do TMDB, que é quem busca as fichas.
- Causa confirmada: dos wrappers de run, era o único sem o
  `runtime_settings.py --export`.
- Correção (2026-12-29): o mesmo bloco dos outros. Regressão em
  `test_every_run_takes_the_saved_values` (`tests/test_live_reload.py`).

## Aviso dos jobs saía com o token antigo do bot

- Onde: `tools/ci/notify_telegram.sh` e o alarme de frescor da Control Room;
  achado em 2026-12-29 na CFG-00.
- Esperado: o token trocado pela interface vale na hora. Observado: o bot usava o
  novo, e os avisos, o antigo. Com o token só na interface, o alarme de frescor
  nem subia.
- Causa confirmada: o script relê o `.env` por cima do ambiente que recebe, e o
  alarme conferia o ambiente uma vez, no início do servidor.
- Correção (2026-12-29): o script lê o cofre depois do `.env`, e o alarme confere
  a cada ciclo. Regressão em `test_notifications_use_the_rotated_bot_token`
  (`tests/test_live_reload.py`) e
  `test_alert_loop_asks_each_time_if_alerts_are_on` (`tests/test_freshness.py`).

## As capas das listas nunca usavam a chave do TMDB da interface

- Onde: `ListArtwork.from_env`, em `src/addon_list_artwork.py`; achado em
  2026-12-29 na CFG-00.
- Esperado: chave salva vale no próximo pedido. Observado: só a do ambiente
  contava, e só a do início do processo.
- Correção (2026-12-29): a chave é lida a cada uso. Em 2026-12-30, chave e cliente
  passaram a ser publicados juntos: outra thread podia ver a chave nova com o
  cliente da antiga
  (`test_another_thread_never_gets_the_client_of_the_old_key`). Regressão em
  `test_the_key_saved_in_the_interface_is_read_at_each_use`
  (`tests/test_addon_list_artwork.py`) e `tests/test_live_reload.py`.

## Hub: título tirado da lista voltava por outra fonte

- Onde: `saveVodProgress` em `apps/hub/src/renderer/src/lib/library.ts`. Achado em
  2026-12-29, na revisão da sincronização do Android (ADD-11).
- Reproduzir: ver um filme pela fonte B, depois pela A, que tem B em
  `source_ids`, e tirar o filme de "Continuar assistindo".
- Esperado: o filme sai. Observado: o cartão da fonte B toma o lugar.
- Causa confirmada: a exclusão só marcava a fonte em uso, e a marca de exclusão
  não leva a lista de fontes.
- Correção (2026-12-29): a exclusão marca todas as entradas ligadas ao título, nos
  dois sentidos, cada uma com data acima da sua. Regressão em `library.test.ts`,
  "tira o título da lista por qualquer fonte, cada uma com data acima da sua, e não mexe
  nos outros".

## Dois processos gravando a configuração perdiam a alteração de um deles

- Onde: `src/runtime_config.py` e todos os que gravam em `config/`; achado em
  2026-12-30, na segunda revisão do PR #347.
- Esperado: a última gravação vale. Observado: a trava era só entre threads, e um
  processo que tinha lido antes devolvia a credencial antiga por cima da nova. A
  quarentena lia o `sources.txt`, resgatava streams por minutos e regravava o que leu.
- Correção (2026-12-30): `runtime_config.locked` usa `flock` em
  `config/.config.lock`, com reentrada na mesma thread. Control Room, bot, jobs,
  `sync_config.py` e `merge_mutable_config.py` passam por ela. Regressão, com processos
  reais, em `tests/test_runtime_config.py`.
- Limites: editor de texto e o `rsync` da publicação não usam a trava. A publicação só
  copia quando não há mudança do Hub por aplicar.

## A máquina dos jobs podia terminar com a credencial anterior

- Onde: `POST /api/config-items` e `src/config_sync.py`; achado em 2026-12-30, na
  segunda revisão do PR #347.
- Esperado: a máquina dos jobs repete as edições na ordem do host. Observado: a operação
  era anotada depois de soltar a trava, e a segunda edição podia ser anotada antes da
  primeira. Uma seed antiga, apagada e restaurada, era recusada lá como item novo.
- Correção (2026-12-30): a anotação fica dentro da trava, com nome sempre crescente, e a
  repetição aceita o que o host já validou, inclusive o que já estava na fila. Regressão
  em `test_the_jobs_get_the_edits_in_the_order_of_the_file` e
  `test_a_legacy_seed_comes_back_on_both_machines` (`tests/test_config_entities.py`).

## Cópia de segurança e histórico da configuração legíveis por outros

- Onde: `src/config_entities.py`; achado em 2026-12-30, na segunda revisão do PR #347.
- Esperado: cópia de arquivo 0600 continua 0600. Observado: com umask 022, o `.bak` e o
  `config_audit.jsonl` saíam 0644, com a URL completa da fonte, e a troca do arquivo
  mudava o grupo dele.
- Correção (2026-12-30): os dois nascem 0600, os antigos são corrigidos quando a Control
  Room inicia, e a troca mantém dono, grupo e permissão. Regressão em
  `test_copies_of_a_private_file_stay_private` e `test_replacing_keeps_owner_and_group`
  (`tests/test_config_entities.py`); este exige root ou um segundo grupo.

## Canal convertido e mudo ficava para trás a cada saída da janela

- Onde: `onUserPause`, em `apps/hub/src/renderer/src/components/VideoPlayer.tsx`;
  achado pela COV-14 (fluxo 8 do roteiro) em 2026-12-29.
- Ambiente: Electron 45 empacotado, Linux, canal que passa pelo FFmpeg
  (MPEG-2, por exemplo), player sem som, janela minimizada ou na bandeja.
- Esperado: voltar perto do ao vivo. Observado: o tempo fora virava atraso e
  somava. Em duas saídas de 12 s, foi de 13,3 s para 25,5 s e 37,5 s, sem
  recuperar enquanto o canal ficasse aberto.
- Como reproduzir: abra um canal convertido, tire o som, minimize por 12 s e
  volte; repita e compare com a origem.
- Causa confirmada: o Chromium pausa vídeo mudo em janela oculta e dá play na
  volta. O fMP4 do FFmpeg no Electron não tem trecho para saltar (`seekable`
  termina em 0), e o player tomava a pausa por escolha de quem assiste.
- Correção (2026-12-29): nesse caminho o mudo vira volume zero enquanto a janela
  está oculta, e o Chromium não pausa. Medido depois, no pior de três: 13,0 s, 13,4 s e 14,5 s.
  O volume, o mudo ou a pausa escolhidos com a janela oculta ficam como a pessoa
  deixou. Regressão em `packagedElectron.spec.ts`, `Canal Convertido sem som
  volta perto do ao vivo`, e em `VideoPlayer.test.tsx`, `canal convertido pelo FFmpeg
  pausado`.
- Ajuste da revisão (2026-12-29): a volta do som pertence ao canal que a pediu. Ao
  trocar de canal ou fechar o player com a janela oculta, o mudo e o volume
  escolhidos voltam na hora e os ouvintes saem. Regressão em `VideoPlayer.test.tsx`,
  `troca de canal com a janela oculta` e `fechar o player com a janela oculta`.
- Limites: canal convertido sem faixa de áudio não foi medido e pode continuar
  pausando. O MPEG-TS mudo voltou à borda em 1 s numa sondagem, sem teste fixo.

## A janela escondida logo após abrir voltava sozinha

- Onde: `revealWindow`, em `apps/hub/src/main/desktop.ts`; achado pela COV-14 em
  2026-12-29.
- Ambiente: Electron empacotado, Linux; o código vale para todo desktop.
- Esperado: janela minimizada ou na bandeja fica lá até a pessoa a chamar.
  Observado: escondida nos primeiros 12 s, reaparecia ao completar os 12 s.
- Como reproduzir: abra o Hub e minimize assim que a janela aparecer.
- Causa confirmada: a rede de segurança para o `ready-to-show` que não dispara
  só olhava se a janela estava visível, não se já tinha sido mostrada.
- Correção (2026-12-29): a exibição automática acontece uma vez só. Regressão em
  `src/main/index.test.ts`, `janela escondida logo depois de abrir não reaparece
  sozinha`, e nos canais contínuos de `packagedElectron.spec.ts`.
- Ajuste da revisão (2026-12-29): a exibição pedida pela segunda instância antes do
  `ready-to-show` também conta. Regressão em `src/main/index.test.ts`, `janela aberta
  pela segunda instância e escondida antes de carregar não reaparece`.

## Canal convertido que cai não volta pela mesma URL no Electron

- Onde: `tryNative` e `desktopFallback`, em
  `apps/hub/src/renderer/src/components/VideoPlayer.tsx`; achado pela COV-14 em
  2026-12-29. É queda de origem, não segundo plano.
- Ambiente: Electron 45 empacotado, Linux, canal MPEG-2 sintético, origem 8 s
  fora do ar.
- Esperado: o canal volta segundos depois da origem. Observado: carregando, sem
  imagem, por mais de 23 s, quando a medida terminou.
- Causa provável: a reabertura usa a mesma URL `iptv://`, e o cache de mídia do
  Chromium não entrega nada. O filme já evita isso com `&session=`. Com o mesmo
  parâmetro no canal, a imagem voltou em 10,7 s. Uma medida de cada lado.
- Sem correção. Proposta: gerar o `&session=` em `tryNative` para toda saída do
  FFmpeg no Electron, com teste de queda no `packagedElectron.spec.ts`. O web tem
  esse teste (`liveRecovery.spec.ts`), mas passa por outro caminho.

## O teste de cancelamento do AceStream podia esperar uma retomada inexistente

- Em 2026-12-30, no PR #353, `aceOpenedDuringACancelIsStopped` em
  `apps/android/app/src/test/java/com/streamworks/android/data/AddonResolutionTest.kt`
  falhou no Android debug do GitHub Actions com JDK 27. No Linux local,
  JDK 27 com dois processadores visíveis, a 431ª execução de `32974c03`
  falhou na linha 189 ao esperar a entrega da resposta.
- O teste contava com duas suspensões. Quando a leitura da credencial em
  `withContext(Dispatchers.IO)` terminava antes da suspensão, a segunda
  etapa já entregava a resposta e a fila ficava vazia antes de cancelar.
- O teste agora libera a credencial depois que a abertura suspende e só
  envia a resposta após observar o pedido de resolução. Cancela antes de
  entregar o resultado à tela e confere uma resolução e uma parada da
  mesma sessão. Foram 1.000 repetições sem falha e 12 testes da classe
  aprovados. O prazo de espera e o app continuam iguais. A prova usa
  servidor sintético e não valida um motor real ([ADD-21](../addons/ADD-21-acestream-usenet.md)).

## Tizen perdia a posição de pausa e repetia o primeiro dígito na busca

Em 2026-12-30, Linux, Chromium e Node 24, a troca para o campo da busca em
`apps/tizen/web/app.js` também deixava o navegador digitar a tecla inicial.
A consulta 24 ficava sem resultados. O handler agora consome o primeiro
evento. Em `apps/tizen/web/player.js`, pausar depois de 1,2 s podia gravar
apenas 963 ms do último `timeupdate` e perder o ponto de retomada. A pausa
lê `currentTime`. Os casos de busca e MP4 em `apps/tizen/test/tv.test.mjs`
reproduziram as falhas e passaram após as correções. IME e AVPlay reais
pendentes em TZN-03 e TZN-04.

## A CLI podia indicar sucesso ao criar widget sem assinatura

Em 2026-12-30, Linux, Tizen CLI 2.5.25, `tizen package` com nome de perfil
inexistente retornou zero e gerou um arquivo sem as duas assinaturas.
`tools/tizen_device.sh` passou a conferir os membros do ZIP antes da
instalação. `apps/tizen/test/device.test.mjs` garante que o arquivo sem
assinaturas não chega ao SDB. A validação do certificado pela TV segue em TZN-01.
