---
id: ATV-12
title: "Distribuição para Android 7+ e TV: release, docs e site"
status: To Do
assignee: bernardopg
parent: ATV-00
priority: Medium
milestone: M4
sprint: S06
tags: [android, tv, release, docs]
related_tasks: [ATV-01, SITE-01]
last_updated: 2026-12-28
---
## Descrição

Decisão: APK único com `minSdk` 24 (um artefato, uma assinatura; o lint
barra regressão), em vez de um flavor `legacy`. Falta comunicar e publicar.

## Passos de implementação

- [x] Decisão registrada no plano: APK único com `minSdk` 24.
- [x] `docs/platforms/android.md` e `android-distribution.md`: "Android 7.0 ou mais novo", caminho do Tailscale no 7.x e limites (sem PiP, sem Cast sem GMS).
- [x] Site: tag "Android 7+" no card do Android (2026-12-04).
- [ ] Banner do lançador conferido no Android TV e no Google TV. — Android TV (emulador API 24) conferido em 2026-12-28: o banner trazia três barras no lugar do nome. Corrigido com "StreamWorks" em traçado. Falta o Google TV.
- [x] CHANGELOG e release com o APK; versão nova. — 1.28.0, em 2026-12-28.
- [x] Capturas da TV para o site (pendência da SITE-01). Feitas em 2026-12-28.

## Critérios de aceite

- [x] Release publicada com o APK que instala no API 24 e no API 37. — Instalação limpa do APK da 1.28.0 nos dois emuladores: abre, sem falha fatal.
- [x] Site e docs sem menção a "Android 8+" (`site` com `npm test` e `npm run build` verdes).
