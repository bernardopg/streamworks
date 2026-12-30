---
id: ATV-02
title: "Emulador Android TV API 24 e gate de CI para o piso de compatibilidade"
status: To Do
assignee: bernardopg
parent: ATV-00
priority: High
milestone: M4
sprint: S02
tags: [android, tv, ci, emulator]
related_tasks: [ATV-01, COV-10]
last_updated: 2026-12-29
---
## Descrição

O lint impede chamada de API nova, mas não pega crash de runtime, recurso que
falta numa configuração antiga nem regressão de foco. Ter um emulador Android
TV API 24 reproduzível no ambiente local e um smoke instrumentado no CI.
Comandos e perfil do AVD no [plano](../../docs/platforms/android-tv-plan.md).

## Passos de implementação

- [x] AVD local `streamworks-atv-api24` (`system-images;android-24;android-tv;x86`, 1280×720, 160 dpi, 1 GB, D-pad) no SDK do disco de cache.
- [x] `tools/android_device.sh` (aparelho por USB > rede > emulador, um emulador por vez, instalar, abrir, teclas, captura, logs, memória e gfxinfo), com ShellCheck 0.11 e a skill `streamworks-android-devices` (2026-12-04).
- [x] Teste instrumentado de smoke (abre, monta catálogo sintético, move o foco, abre a ficha) que roda no API 24 TV e no API 37. `TvFocusTest` no `tv24`; a suíte inteira (96 testes) na API 37.2, run 52618035274.
- [ ] AVDs no `ci.yml`: API 34 obrigatória; TV API 24 e celular API 37 já rodam sem bloquear nem atrasar o `ci-ok`. Falta tornar a TV obrigatória depois da semana estável (até 2027-01-03).
- [x] Documentar em `docs/platforms/android.md` como rodar o smoke local.
- [ ] Na caixa MXQ (pendente: dono fora de casa em 2026-12-04): conferir `tools/android_device.sh status/resolve tv` por USB (cabo A-A na OTG) e pela rede, e se `agent-device snapshot -i` e `agent-device type` funcionam sem derrubar o `system_server`; atualizar a seção 6 da skill `streamworks-android-devices` com o resultado.

## Critérios de aceite

- [ ] Smoke instrumentado verde no API 24 TV e no API 37, local e no CI.
- [x] Job do CI com tempo e flakiness medidos em 10 execuções antes de virar obrigatório. `tv24`: 100 execuções concluídas, 99 aprovadas (nota de 2026-12-29).
- [x] Nenhum dado real (fonte, servidor, credencial) no teste: catálogo sintético. Os testes instrumentados só usam `MockWebServer`, `127.0.0.1` e endereços fictícios (`.invalid`, `edge`, `panel`); `LiveSoakTest` e `ConnectedDeviceProvisionTest` pulam sem argumento.

## Notas
- 2026-12-26: matriz do `android-emulator-smoke` com a TV API 24 (x86, 1 GiB) rodando `TvFocusTest`, sem bloquear o `ci-ok`; a API 34 continua obrigatória. Localmente, `TvFocusTest` passou 17 de 17 no AVD API 24. Faltam dez execuções medidas e a semana estável antes de torná-la obrigatória.
- 2026-12-29: contagem pela API do Actions (`ci.yml` e `release.yml`, desde
  2026-12-27 06:29Z, todas as tentativas). `tv24`: 99 aprovadas, 1 reprovada,
  3 canceladas; mediana 235 s, máximo 459 s. `api34`: 93 aprovadas, 4 reprovadas,
  6 canceladas; mediana 293 s, máximo 614 s.
- 2026-12-29: a única falha do `tv24` é de hoje, no `main` (run 52616885628):
  `INSTRUMENTATION_ABORTED: System has crashed`. O `system_server` da imagem
  caiu antes de concluir um teste. Causa não apurada: o job não guardava o
  logcat. Agora guarda, e mostra as quedas no log quando reprova.
- 2026-12-29: as falhas do `api34` estão todas corrigidas. Runs 52195482595 e
  52199552979: `PlayerOverlayTest.remoteDigitsGoToThatPositionOfTheList` esperava
  5 s reais por um prazo de 1,8 s que corre no relógio do Compose (5,9 s num
  runner lento); corrigido em `df4b2b1c`, e depois disso são 44 aprovadas e
  nenhuma reprovada. Runs 52100305269 e 52101601293: `AddonFlowTest` procurava um
  cartão fora da tela pequena do AVD; corrigido em `9bc1b392`.
- 2026-12-29: primeira execução da API 37 (run 52616195145, imagem 37.0) com três
  falhas. Duas eram do teste: a `MainActivity` pede `ACCESS_LOCAL_NETWORK` ao abrir
  no Android 17, e o diálogo a deixa pausada (`CatalogDeviceSmokeTest`,
  `PipCompatTest`); a regra `localNetworkGranted` dá a permissão antes. A terceira
  é da imagem 37.0: o SELinux nega ao ClearKey os buffers do decodificador. No run
  52618035274 o `ClearKeyPlaybackTest` reprovou com a política ligada, passou com
  `setenforce 0`, e a imagem 37.2 passou as 96 sem ajuste. A matriz usa a 37.2.
- 2026-12-29: os experimentais saíram da espera do `ci-ok`. Num runner só, a API 37
  terminou 64 s depois da API 34; dividida em dois, 70 s depois (run 52620654333),
  porque um runner gastou 145 s instalando bibliotecas. `tv24` e `api37` agora rodam
  em `android-emulator-experimental`, com a mesma ação composta da API 34, e a API 37
  voltou a um runner. Tornar a TV obrigatória é movê-la para o `needs` do `ci-ok`.
