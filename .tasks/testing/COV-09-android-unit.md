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
last_updated: 2026-12-09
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
- [ ] Testar `UserPrefs` e `DiagnosticsLogger` (persistência, rotação e redação de URL).
- [ ] Ligar `enableUnitTestCoverage` no gate do PR se o custo do job `android-debug` continuar aceitável.
- [ ] Registrar todo defeito achado em [BUGS.md](BUGS.md), corrigir a causa e manter o teste que o reproduz.
- [ ] Subir o piso do componente em `tools/coverage/floors.json` para 0,5 ponto abaixo da nova medição.

## Critérios de aceite

- [ ] Android JVM com pelo menos 60% das linhas no `Coverage` do `main`.
- [ ] ViewModels, repositório e controlador de playback com pelo menos 80% cada.
- [ ] O denominador medido não encolhe, salvo arquivo que deixa de ser código de produção (com motivo no PR).
- [ ] Cada defeito achado tem teste de regressão que falha sem a correção.
