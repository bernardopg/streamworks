---
id: COV-09
title: "Android unitário (JVM): de 22,9% para 60%"
status: To Do
assignee: bernardopg
parent: COV-00
priority: High
milestone: M2
sprint: S03
tags: [coverage, testing, android]
related_tasks: [COV-05, COV-10]
last_updated: 2026-12-26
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

- [ ] Testar `CatalogRepository` com servidor HTTP falso (MockWebServer) e cache em diretório temporário: sucesso, timeout, JSON inválido, catálogo vazio.
- [ ] Testar `CatalogViewModel` e `RemoteHubViewModel` com `kotlinx-coroutines-test`: estados de carregamento, erro, busca e filtros.
- [ ] Testar `PlaybackController` com player falso: troca de fonte, fallback, retomada e liberação de recursos.
- [x] Testar `UserPrefs` e `DiagnosticsLogger` (persistência, rotação e redação de URL).
- [ ] Ligar `enableUnitTestCoverage` no gate do PR se o custo do job `android-debug` continuar aceitável.
- [x] Registrar todo defeito achado em [BUGS.md](BUGS.md), corrigir a causa e manter o teste que o reproduz.
- [x] Subir o piso do componente em `tools/coverage/floors.json` para 0,5 ponto abaixo da nova medição.

## Critérios de aceite

- [ ] Android JVM com pelo menos 60% das linhas no `Coverage` do `main`.
- [ ] ViewModels, repositório e controlador de playback com pelo menos 80% cada.
- [ ] O denominador medido não encolhe, salvo arquivo que deixa de ser código de produção (com motivo no PR).
- [x] Cada defeito achado tem teste de regressão que falha sem a correção.

## Notas

- 2026-12-26: de 42,33% para 44,50% das linhas (5.460 de 12.271), piso em 44,0%. Entraram testes de sincronização, busca, paginação, preferências, diagnósticos e a parte do player que não depende do Android. Faltam o ciclo de vida dos ViewModels, a troca de fonte do player e a meta de 60%.
