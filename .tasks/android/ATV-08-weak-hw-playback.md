---
id: ATV-08
title: "Reprodução em hardware fraco: decodificador, resolução e buffers"
status: To Do
assignee: bernardopg
parent: ATV-00
priority: Medium
milestone: M4
sprint: S06
tags: [android, tv, player, performance]
related_tasks: [ATV-06, ATV-09]
last_updated: 2026-12-09
---
## Descrição

Nenhum canal foi reproduzido ainda na caixa de referência (bloqueado por
ATV-04). Um app de IPTV comercial toca 1080p H.265 no mesmo aparelho com o
decodificador de hardware da Rockchip. Garantir que o Media3 escolha o
hardware, não decodifique acima da tela e não estoure a memória.

## Passos de implementação

- [ ] Registrar no diagnóstico o decodificador escolhido (`MediaCodecInfo`) e a resolução decodificada.
- [ ] `setEnableDecoderFallback(true)` e preferência por decodificador de hardware.
- [ ] Limitar a resolução à tela física (`setViewportSizeToPhysicalDisplaySize`).
- [ ] Buffers menores no tier `LOW` (`DefaultLoadControl` 15–30 s).
- [ ] Medir HLS e MPEG-TS em 720p e 1080p: tempo até o primeiro quadro e quadros perdidos.

## Critérios de aceite

- [ ] HLS e MPEG-TS 720p/1080p tocam com decodificador de hardware na caixa de referência.
- [ ] Tempo até o primeiro quadro ≤ 3 s em rede local; quadros perdidos registrados na tarefa.
- [ ] Fallbacks de `docs/architecture/playback.md` preservados.
