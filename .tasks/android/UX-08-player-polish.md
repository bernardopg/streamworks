---
id: UX-08
title: "Player refinado: controles, legendas, troca de canal e próximo episódio"
status: To Do
assignee: bernardopg
parent: UX-00
priority: Medium
milestone: M4
sprint: S05
tags: [android, design, player]
related_tasks: [ATV-06]
last_updated: 2026-12-20
---
## Descrição

O player funciona bem, mas o visual dos controles, das legendas e da troca de
canal pode ganhar o acabamento das telas novas, sem perder gestos nem os
fallbacks de playback.

## Passos de implementação

- [ ] Controles com os tokens novos, gradientes de leitura em cima e embaixo e números tabulares.
- [ ] Legendas com estilo próprio (fundo semitransparente, tamanho ajustável).
- [ ] Ao vivo: painel lateral de canais da lista atual sem sair do player.
- [ ] VOD: "Próximo episódio" com contagem regressiva.
- [ ] Fallbacks de `docs/architecture/playback.md` preservados.

## Critérios de aceite

- [ ] Testes de UI do overlay; gravação a 60 fps mostrando e ocultando controles.

### Reprodução no emulador em 2026-12-20

- [x] API 37 com mídia sintética de COV-12. As 13 entradas de LiveSoakTest e o MP4 do torrent avançaram por 3 a 4 s nas janelas de 5 s, sem travamento medido. A URL HLS que entrega TS exigiu uma recuperação do parser.
- [x] NativePlaybackTest e NativeSystemPlaybackTest passaram com MP4 protegido por Referer, paisagem, pausa, retomada, serviço e PiP. Gradle passou em testDebugUnitTest, lintDebug, assembleDebug e assembleDebugAndroidTest.
- [x] Confirmar decodificação em hardware físico. O ensaio breve não mede estabilidade por horas nem comprova som no alto-falante.

### Moto G7 em 2026-12-20

As 13 entradas sintéticas de LiveSoakTest avançaram por 3 a 4 s nas janelas de 5 s, com zero segundos de travamento medido. Os 12 vídeos tiveram largura 480. A entrada que redireciona HLS para TS exigiu uma recuperação. Passaram também NativePlaybackTest e NativeSystemPlaybackTest com vídeo protegido por cabeçalho, serviço, pausa, retomada e PiP. O ensaio em aparelho físico não distingue decodificador por software de aceleração por hardware.

### TV física em 2026-12-20

A instalação com preservação dos dados passou. A ROM recusou o encaminhamento de porta e omitiu os registros de nível INFO. A instrumentação com as 13 URLs pela LAN terminou em 405 s com resultado global OK, mas o teste também aceita erros explícitos. Sem métricas individuais não há comprovação de reprodução pela rede.

O LiveSoakTest passou a publicar métricas por índice pelo executor Android, sem expor a URL nem o erro da origem. Em nova execução com arquivos sintéticos temporários no aparelho, as 12 entradas locais avançaram de 3 a 4 s por janela de 5 s, sem erro, recuperação ou travamento medido. Os 11 vídeos tiveram largura 480. Foram exercitados HLS TS, TS direto, MP2, HLS fMP4, DASH, MP4 AVC e HEVC, HLS HEVC, Matroska, WebM e rádio. Redirecionamento HTTP, bilhete de torrent e continuidade pela rede continuam pendentes na TV.

O Gradle passou em testDebugUnitTest, lintDebug, assembleDebug e assembleDebugAndroidTest com Java 27. O lint recusou Java 21 por causa do alvo Java 26.

Em 2026-12-20, o LiveSoakTest na TV física avançou 1.801 s com um MP4
local de 33 min (H.264 e AAC, 480 × 270). Foram 1.800 amostras, 3.109 ms
até o primeiro estado de reprodução, zero segundos parados, zero
recuperações e nenhuma falha do player. O log filtrado registrou
`ACodec storeMetaDataInBuffers` com código -1010 na abertura, sem exceção
fatal. A instrumentação de depuração mede continuidade de reprodução.
Não mede desempenho de release nem estabilidade da conexão de rede.
