---
id: OPS-06
title: "CodeQL sem override de Kotlin quando o extrator aceitar o Kotlin do app"
status: To Do
assignee: bernardopg
parent: OPS-00
priority: Low
milestone: M10
sprint: S12
tags: [ops, ci, codeql, android, deps]
last_updated: 2026-12-14
---
## Descrição

O CodeQL 2.27.7 (codeql-action 4.39.7) recusa compilar o app Android com
Kotlin 2.5.0: "Kotlin version 2.5.0 is too recent. CodeQL currently supports
versions below 2.4.30". Desde o PR #182 o job `CodeQL (java-kotlin)` passa
`-Pstreamworks.codeqlKotlinVersion=2.4.21`, e o
`apps/android/settings.gradle.kts` resolve os plugins Kotlin para essa versão
só nesse job. O app e os outros jobs seguem no Kotlin de
`apps/android/build.gradle.kts`.

O Dependabot não atualiza essa versão. Enquanto o override existir, a análise
compila com um Kotlin diferente do app.

## Passos de implementação

- [ ] A cada bump do `github/codeql-action`, conferir nas notas do CodeQL CLI
      a faixa de Kotlin suportada.
- [ ] Enquanto o app estiver acima da faixa, subir
      `streamworks.codeqlKotlinVersion` para o Kotlin mais novo aceito.
- [ ] Quando o extrator aceitar o Kotlin do app, remover a propriedade do
      `.github/workflows/codeql.yml` e o bloco `resolutionStrategy` do
      `apps/android/settings.gradle.kts`.

## Critérios de aceite

- [ ] `CodeQL (java-kotlin)` verde compilando com a mesma versão de Kotlin do
      app, sem `-Pstreamworks.codeqlKotlinVersion`.
- [ ] Merge no `main` com o `CI ok` verde.

## Notas

- Aberta em 2026-12-14 a partir da falha do CodeQL no PR #182 (commit
  `cdf9efb` trouxe o override).
- Conferido em 2026-12-14: com a propriedade, `./gradlew buildEnvironment`
  resolve `org.jetbrains.kotlin.plugin.compose` e `.serialization` em
  2.4.21; sem ela, em 2.5.0.
