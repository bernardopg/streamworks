---
id: ADD-06
title: "Seletor de streams e legendas externas no player"
status: In Progress
assignee: bernardopg
parent: ADD-00
priority: Medium
milestone: M8
tags: [addons, player]
related_tasks: [ADD-03, UX-06, UX-08]
last_updated: 2026-12-08
---
## Descrição

Vários addons devolvem dezenas de streams por título. O usuário precisa escolher bem e trocar sem sair do player.

## Passos de implementação

- [x] Ordenação padrão: tocável antes de P2P, qualidade, idioma preferido, addon na ordem do usuário. — servidor: tocável, externo, torrent; depois qualidade. Idioma preferido ainda não entra na ordem.
- [x] Troca de stream dentro do player (mesmo painel da troca de fonte) e fallback automático para o próximo quando um falha. — Hub: `streamVariants` entrega os streams como `variants`, e o painel de fontes e a queda automática do `VideoPlayer` valem para eles. Android: já vinha do `ChannelGroup` (PR #62).
- [x] Legendas externas dos addons: Android por `MediaItem.SubtitleConfiguration` (SRT e WebVTT), Hub por `<track>`/mpv. — Hub por `<track>` com desenho próprio (PR #61). Android: `PlaybackController.withSubtitles` junta as legendas à fonte e `NativePlayerSurface` desenha as falas. No mpv ainda não.
- [ ] Preferências de idioma de áudio e legenda; lembrar o `bingeGroup` para o próximo episódio.
- [ ] Continuar assistindo e progresso para títulos de addon, com a chave `addon:tipo:id`.

## Critérios de aceite

- [ ] Trocar de stream e ligar uma legenda externa só com o controle na TV.
- [ ] Stream que falha cai no próximo sem tela de erro quando houver alternativa.
- [ ] Legenda SRT com acentos (UTF-8 e Latin-1) aparece correta no Android 7 e no atual.

## Notas

Desenho, decisões e limites em [addons.md](../../docs/architecture/addons.md).

2026-12-08: no Hub, legendas externas dos addons funcionam (`SubtitleControl`,
proxy `/api/addons/subtitle` que converte SRT, UTF-8 ou Latin-1, para WebVTT) e a
língua escolhida é lembrada. Conferido na PWA com o addon de exemplo. Faltam o
Android, a troca de stream dentro do player, o fallback automático, o
`bingeGroup` e o progresso de títulos de addon.

2026-12-08 (segunda rodada): conferido no emulador de TV (API 24), só com
teclas: o botão liga "Português" e a fala aparece sobre o vídeo. A legenda é
servida pelo proxy em WebVTT; SRT com Latin-1 é convertido no servidor
(teste em `tests/test_addons.py`). Faltam a escolha entre várias línguas no
Android, a preferência de áudio, o `bingeGroup` e o progresso de títulos de
addon. Não conferido na caixa MXQ.
