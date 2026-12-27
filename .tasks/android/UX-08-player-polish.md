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
last_updated: 2026-12-27
---
## Descrição

O player funciona bem, mas o visual dos controles, das legendas e da troca de
canal pode ganhar o acabamento das telas novas, sem perder gestos nem os
fallbacks de playback.

## Passos de implementação

- [x] Controles com os tokens novos, gradientes de leitura em cima e embaixo e números tabulares.
- [x] Legendas com estilo próprio (fundo semitransparente, tamanho ajustável).
- [x] Ao vivo: painel lateral de canais da lista atual sem sair do player.
- [x] VOD: "Próximo episódio" com contagem regressiva.
- [x] Fallbacks de `docs/architecture/playback.md` preservados.

## Critérios de aceite

- [x] Testes de UI do overlay (`PlayerPanelsTest`, `UpNextTest`, `PlayerKeysTest`).
- [ ] Gravação a 60 fps mostrando e ocultando controles, em aparelho físico e build release.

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

### TV pela rede em 2026-12-20

O LiveSoakTest mediu 13 entradas sintéticas por 8 s cada na caixa física.
Todas avançaram sem falha nem travamento medido. Só o redirecionamento de
HLS para TS precisou de uma recuperação automática. A rede permitiu apenas
o aparelho na porta de teste pelo tempo da instrumentação.

A ROM registrou `storeMetaDataInBuffers` com erro -1010 também no MP4
via torrent. No [ACodec do Android 7.1.2](https://android.googlesource.com/platform/frameworks/av/+/android-7.1.2_r39/media/libstagefright/ACodec.cpp#1943)
essa tentativa de configurar buffers de saída admite falha. O vídeo abriu
com largura 480 e avançou após o salto. O aviso do decodificador permanece
visível nos logs. Não foi necessário desativar o codec por hardware.

### Acabamento em 2026-12-27

- Controles: gradiente em cima e embaixo no lugar do véu inteiro. Os dígitos das
  fontes do app têm larguras diferentes, e o tempo usa agora `tnum`.
- Legendas: três tamanhos nos ajustes, aplicados na hora ao vídeo de trás.
- Lista de canais (`ChannelListPanel`): a mesma do zapping, aberta no canal atual,
  pelo botão ou pela seta para a esquerda em canal sem busca.
- Próximo episódio (`UpNextPrompt`): cartão nos últimos 20 s, com no mínimo 8 s
  para recusar. Vale para episódio aberto pelo Cinema, do servidor ou de addon, e
  vira a temporada. Episódio aberto por "Continue assistindo" ainda não emenda: o
  histórico guarda o episódio, não a série.
- Zapping a partir de "Em Destaque" usa a categoria do canal, não a vitrine.
- Fluxo inteiro conferido no emulador de TV (API 24) contra o servidor real
  isolado, com 30 canais e uma série sintéticos: lista, tamanho da legenda,
  contagem, virada para a temporada 2 e legenda mantida no episódio seguinte.
- Defeitos achados e corrigidos no caminho: os controles, ao se esconderem,
  tomavam o foco do cartão; depois da troca automática o controle remoto ficava
  sem foco; e avançar até o fim trocava de episódio sem dar tempo de recusar.
