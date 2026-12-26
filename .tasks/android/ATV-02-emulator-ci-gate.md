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
last_updated: 2026-12-26
---
## Descrição

O lint impede chamada de API nova, mas não pega crash de runtime, recurso que
falta numa configuração antiga nem regressão de foco. Ter um emulador Android
TV API 24 reproduzível no ambiente local e um smoke instrumentado no CI.
Comandos e perfil do AVD no [plano](../../docs/platforms/android-tv-plan.md).

## Passos de implementação

- [x] AVD local `streamworks-atv-api24` (`system-images;android-24;android-tv;x86`, 1280×720, 160 dpi, 1 GB, D-pad) no SDK do disco de cache.
- [x] `tools/android_device.sh` (aparelho por USB > rede > emulador, um emulador por vez, instalar, abrir, teclas, captura, logs, memória e gfxinfo), com ShellCheck 0.11 e a skill `streamworks-android-devices` (2026-12-04).
- [ ] Teste instrumentado de smoke (abre, monta catálogo sintético, move o foco, abre a ficha) que roda no API 24 TV e no API 37.
- [ ] Matriz no job `android-emulator-smoke` do `ci.yml` (hoje só API 34 `default`): acrescentar `system-images;android-24;android-tv;x86`, primeiro como não bloqueante e ligado ao `ci-ok` depois de uma semana estável.
- [x] Documentar em `docs/platforms/android.md` como rodar o smoke local.
- [ ] Na caixa MXQ (pendente: dono fora de casa em 2026-12-04): conferir `tools/android_device.sh status/resolve tv` por USB (cabo A-A na OTG) e pela rede, e se `agent-device snapshot -i` e `agent-device type` funcionam sem derrubar o `system_server`; atualizar a seção 6 da skill `streamworks-android-devices` com o resultado.

## Critérios de aceite

- [ ] Smoke instrumentado verde no API 24 TV e no API 37, local e no CI.
- [ ] Job do CI com tempo e flakiness medidos em 10 execuções antes de virar obrigatório.
- [ ] Nenhum dado real (fonte, servidor, credencial) no teste: catálogo sintético.

## Notas
- 2026-12-26: matriz do `android-emulator-smoke` com a TV API 24 (x86, 1 GiB) rodando `TvFocusTest`, sem bloquear o `ci-ok`; a API 34 continua obrigatória. Localmente, `TvFocusTest` passou 17 de 17 no AVD API 24. Faltam dez execuções medidas e a semana estável antes de torná-la obrigatória.
