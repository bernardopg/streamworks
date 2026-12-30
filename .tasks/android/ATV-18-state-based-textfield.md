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
last_updated: 2026-12-30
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

- [x] Migrar os três campos para `BasicTextField(state = ...)`, mantendo o
      texto no ViewModel (leitura por `snapshotFlow { state.text }` ou
      `state.edit` vindo do ViewModel).
- [x] Trocar filtros de `onValueChange` por `InputTransformation` e o envio
      por `onKeyboardAction`.
- [x] Testes de UI do Compose para digitação, colar, limpar e enviar nos três
      campos.
- [ ] Prova na caixa MXQ só com teclas (`tools/android_device.sh keys`):
      abrir o teclado, digitar, confirmar e sair do campo com o D-pad.

## Critérios de aceite

- [x] `./gradlew testDebugUnitTest lintDebug assembleDebug` sem o aviso de
      deprecated do `BasicTextField`.
- [ ] Busca, endereço e pareamento funcionam no Moto G7 e na caixa MXQ como
      antes (foco, IME, confirmação e saída pelo D-pad).
- [x] Merge no `main` com o `CI ok` verde. — PR #350.

## Notas

- Aberta em 2026-12-14, depois do bump geral do PR #182.
- Guia de migração:
  <https://developer.android.com/develop/ui/compose/text/migrate-state-based>.

### Validação local em 2026-12-29

- `b967707e`: três testes de `TextFieldsTest` passaram no Robolectric
  (Gradle offline, JDK 27). Cobrem colagem pela área de transferência,
  limpeza, IME, seleção no meio da consulta, atualização externa, envio ao
  `CatalogViewModel` e restauração do endereço sem o código no estado salvo.
- A busca envia as edições de usuário ao ViewModel na transformação de entrada.
  A atualização externa só troca texto diferente. O debounce continua no
  ViewModel. O formulário envia os dois rascunhos ao confirmar. O código usa
  `retain` em memória e limpa o histórico de desfazer a cada mudança.
- Na primeira execução, o Robolectric falhou uma vez em `Magnifier.dismiss`
  ao simular toque para trocar de campo. O teste pede foco pela semântica
  antes da ação do IME. O toque físico segue no roteiro abaixo.
- `testDebugUnitTest lintDebug assembleDebug --offline --no-daemon` saiu
  com código 0. Foram 858 testes sem falha ou exclusão. Nenhum aviso de
  depreciação de `BasicTextField` na compilação. O lint apontou 7 avisos
  e 2 sugestões em outros arquivos. Permanece o aviso de retorno ignorado
  do `runCatching` do foco em `SyncScreen`. A JVM avisou sobre acesso nativo
  do Robolectric (4 vezes) e uso de Unsafe pelo protobuf (3 vezes).
- JaCoCo JVM (`createDebugUnitTestCoverageReport`, offline), contra
  `b9527c37`: 43/44 linhas alteradas instrumentadas (97,73%), sendo
  26/27 em `SyncScreen.kt` e 17/17 em `TopSearchBars.kt`. A linha 205
  de `SyncScreen.kt` ficou sem cobertura. Rotação real e navegação física
  continuam pendentes.

### Revisão independente em 2026-12-29

Quatro defeitos achados por um agente que não escreveu o código, todos
corrigidos com teste em `TextFieldsTest`:

- Desfazer muda o texto sem passar pela `InputTransformation`, e a busca
  ficava com a consulta antiga. O campo passou a ouvir o `TextFieldState` por
  `snapshotFlow` (`rememberQueryField`).
- Consulta devolvida com atraso pelo ViewModel apagava a letra digitada depois
  dela. Os valores já avisados ficam numa fila, e o eco de um deles é ignorado.
- "Usar sem servidor" e fechar o formulário deixavam o código de pareamento em
  memória, e ele ia junto no endereço seguinte. Agora os dois apagam o código.
- Restaurar a tela com outro servidor salvo trazia ligada a permissão de HTTP
  do anterior: `rememberSaveable(url)` não confere a chave ao restaurar, e
  `key(url)` confere.

O código também saía em claro na semântica lida por serviços de
acessibilidade. `BasicSecureTextField` não serve: no Compose 1.13.1 ele expõe
o texto em `EditableText`. Ficou o `BasicTextField` com as bolinhas em
`outputTransformation` e `inputText` vazio, e o teste confere que o código não
aparece em nenhuma propriedade.

`testDebugUnitTest lintDebug assembleDebug --offline --no-daemon` saiu com
código 0, com 861 testes sem falha nem pulo.

### Roteiro em aparelho (pendente)

- MXQ, API 24, somente teclas via `tools/android_device.sh keys`: abrir
  Conexões, entrar com OK no endereço e no código, digitar no teclado da TV,
  concluir e verificar que as setas chegam a Conectar. Testar Voltar durante
  a edição. Em Buscar, digitar, apagar, confirmar e sair para os resultados.
  Conferir que o teclado de toque do sistema não aparece.
- Moto G7, por toque: editar um endereço salvo, colar e apagar um código
  sintético, girar durante a edição e confirmar com Concluído em cada campo.
  Conferir máscara e posição do cursor. Em Buscar, inserir no meio da
  palavra, colar, girar, limpar, escolher uma sugestão e confirmar com Buscar.
  Conferir texto sem duplicação, resultados e fechamento do teclado.
