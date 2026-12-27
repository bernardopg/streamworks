---
id: ADD-18
title: "Streams DASH com ClearKey no contrato e nos players"
status: Done
assignee: bernardopg
parent: ADD-00
priority: Low
milestone: M8
sprint: S06
tags: [addons, player]
related_tasks: [ADD-06, ADD-15]
last_updated: 2026-12-27
---
## Descrição

O contrato de streams leva URL e cabeçalhos, mas não a chave de um fluxo DASH protegido por ClearKey. A lista do Saimo tem 15 fontes assim (`chave: KID:CHAVE`) e listas M3U trazem o mesmo em `#KODIPROP:inputstream.adaptive.license_key`. Hoje essas fontes são descartadas na leitura (ADD-15).

## Passos de implementação

- [x] Contrato: campo opcional de ClearKey no stream (`behaviorHints`), validado (hexadecimal, tamanho de KID e chave) e documentado em `docs/architecture/addons.md`. `behaviorHints.clearKeys`, `addon_contract.clear_keys` e `parse_clear_key`.
- [x] Leitura: `chave:` do Saimo e `#KODIPROP` de licença `clearkey` nas listas M3U preenchem o campo. Coluna `items.clear_keys` (migração automática) e `clear_keys` nas alternativas.
- [x] Hub: tocar DASH com ClearKey (EME `org.w3.clearkey`). `clearKeyProtection` e `setProtectionData` no `VideoPlayer`, antes do `initialize` do dash.js.
- [x] Android: Media3 com `LocalMediaDrmCallback`. `AddonClearKeyStore` guarda as chaves pela URL da fonte e monta o JWK Set; o `PlaybackController` cria o `DefaultDrmSessionManager` (`C.CLEARKEY_UUID`) no caminho DASH. O contrato do aparelho (`AddonContract.clearKeys`) e as listas sem servidor leem o mesmo campo.
- [x] Fonte com DRM que o aparelho não toca fica fora da escolha automática, com aviso no seletor. Entrada M3U com `license_type` Widevine ou PlayReady é marcada (`items.drm`, `behaviorHints.drm`); o agregador a devolve com `playable: false` e o motivo "protegido por DRM (Widevine): não há servidor de licença". No aparelho sem servidor a marcação ainda não existe.

## Critérios de aceite

- [x] Fluxo DASH sintético com ClearKey toca no Hub e no Android. Hub: `apps/hub/e2e/addons.spec.ts`; Android: `ClearKeyPlaybackTest`, executado na caixa de TV de referência (Android 7.1.2).
- [x] Chave malformada é recusada na leitura, sem derrubar o resto da lista. `test_clear_keys_are_validated_as_a_whole`, `test_a_channel_whose_first_source_is_clearkey_keeps_the_key` e `test_parse_m3u_reads_kodi_clearkey`.
- [x] A chave não aparece em log. Nenhum caminho de log recebe o stream: o servidor não registra respostas de `/api/addons/streams`, o Hub entrega a chave direto ao dash.js e o Android a guarda só em memória (`AddonClearKeyStore`).
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto. `ruff check`, `ruff format --check`, `mypy src`, pytest 3.11 com cobertura (3.765 passed, TOTAL 99%), Hub `lint`/`typecheck`/`test:coverage`/`build`, `./gradlew testDebugUnitTest lintDebug assembleDebug` (251 testes, exit 0), site `npm test`/`build`, `tasks_check`, gitleaks na árvore.
- [x] Merge no `main` com o `CI ok` verde. PR #262, `6541f0ca`.

## Notas

- Só ClearKey, que é chave publicada junto do fluxo. Widevine e PlayReady com servidor de licença ficam fora.
- 2026-12-12: as 15 fontes DASH com chave da lista publicada do Saimo passam a entrar. Conferido a partir da máquina de cálculo: 6 de 6 manifestos respondem, e em 3 de 3 o `ffmpeg` decodifica o vídeo com a chave da lista (`-cenc_decryption_key`) e falha sem ela. O caminho no Hub está coberto por teste de componente (as chaves chegam ao dash.js no formato base64url); tocar no Electron de verdade não foi conferido.
- 2026-12-12 (segunda fatia): Android e marcação de DRM com servidor de licença. O que falta é só tocar um fluxo ClearKey de verdade no Hub aberto e num aparelho; os testes cobrem a entrega da chave ao dash.js e a licença local do Android, e o `ffmpeg` decifra as fontes publicadas.

- 2026-12-27: fluxo DASH sintético cifrado com `cenc` toca no Hub contra o servidor real (`apps/hub/e2e/addons.spec.ts`), com a chave entregue pelo addon.

- 2026-12-27: `ClearKeyPlaybackTest` passa na caixa de referência: a chave do addon decifra o vídeo sintético de 160x90 e a posição avança. No emulador da API 37 o mesmo teste falha depois de a licença ser aceita, porque o SELinux da imagem nega ao serviço ClearKey a memória compartilhada do decodificador (`avc: denied { read write } … EncryptedLinearInputBuffers`); ali o teste não prova nada sobre o app.
