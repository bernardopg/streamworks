# Roteiro de fluxos por plataforma

Os mesmos oito fluxos são conferidos no navegador, no Electron empacotado, na
PWA do iOS e no app Android. A tabela diz o que já tem teste automático e o que
só se confere numa tela. Um fluxo sem teste na plataforma é passado à mão, com
gravação, quando a mudança o afeta.

Tudo aqui usa backend local e isolado, com mídia sintética ou cópia dos dados.
Nenhum passo aponta para a produção: abrir um canal grava um "assistido" nas
preferências reais.

## Fluxos

| # | Fluxo | O que tem de acontecer |
| --- | --- | --- |
| 1 | Abrir | A tela inicial aparece com conteúdo, sem quadro branco nem erro; sem servidor, a tela explica o que falta |
| 2 | Catálogo | Uma categoria abre, a lista rola até o fim e o card mostra logo ou monograma |
| 3 | Busca | "esporte", com e sem acento, acha o canal; o resultado abre com o teclado na tela |
| 4 | Ao vivo | O canal toca com som em até 10 s; a origem que cai volta sem tela de erro |
| 5 | Filme ou série | Toca, avança, volta e retoma do ponto em que parou |
| 6 | Voltar | O botão ou gesto de voltar fecha o player, e a lista está na mesma posição |
| 7 | Rotação | O vídeo continua ao girar; nada fica cortado em pé nem deitado |
| 8 | Segundo plano | Sair e voltar retoma o canal ao vivo perto do ao vivo, e o filme no mesmo ponto |

## O que cada plataforma já prova sozinha

Os nomes sem pasta são de `apps/hub/e2e/`, que roda no job `hub-e2e`, ou de
`apps/android/app/src/`: `sharedTest/` roda na JVM em todo PR e também no
aparelho, e `androidTest/` só no aparelho. "À mão" é o que falta passar na tela.

| Fluxo | Navegador | Electron empacotado | PWA no iOS | Android |
| --- | --- | --- | --- | --- |
| 1 Abrir | `web.spec.ts` | `packagedElectron.spec.ts` | Simulador, 2026-12-29 | `PhoneHomeUiTest`, `TvFocusTest` |
| 2 Catálogo | `realBackend.spec.ts` | `packagedElectron.spec.ts` | À mão | `TouchNavigationTest`; emulador, 2026-12-27 |
| 3 Busca | `realBackend.spec.ts` | `packagedElectron.spec.ts` | À mão | `TvFocusTest` (TV), `TouchNavigationTest` (teclado); emulador, 2026-12-27 |
| 4 Ao vivo | `liveRecovery.spec.ts`, `playbackFallbacks.spec.ts` | `packagedElectron.spec.ts` | À mão | `LiveRecoveryDeviceTest`; emulador, 2026-12-27 |
| 5 Filme ou série | `cinemaSeek.spec.ts`, `tracks.spec.ts` | `packagedElectron.spec.ts`; HEVC e MKV em `cinemaSeek.spec.ts`, no app sem empacotar | Filme no simulador, 2026-12-29; série à mão | `NativeUiTest`, `PlayerPanelsTest`; emulador, 2026-12-27 |
| 6 Voltar | `backToList.spec.ts` | `packagedElectron.spec.ts` | Simulador, 2026-12-27 | `TouchNavigationTest`, `TvFocusTest` |
| 7 Rotação | Não se aplica | Não se aplica | À mão | Emulador, 2026-12-27; a TV não gira |
| 8 Segundo plano | `consumption.spec.ts` cobre fechar a aba | À mão | Simulador, ao vivo em 2026-12-27 e filme em 2026-12-29 | `PipCompatTest`; o retorno no emulador, 2026-12-27 |

## Como passar o roteiro

| Plataforma | Preparo |
| --- | --- |
| Electron empacotado | `npm run package:linux:dir` em `apps/hub` e `STREAMWORKS_HUB_PACKAGE=dist/linux-unpacked npx playwright test e2e/packagedElectron.spec.ts` |
| PWA no iOS | [Conferir no simulador de iOS](web-ios.md#conferir-no-simulador-de-ios) |
| Android | [Entrega do app Android](android-delivery.md) e a trava de `tools/android_device.sh` |

1. Comece a gravação antes de abrir o app e passe os fluxos na ordem.
2. Olhe a gravação quadro a quadro nas trocas de tela: quadro branco, salto de
   layout e piscada contam como defeito.
3. Conte os quadros nas listas e no player. O simulador e o emulador mostram
   layout e fluxo; fluidez e memória só valem em aparelho físico.
4. Registre o resultado na página da plataforma, com data, aparelho e versão.
5. Defeito vai para `.tasks/testing/BUGS.md`, com teste que o reproduza.
   Diferença que não se corrige vai para a lista abaixo.

## Diferenças conhecidas entre plataformas

- **HLS:** o Safari do iOS usa o player da Apple, sem hls.js. O Hub no
  navegador e no Electron usa hls.js, e o Android usa o Media3. O caminho de
  cada um está em [Reprodução](../architecture/playback.md).
- **MPEG-TS no iOS:** sem suporte do navegador ao `mpegts.js`, o Safari toca a
  conversão do servidor, e a abertura depende dela. O Android toca direto da
  origem.
- **Segundo plano no iOS:** o sistema pode descartar a PWA em cerca de um
  minuto. Ela recomeça no Início, e o filme retoma por "Continuar assistindo".
- **Som automático no iOS:** abrir um canal pelo endereço, sem toque, mostra o
  botão de tocar. O Safari bloqueia o som sem gesto.
- **Picture-in-Picture no Android:** existe a partir da API 26. Abaixo dela, o
  botão não aparece.
