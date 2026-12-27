---
id: COV-09
title: "Android unitário (JVM): de 22,9% para 60%"
status: Done
assignee: bernardopg
parent: COV-00
priority: High
milestone: M2
sprint: S03
tags: [coverage, testing, android]
related_tasks: [COV-05, COV-10]
last_updated: 2026-12-27
---
## Descrição

Os testes JVM cobrem 22,9% (1.236/5.396 linhas). O pacote `catalog` está em
73,6%, mas `ui` (0,5%), `player` (7,9%), `data` (38%) e a raiz (0%) quase não
têm teste. A lógica que mais quebra fica em `CatalogViewModel`,
`CatalogRepository`, `PlaybackController`, `RemoteHubViewModel`, `UserPrefs`
e `DiagnosticsLogger`, todos testáveis na JVM.

Meta: 60% das linhas pelo relatório JaCoCo unitário. Composables puros de UI
ficam para a COV-10 (instrumentado).

## Passos de implementação

- [x] Testar `CatalogRepository` com servidor HTTP falso (MockWebServer) e cache em diretório temporário: sucesso, timeout, JSON inválido, catálogo vazio.
- [x] Testar `CatalogViewModel` e `RemoteHubViewModel` com Robolectric e servidor local: estados de carregamento, erro, busca e filtros.
- [x] Testar `PlaybackController` com player falso e com ExoPlayer real tocando mídia local: troca de fonte, fallback, retomada e liberação de recursos.
- [x] Testar `UserPrefs` e `DiagnosticsLogger` (persistência, rotação e redação de URL).
- [x] Ligar `enableUnitTestCoverage` no gate do PR se o custo do job `android-debug` continuar aceitável.
- [x] Registrar todo defeito achado em [BUGS.md](BUGS.md), corrigir a causa e manter o teste que o reproduz.
- [x] Subir o piso do componente em `tools/coverage/floors.json` para 0,5 ponto abaixo da nova medição.

## Critérios de aceite

- [x] Android JVM com pelo menos 60% das linhas no `Coverage` do `main`.
- [x] ViewModels, repositório e controlador de playback com pelo menos 80% cada.
- [x] O denominador medido não encolhe, salvo arquivo que deixa de ser código de produção (com motivo no PR).
- [x] Cada defeito achado tem teste de regressão que falha sem a correção.

## Notas

- 2026-12-26: de 42,33% para 44,50% das linhas (5.460 de 12.271), piso em 44,0%. Entraram testes de sincronização, busca, paginação, preferências, diagnósticos e a parte do player que não depende do Android. Faltam o ciclo de vida dos ViewModels, a troca de fonte do player e a meta de 60%.
- 2026-12-27: de 44,44% (5.888 de 13.250) para 81,62% (10.815 de 13.250), medido
  localmente com o coletor do CI. `CatalogViewModel` 96%, `CatalogRepository`
  91%, `PlaybackController` 87%, `RemoteHubViewModel` 97%. Os testes de tela
  passaram para `src/sharedTest`, que roda na JVM com Robolectric e no aparelho.
  O piso subiu para 60,0%, que é a meta e o máximo que o piso aceita; elevar a
  meta é decisão de quem mantém o projeto. Achado: o filme recomeçava do zero ao
  trocar de player ([BUGS.md](BUGS.md)). O primeiro
  `Coverage` do `main` depois da integração mediu 81,9% (10.814 de 13.203, run
  52130120490). Ele reprovou só no denominador mínimo: o `min_lines` tinha sido
  gravado com a contagem crua do JaCoCo (13.250), e a catraca compara a do
  relatório (13.203). Nenhum arquivo saiu da medição, e o valor foi corrigido.
- 2026-12-27: o Android voltou à regra das linhas alteradas, no PR e no
  `Coverage`. Ela passaria nas janelas recentes: 84,8% desde 24/12 e 85,2% desde
  18/12, com mínimo de 80%.
