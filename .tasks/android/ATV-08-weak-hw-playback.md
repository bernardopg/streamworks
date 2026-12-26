---
id: ATV-08
title: "Reprodução em hardware fraco: decodificador, resolução e buffers"
status: Done
assignee: bernardopg
parent: ATV-00
priority: Medium
milestone: M4
sprint: S03
tags: [android, tv, player, performance]
related_tasks: [ATV-06, ATV-09, ATV-13]
last_updated: 2026-12-26
---
## Descrição

Nenhum canal foi reproduzido ainda na caixa de referência (bloqueado por
ATV-04). Um app de IPTV comercial toca 1080p H.265 no mesmo aparelho com o
decodificador de hardware da Rockchip. Garantir que o Media3 escolha o
hardware, não decodifique acima da tela e não estoure a memória.

## Passos de implementação

- [x] Registrar no diagnóstico o decodificador escolhido (`MediaCodecInfo`) e a resolução decodificada.
- [x] `setEnableDecoderFallback(true)` e preferência por decodificador de hardware.
- [x] Limitar a resolução à tela física (`setViewportSizeToPhysicalDisplaySize`).
- [x] Buffers menores no tier `LOW` (`DefaultLoadControl` 15–30 s).
- [x] Modo de reprodução da bancada (`tools/android_bench.sh --play URL`, vindo da ATV-13): entrada no app (só em build de teste ou por intent explícito) para abrir um stream sintético servido da máquina de desenvolvimento; registrar tempo até o primeiro quadro (`first_ready_ms`), decodificador e quadros perdidos no `bench.json`.
- [x] Medir HLS e MPEG-TS em 720p e 1080p: tempo até o primeiro quadro e quadros perdidos.

## Critérios de aceite

- [x] HLS e MPEG-TS 720p/1080p tocam com decodificador de hardware na caixa de referência.
- [x] Tempo até o primeiro quadro ≤ 3 s em rede local; quadros perdidos registrados na tarefa.
- [x] Fallbacks de `docs/architecture/playback.md` preservados.

## Notas

- 2026-12-13: leitura do `PlaybackController.kt` no SHA `9005cb6`. `setEnableDecoderFallback(true)` já existe; não há `LoadControl` próprio, limite de resolução pela tela nem registro do decodificador. Nenhuma reprodução foi medida nesta data. A medição passa a usar o modo de reprodução da bancada ([ATV-13](ATV-13-box-bench-harness.md)). Sprint antecipado de S06 para S03.

- 2026-12-26: decodificador de hardware primeiro (os `c2.goldfish.*` do emulador continuam por último), limite de resolução pela tela, buffer de 15 a 30 s no tier `LOW`, decodificador e resolução no diagnóstico e `tools/android_bench.sh --play URL` com uma atividade que só existe no build de teste. Falta medir HLS e MPEG-TS na caixa.

- 2026-12-26, caixa de referência a 1008 MHz, app com R8 e AOT, stream sintético de 30 quadros/s na rede local, duas aberturas por formato: primeiro quadro em 1,10–1,13 s (HLS 720p), 1,20–1,24 s (HLS 1080p), 0,98–1,01 s (MPEG-TS 720p) e 1,10–1,11 s (MPEG-TS 1080p). Sempre `OMX.rk.video_decoder.avc`, zero quadros perdidos em até 30 s. A ROM descarta log de nível informação, então `--play` não achava o resultado na caixa: a atividade passou a gravar como aviso. Tabela em [android-benchmarks.md](../../docs/platforms/android-benchmarks.md).
