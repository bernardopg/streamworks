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
- [ ] Troca de stream dentro do player (mesmo painel da troca de fonte) e fallback automático para o próximo quando um falha.
- [ ] Legendas externas dos addons: Android por `MediaItem.SubtitleConfiguration` (SRT e WebVTT), Hub por `<track>`/mpv.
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
