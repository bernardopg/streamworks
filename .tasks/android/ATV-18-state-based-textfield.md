---
id: ATV-18
title: "Campos de texto no BasicTextField com TextFieldState"
status: To Do
assignee: bernardopg
parent: ATV-00
priority: Low
milestone: M4
sprint: S05
tags: [android, tv, ui, deps]
related_tasks: [ATV-11, UX-07]
last_updated: 2026-12-14
---
## Descrição

O Compose 1.13 (BOM 2026.12.00, PR #182) marcou como deprecated o
`BasicTextField(value, onValueChange, ...)`. O compilador avisa em três
pontos:

- `apps/android/app/src/main/java/com/streamworks/android/ui/SyncScreen.kt`,
  linhas 216 e 236 (endereço do servidor e token de pareamento);
- `apps/android/app/src/main/java/com/streamworks/android/ui/TopSearchBars.kt`,
  linha 195 (busca).

Hoje é só aviso e o build passa. A forma nova usa `TextFieldState`
(`rememberTextFieldState`), `InputTransformation` no lugar do filtro em
`onValueChange`, `TextFieldLineLimits` no lugar de `singleLine` e
`KeyboardActionHandler` no lugar de `keyboardActions`. A troca muda como o
texto chega ao ViewModel e como o IME e o D-pad interagem com o campo, então
precisa de prova na caixa MXQ, não só nos testes.

## Passos de implementação

- [ ] Migrar os três campos para `BasicTextField(state = ...)`, mantendo o
      texto no ViewModel (leitura por `snapshotFlow { state.text }` ou
      `state.edit` vindo do ViewModel).
- [ ] Trocar filtros de `onValueChange` por `InputTransformation` e o envio
      por `onKeyboardAction`.
- [ ] Testes de UI do Compose para digitação, colar, limpar e enviar nos três
      campos.
- [ ] Prova na caixa MXQ só com teclas (`tools/android_device.sh keys`):
      abrir o teclado, digitar, confirmar e sair do campo com o D-pad.

## Critérios de aceite

- [ ] `./gradlew testDebugUnitTest lintDebug assembleDebug` sem o aviso de
      deprecated do `BasicTextField`.
- [ ] Busca, endereço e pareamento funcionam no Moto G7 e na caixa MXQ como
      antes (foco, IME, confirmação e saída pelo D-pad).
- [ ] Merge no `main` com o `CI ok` verde.

## Notas

- Aberta em 2026-12-14, depois do bump geral do PR #182.
- Guia de migração:
  <https://developer.android.com/develop/ui/compose/text/migrate-state-based>.
