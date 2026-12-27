# Android: revisão e implementação nativa

## Escopo

A primeira etapa corrigiu navegação, conexão e playback. A segunda adicionou
Cinema/Operações nativos e testes no **Moto G7, Android 15/API 35** conectado por
USB. Isso não comprova paridade integral com o Electron, funcionamento de todas
as fontes ou desempenho em todos os aparelhos.

A produção continua no Docker local; configuração efetiva do runner em
`~/.local/share/streamworks-docker/config`, dados/logs/playlists no
checkout. Após autorização para conectar o aparelho, foi publicada a imagem e
recriado somente o Control Room. O token de controle existente foi persistido no
`.env` ignorado, sem expor ou versionar seu valor. Não foram disparados jobs,
pipelines ou validações de produção; os demais containers não foram reiniciados.

## Implementado

### Navegação e conexão

- Drawer com categorias, favoritos, recentes, Cinema, Operações, conexões,
  sincronização e diagnóstico; títulos limitados, alvos de toque de 48 dp,
  ajustes roláveis e teclado com insets.
- Rede/VPN por callbacks; abertura do Tailscale instalado ou configurações VPN.
  VPN ativa **não** confirma autenticação no Tailscale.
- Probe limitado do manifesto do catálogo (`/api/catalog-v2/manifest`), sem
  redirects e só com o token do próprio aparelho, para o mesmo endereço a que
  a sincronização já o envia. `/api/status` não passa pelo gateway e dava 404
  pelo homelab mesmo com tudo certo (corrigido em 2026-12-07). Endpoint salvo,
  cache remoto, resposta HTTP e saúde de containers continuam estados distintos.
- Atalhos externos ao Hub permanecem disponíveis, sem tokens na URL.

### Cinema e Operações

- `RemoteHubClient.kt`, `RemoteHubViewModel.kt`, `RemoteHubScreen.kt`: filmes,
  séries, programas gravados, busca e paginação; temporadas/episódios, detalhes
  e abertura no player nativo. A API precisa publicar conteúdos disponíveis.
- Operações com estado/log e polling apenas no lifecycle STARTED; confirmação
  antes das ações e token de controle separado, protegido pelo Keystore e
  vinculado ao servidor. O token de catálogo não concede controle. Tokens HTTP
  inválidos são rejeitados sem expor seus valores em mensagens do OkHttp.
- Rotas HTTP(S) restritas ao servidor configurado; sem redirects e sem enviar
  tokens de catálogo/controle ao servidor do vídeo ou ao navegador.
- A política do gateway ainda determina quais APIs estão acessíveis. Funnel
  público não ganha automaticamente autorização para endpoints mutáveis.

### Reprodução e lifecycle

- Headers opcionais no modelo, M3U, agrupamento/adapters e Media3. EXTVLCOPT,
  KODIPROP e sufixos de URL transportam User-Agent/Referer/Origin/Cookie
  permitidos; valores com injeção de linha são rejeitados. Cabeçalhos de um
  item não contaminam o seguinte. Cookies ficam restritos à origem/porta do
  vídeo, inclusive em redirects/segmentos; valores incompatíveis com OkHttp
  são rejeitados sem crash. DRM não foi implementado.
- O backend preserva `headers` na allowlist do snapshot; essa alteração já está
  publicada no Control Room local.
- Retomada de VOD por hash da URL, sem armazenar a URL no registro de progresso;
  checkpoints a cada 10 s enquanto reproduz e ao pausar/seek/trocar/fechar,
  sem sobrescrever a posição com estados transitórios do próximo item.
- Serviço `MediaSessionService` não exportado e controlador compartilhado:
  reprodução pode continuar sem a UI; controles de mídia/notificação são
  fornecidos pelo Media3.
- Superfície nativa `media3-ui-compose` mantém SurfaceView, sem reconstruir a
  árvore inteira ao entrar no PiP. Controles Compose de pausa, seek e seleção
  de áudio/legendas; gestos não cobrem a área dos botões. A tela não permanece
  acesa durante pausa, áudio sem vídeo ou Cast; polling da posição suspende
  quando a atividade para ou esconde os controles no PiP.
- Retry idempotente, MIME HLS/DASH/TS e estado real preservado ao recriar UI.
- Cast permanece Google Cast, não DLNA/Miracast. Com headers privados o app
  mantém playback local e explica a limitação, em vez de enviar segredos ao
  receiver. Não foi implementado relay autenticado para Cast.

### Sincronização, credenciais e avisos

- Cancelamento de requests/body OkHttp no catálogo e no cliente remoto;
  `CancellationException` não é convertida em erro/fallback silencioso.
- Troca de endpoint cancela sincronização anterior; refresh explícito evita
  ignorar o endereço novo. Pedidos concorrentes não devem publicar cache velho.
- Gravação/leitura de credenciais fora da thread principal, KTX e namespaces
  independentes para testes de Keystore.
