---
id: IOS-01
title: "Decidir a stack do app iOS e o reaproveitamento do código Android"
status: To Do
assignee: bernardopg
parent: IOS-00
priority: Medium
milestone: M11
sprint: S13
tags: [ios, architecture, decision]
related_tasks: [IOS-02, CAT-02]
last_updated: 2026-12-10
---
## Descrição

Escolher como o app iOS é escrito antes de qualquer tela. O critério é o
player: tocar ao vivo e VOD do catálogo com os mesmos fallbacks de
[playback.md](../../docs/architecture/playback.md), sem conta paga da Apple,
e compilável no runner macOS do GitHub Actions.

Candidatas:

1. **SwiftUI + AVPlayer.** Nativo, PiP e AirPlay de graça, menor app. O
   AVPlayer toca HLS, mas não toca MPEG-TS direto: TS precisa do relay HLS do
   servidor (`/hls-proxy`, `/stream-transcode`) ou de uma lib de terceiros.
2. **Kotlin Multiplatform (núcleo compartilhado) + SwiftUI.** Reaproveita
   modelo de catálogo, cliente HTTP e regras do app Android; a UI e o player
   continuam nativos.
3. **Compose Multiplatform.** Reaproveita também a UI do Android; o player
   continua `AVPlayer` por `UIKitView`. Ainda é a opção menos madura no iOS.
4. **Expo/React Native**, como o WingDrive. Rejeitada de antemão se exigir
   reescrever o que o Android já tem sem ganho no player.

## Passos de implementação

- [ ] Medir, com uma amostra sintética de URLs (HLS, TS, MP4, DASH), o que o `AVPlayer` toca direto e o que precisa do relay do servidor.
- [ ] Avaliar VLCKit (MobileVLCKit) como fallback local para TS: tamanho do `.ipa`, licença (LGPL) e consumo de bateria.
- [ ] Listar o que do app Android (`apps/android/`) vira núcleo compartilhado se a escolha for KMP: modelo, cliente HTTP, parsing do índice único.
- [ ] Protótipo de 1 dia da candidata escolhida no simulador do iOS (`mac-sim`): lista de canais e player.
- [ ] Registrar a decisão e o porquê em `docs/platforms/ios-native.md`.

## Critérios de aceite

- [ ] Decisão registrada em `docs/platforms/ios-native.md`, com a tabela das candidatas e o motivo da escolha.
- [ ] Protótipo tocou um HLS e um TS (direto ou pelo relay) no simulador.
- [ ] A stack compila com `xcodebuild` sem assinatura (`CODE_SIGNING_ALLOWED=NO`).

## Notas

- Recomendação inicial: SwiftUI + AVPlayer, com o TS passando pelo relay HLS
  que o servidor já tem para o Safari. KMP só entra se o núcleo
  compartilhado provar que poupa mais do que custa no build.
- O simulador iOS roda na VM macOS (`mac-sim`); medição de playback e
  bateria só vale no iPhone físico (IOS-05).
