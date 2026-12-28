---
id: ATV-25
title: "App de depuração fecha num canal que a versão de publicação toca"
status: Done
assignee: bernardopg
parent: ATV-00
priority: Low
milestone: M4
sprint: S15
tags: [android, player, debug]
related_tasks: [ATV-08]
last_updated: 2026-12-28
---
## Descrição

Na conferência de 2026-12-27, o build de depuração fechou ao abrir um canal esportivo na caixa. A versão de publicação do mesmo código toca o canal. Pode ser só lentidão da depuração ou um defeito escondido.

## Passos de implementação

- [x] Reproduzir na caixa e guardar a pilha do erro. — pilha de 2026-12-27 nas Notas; em 2026-12-28 não se repetiu.
- [x] Se for defeito nosso, corrigir com teste; se for do modo de depuração, registrar o motivo aqui. — não é código do app; ver Notas.

## Critérios de aceite

- [x] Causa registrada com a pilha. — ver Notas.
- [x] Correção com teste de regressão, se houver defeito no app. — não se aplica.
- [x] Gates do `AGENTS.md` verdes e merge no `main` com o `CI ok`. — PR #312, 2026-12-28.

## Notas

Pilha capturada na caixa (Android 7.1.2) em 2026-12-27:

```text
java.lang.IncompatibleClassChangeError: Class 'androidx.media3.exoplayer.audio.MediaCodecAudioRenderer'
does not implement interface 'androidx.media3.exoplayer.Renderer'
in call to 'long androidx.media3.exoplayer.Renderer.getDurationToProgressUs(long, long)'
  at androidx.media3.exoplayer.RendererHolder.getMinDurationToProgressUs(RendererHolder.java:266)
  at androidx.media3.exoplayer.ExoPlayerImplInternal.scheduleNextWork(ExoPlayerImplInternal.java:1640)
```

A classe implementa a interface, e o erro sai inteiro do Media3, sem quadro do
app. A explicação mais provável é a execução de método padrão de interface no ART
do Android 7.1: com `minSdk` 24 ele fica nativo no build de depuração, e o R8
reescreve essas chamadas no de publicação. Isso é inferência, não foi provado.

Em 2026-12-28, com o mesmo código, o build de depuração tocou dois canais
esportivos por mais de 20 s cada sem fechar. A versão de publicação nunca mostrou
o erro na caixa. Se ele aparecer num build de publicação, reabrir a tarefa.