- Target SDK 37, permissão LAN para Android 17, estados inteiros especializados,
  compatibilidade minSdk 26 e Fragment atualizado. Ícones legados regenerados
  com máscaras distintas e alpha correto; testes Python cobrem as máscaras.

## Validação observada

JDK 27 (o projeto exige source/target Java 26):

```bash
cd apps/android
./gradlew testDebugUnitTest lintDebug assembleDebug assembleDebugAndroidTest --no-daemon
```

- **112 testes unitários**, zero falhas/erros/skips.
- **Lint: zero issues** (erros, warnings e hints).
- APK debug gerado e instalado no Moto G7 com `adb install -r`.
- **7 testes instrumentados de laboratório** via ADB direto: UI/contratos, Keystore isolado,
  vídeo HTTP protegido por Referer, continuidade pelo serviço, botões reais de
  pausa/reprodução com gravação de retomada, MainActivity em paisagem e PiP. O teste de PiP verifica pixels coloridos da janela depois da
  animação do sistema, não apenas `isPlaying`.
- O telefone leu filmes, séries e episódios do Control Room real, via USB/ADB
  reverse na primeira etapa. O teste conectado posterior usa Tailscale privado
  e reproduz um filme real, sem disparar jobs.
- Pytest: **2085 testes**, cobertura de branches **94,57%**; Ruff, formatação,
  mypy e verificadores de release/configuração Android passaram.

Relatórios locais: `/tmp/streamworks-android-final2.log`,
`/tmp/streamworks-device-tests-final.log`, `/tmp/streamworks-python-validation.log`
e `apps/android/app/build/reports/lint-results-debug.html`.
APK: `apps/android/app/build/outputs/apk/debug/app-debug.apk`.

Os fixtures estão em `tools/android_fixture_server.py`; são dados de laboratório,
não uma simulação de que todas as origens/containers reais funcionam. Exemplo
sem teardown/desinstalação automática:

```bash
# Gere /tmp/android-fixture.mp4 e execute o servidor em outro terminal.
python tools/android_fixture_server.py /tmp/android-fixture.mp4
adb install -r apps/android/app/build/outputs/apk/debug/app-debug.apk
adb install -r apps/android/app/build/outputs/apk/androidTest/debug/app-debug-androidTest.apk
adb reverse tcp:8765 tcp:8765
adb reverse tcp:8472 tcp:8472
adb shell am instrument -w \
  -e fixtureUrl http://127.0.0.1:8765 \
  -e serverUrl http://127.0.0.1:8472 \
  com.streamworks.android.debug.test/androidx.test.runner.AndroidJUnitRunner
```

Confira `OK (7 tests)`; o exit code do comando de instrumentação sozinho não
comprova que todos os testes passaram. Refaça os reverses após reconectar USB.
Sem os argumentos de servidor/fixture, os respectivos testes são pulados.
Remova os reverses de laboratório ao terminar.

### Aceitação conectada e provisionamento privado

- Tailscale autenticado no Moto G7; endpoint HTTPS privado na porta 8472.
  Leitura e controle ficam separados no Keystore, vinculados ao servidor.
- `ConnectedDeviceProvisionTest`, opt-in com `provisionDevice=true`, passou
  (`OK (1 test)`). Recebe JSON privado em `cache/device-provision.json` via
  stdin/`run-as`, nunca segredos em argumentos; remove a entrada em `finally`.
- A credencial de controle foi verificada com cancelamento de ID impossível:
  HTTP 409 comprova autorização sem interromper nem iniciar jobs reais.
- Catálogo publicado carregado: **35.081 canais / 133 fontes**, 91 chunks,
  aproximadamente 39 MB no contrato v2. Cache passou a usar serialização e
  desserialização em stream, eliminando a string integral que causava OOM.
  A expressão de agrupamento Unicode também foi corrigida para ICU/Android.
- O plano SQL real mostrou varredura de `stream_variants` em cada lote de HMACs.
  O índice `idx_stream_variants_secret_fingerprint` corrige esse custo e tem
  regressão para bancos existentes, sem persistir URLs ou credenciais novas.
- Cinema apresentou 17.913 filmes; uma mídia H.264/AAC foi sondada pelo egress
  do runner e reproduzida no telefone com imagem visível, avanço e pausa real
  confirmada pelo MediaSession. Uma fonte ao vivo selecionada respondeu 404:
  conexão funcional não garante disponibilidade de todas as origens.
- Amostra de startup com catálogo real: `TotalTime=3147 ms`, PSS 284648 KiB.
  Não é benchmark prolongado nem comparação equivalente com fixtures.
- Últimos relatórios: `/tmp/sw-final-python.log`, `/tmp/sw-final-android.log`,
  `/tmp/sw-final-hub.log`, `/tmp/sw-final-device.log` e
  `/tmp/sw-provision-result.log`. Gradle passou em modo offline; ainda emite
  aviso genérico de APIs depreciadas para Gradle 10, sem issues no lint.

