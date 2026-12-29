---
id: COV-00
title: "Épico: cobertura medida e testes reais do app completo"
status: In Progress
assignee: bernardopg
priority: High
milestone: M1
sprint: S01
tags: [epic, coverage, testing]
related_tasks: [COV-01, COV-16]
last_updated: 2026-12-03
---
## Descrição

Medir a cobertura de todos os componentes do StreamWorks (pipeline, Control
Room, ferramentas, Hub React, Electron, Android, relatório estático) com os
mesmos coletores no CI e localmente, publicar o estado real em `COVERAGE.md`,
travar regressões, fechar as lacunas e testar o app completo de verdade —
backend real, container em escala, dispositivos e fuzzing — para achar bugs
antes do usuário. Divisão, metas e critérios de medição em [README.md](README.md).

## Passos de implementação

- [x] [COV-01](COV-01-baseline-and-inventory.md): Baseline e inventário de lacunas por componente
- [x] [COV-02](COV-02-coverage-workflow.md): Workflow de cobertura, relatório e badges no Pages
- [x] [COV-03](COV-03-floors-and-ratchet.md): Pisos por componente e catraca de linhas alteradas
- [x] [COV-04](COV-04-backend-mutation.md): Backend Python: manter 100% e medir força das asserções com mutação
- [x] [COV-05](COV-05-control-room-contracts.md): Control Room: contratos HTTP compartilhados com Hub e Android
- [x] [COV-06](COV-06-tools.md): Ferramentas (tools/): de 73,5% para 90%
- [x] [COV-07](COV-07-hub-react.md): Hub React: 95% das linhas e 90% dos branches
- [x] [COV-08](COV-08-hub-electron.md): Hub Electron (main e preload): de 24,3% para 80%
- [x] [COV-09](COV-09-android-unit.md): Android unitário (JVM): de 22,9% para 60%
- [x] [COV-10](COV-10-android-instrumented.md): Android instrumentado: Compose UI e cobertura no emulador
- [x] [COV-11](COV-11-dashboard-js.md): Relatório estático: instrumentar app.js e chegar a 80%
- [ ] [COV-12](COV-12-e2e-real-backend.md): E2E do app completo contra o backend real (web e Electron)
- [x] [COV-13](COV-13-pipeline-container-scale.md): Pipeline completo em container com fixtures de escala e limite de memória
- [ ] [COV-14](COV-14-devices-simulators.md): Dispositivos e simuladores: PWA no iOS, Android e Electron empacotado
- [x] [COV-15](COV-15-fuzzing.md): Ampliar fuzzing para EPG, HLS, URLs do proxy e configuração
- [ ] [COV-16](COV-16-final-validation.md): Validação final do épico de cobertura
- [x] [COV-17](COV-17-catalog-e2e.md): E2E do catálogo indexado no navegador e no Electron
- [x] [COV-18](COV-18-site-coverage.md): Site público: cobertura do Vitest e do conferidor do build
- [ ] [COV-19](COV-19-fuzz-python-315.md): Fuzzing no Python 3.15 quando o atheris publicar wheel cp315
- [x] [COV-20](COV-20-searchoverlay-flaky.md): Teste de setas do SearchOverlay falha às vezes no CI
- [x] [COV-21](COV-21-parallel-test-suite.md): Suíte Python em paralelo e ciclo de teste curto

## Critérios de aceite

- [ ] Cada componente na meta do [README.md](README.md) em um run completo do `Coverage` no `main`.
- [ ] Pelo menos 80% das linhas de produção alteradas cobertas, com erros e limites relevantes.
- [ ] Código não instrumentado listado; exclusões justificadas, sem remover arquivos para atingir metas.
- [ ] Fluxos principais testados contra backend real e em dispositivos, com evidência anexada.
- [ ] Todas as filhas `Done` com evidência, CI aprovado e merge no `main` conforme [PLANNING.md](../PLANNING.md).