### Incidente com os dados do aparelho

Uma rodada anterior de `connectedDebugAndroidTest` desinstalou o app no teardown
e apagou cache, favoritos, histórico e configurações, sem backup prévio. O APK
foi reinstalado; isso **não recupera os dados apagados**. O incidente foi informado
ao usuário. As rodadas finais usam ADB direto e instalação `-r`; testes novos
isolam credenciais e restauram favoritos/histórico alterados pelo fixture. Não repetir
a task com dados pessoais antes de revisar a política de teardown e backup.

## Limites e aceitação ainda pendente

- Moto G7 não tem Play Services: **Cast/Chromecast não foi validado**. TV precisa
  alcançar a mídia independentemente da VPN do telefone e aceitar seus codecs.
- Não houve instalação/API física 37, Android TV ou tablet. Permissão LAN,
  TalkBack, D-pad, fonte 200% e mudanças de Wi-Fi/VPN exigem matriz adicional.
- Não foram reproduzidas origens reais HLS/TS/DASH/DRM; fixture é MP4 controlado.
  CDNs que dependam de Cookie de outra origem exigem solução de autorização
  específica; o app não encaminha esse segredo indiscriminadamente.
  Nem toda mídia dos milhares de títulos publicados foi verificada.
- Autorização de controle passou sem efeitos; operações mutáveis ainda exigem
  ensaio em homologação com execução/cancelamento de jobs reais;
  confirmações/contratos estão cobertos, sem jobs reais de produção.
- Não há comparação de FPS/PSS/bateria/latência para esta build. Uma amostra
  intermediária da revisão, imediatamente após abertura via ADB, registrou 153049 KiB de PSS (~149,5 MiB)
  e `TotalTime=3109 ms`; isso não é benchmark nem prova de melhoria. As medidas
  históricas em `android.md` pertencem à build 1.2.1, não a esta revisão.
- Downloads offline, relay de Cast, DLNA/Miracast e todas as ferramentas do Hub
  não foram adicionados. Não declarar paridade integral ou funcionamento perfeito.

## Busca, movimento e TalkBack (UX-07, UX-09 e UX-11)

A busca do catálogo usa o teclado do aparelho no celular e o `TvKeyboard`
na TV. A busca local espera 120 ms e consulta o índice de canais fora da
thread principal. As sugestões usam as categorias do catálogo atual. O
histórico registra a confirmação ou abertura de um resultado. A qualidade
filtra os canais. Com servidor configurado, após 300 ms sem digitação o app
pede a primeira página de filmes e séries (até 40 por seção) em paralelo.
Um filme abre o player e uma série abre os episódios. Sem servidor, a busca
continua local. Para explorar outras páginas, use o Cinema.

No LOW, o esqueleto é sólido e os destaques ficam parados. O crossfade de
160 ms fica restrito ao celular MID/HIGH. Nos demais perfis com avanço
automático, os destaques fazem uma passagem e param. A transição compartilhada
para a ficha depende da UX-06.

### Roteiro manual de TalkBack e movimento

Usar um catálogo sintético isolado com nomes longos, dois países, um filme
e uma série. Registrar versão do app, aparelho, escala, orientação e resultado
de cada etapa. Este roteiro não substitui a execução no aparelho.

1. Ativar TalkBack e fonte 1,3×. No celular, percorrer por deslizes e ativar
   com toque duplo. Na TV, usar apenas D-pad, OK e Voltar. Conferir navegação,
   opção selecionada, título em destaque, Assistir e estado de Favorito.
2. Percorrer cartões. Confirmar que o logo não repete o nome, que o país é
   anunciado e que o favorito pode ser alterado separadamente no celular.
   Conferir quebra dos títulos em retrato e paisagem e contraste alto.
3. Abrir Buscar, experimentar uma categoria e digitar rapidamente. Conferir
   títulos de seção, recentes, termo inexistente e Limpar busca. Abrir uma
   série, voltar à busca e reproduzir um filme. Conferir retorno do foco.
4. No player, percorrer fechamento, legendas, reprodução e posição. Ajustar
   posição, brilho e volume pelas ações de acessibilidade quando disponíveis.
   Conferir a mudança efetiva e voltar ao catálogo.
5. Induzir falha no servidor de teste. Conferir catálogo local, nova tentativa
   e recuperação sem perder os canais. Repetir com catálogo vazio.
6. Gravar entrada, busca, ficha e retorno. Rever quadro a quadro em busca de
   tela em branco, corte, salto ou piscada. Com a tela parada, repetir
   `adb shell uiautomator dump` e verificar que termina sem timeout. Conferir
   na gravação que o LOW não pulsa nem troca destaques sozinho.
