# Cobertura de testes

[![Cobertura total](https://img.shields.io/endpoint?url=https%3A%2F%2Fbernardopg.github.io%2Fstreamworks%2Fbadges%2Fcoverage.json)](https://bernardopg.github.io/streamworks/)
[![Pipeline](https://img.shields.io/endpoint?url=https%3A%2F%2Fbernardopg.github.io%2Fstreamworks%2Fbadges%2Fcomponent-pipeline.json)](https://bernardopg.github.io/streamworks/)
[![Control Room](https://img.shields.io/endpoint?url=https%3A%2F%2Fbernardopg.github.io%2Fstreamworks%2Fbadges%2Fcomponent-control-room.json)](https://bernardopg.github.io/streamworks/)
[![Ferramentas](https://img.shields.io/endpoint?url=https%3A%2F%2Fbernardopg.github.io%2Fstreamworks%2Fbadges%2Fcomponent-tools.json)](https://bernardopg.github.io/streamworks/)
[![Hub React](https://img.shields.io/endpoint?url=https%3A%2F%2Fbernardopg.github.io%2Fstreamworks%2Fbadges%2Fcomponent-hub-ui.json)](https://bernardopg.github.io/streamworks/)
[![Hub Electron](https://img.shields.io/endpoint?url=https%3A%2F%2Fbernardopg.github.io%2Fstreamworks%2Fbadges%2Fcomponent-hub-electron.json)](https://bernardopg.github.io/streamworks/)
[![Android](https://img.shields.io/endpoint?url=https%3A%2F%2Fbernardopg.github.io%2Fstreamworks%2Fbadges%2Fcomponent-android.json)](https://bernardopg.github.io/streamworks/)
[![Relatório estático](https://img.shields.io/endpoint?url=https%3A%2F%2Fbernardopg.github.io%2Fstreamworks%2Fbadges%2Fcomponent-dashboard.json)](https://bernardopg.github.io/streamworks/)

Estado real da cobertura de **todos** os componentes do StreamWorks, não só do
backend que o gate do PR mede. Os badges e o [relatório completo](https://bernardopg.github.io/streamworks/)
vêm do workflow [`Coverage`](.github/workflows/coverage.yml), que roda toda
noite no `main` e publica o site no GitHub Pages. O relatório de cada run
também fica no artifact `coverage-site`.

O plano para fechar as lacunas e testar o app completo de verdade está em
[`.tasks/testing/README.md`](.tasks/testing/README.md) (épico `COV-00`). Todo
agente segue a skill [`streamworks-test-coverage`](.agents/skills/streamworks-test-coverage/SKILL.md).

## Componentes

Baseline: `main` em `2a033d51b9cb` (mesma árvore de `65827c4`), 2026-12-03,
Linux, Python 3.14, Vitest v8 e JaCoCo do AGP.

| Componente | Caminho | Linhas | Branches | Arquivos sem teste | Piso | Meta |
|---|---|---:|---:|---:|---:|---:|
| Pipeline, CLI e catálogo | `src/` | **100%** (12.721/12.721) | 100% (4.172/4.172) | 0/27 | 99,5% | 100% |
| Control Room | `src/control_room_*` | **100%** (3.420/3.420) | 100% (1.178/1.178) | 0/2 | 99,5% | 100% |
| Ferramentas | `tools/` | **73,5%** (2.942/4.003) | 66,7% (876/1.314) | 8/30 | 77,3% | 90% |
| Hub React | `apps/hub/src/renderer/` | **93,4%** (3.328/3.564) | 84,0% (3.451/4.109) | 0/57 | 92,8% | 95% |
| Hub Electron | `apps/hub/src/main/`, `src/preload/` | **24,3%** (287/1.183) | 30,3% (230/759) | 2/10 | 23,8% | 80% |
| Android (JVM) | `apps/android/app/src/main/` | **22,9%** (1.236/5.396) | 24,2% (767/3.167) | 31/52 | 22,4% | 60% |
| Relatório estático | `src/reporting/dashboard/` | **0%** estimado (0/1.186) | sem medição | 1/1 | sem piso | 80% |
| **Total medido** | | **76,0%** (23.934/31.473) | | | | |

Ferramentas: o PR que criou este relatório adicionou os coletores e o
validador de tarefas com testes; medido no branch, `tools/` foi a 77,8%
(3.584/4.606), e o piso já parte desse número.

O Control Room também conta dentro do pipeline (`src/`); o total soma cada
arquivo uma vez. No Android, por pacote: `catalog` 73,6%, `data` 38%,
`player` 7,9%, `ui` 0,5%, raiz 0%. A lista de arquivos com mais linhas
descobertas está em [`.tasks/testing/INVENTORY.md`](.tasks/testing/INVENTORY.md).

## Como é medido

| Componente | Coletor | Ferramenta | Relatório |
|---|---|---|---|
| Pipeline, Control Room, ferramentas | `tools/coverage/coverage_python.sh` | `pytest-cov` com `--cov=src --cov=tools --cov-branch` | LCOV e JSON |
| Hub React e Electron | `tools/coverage/coverage_hub.sh` | Vitest com provider v8, incluindo renderer, `main` e `preload` | LCOV e `json-summary` |
| Android | `tools/coverage/coverage_android.sh` | JaCoCo do AGP (`createDebugUnitTestCoverageReport`) | XML JaCoCo |
| Todos | `tools/coverage/coverage_report.py` | junta os relatórios por componente | `summary.json`, `summary.md`, `files.json`, `merged.lcov`, HTML, badges |
| Pisos | `tools/coverage/coverage_ratchet.py` | compara com `tools/coverage/floors.json` | `ratchet.json`, exit 1 abaixo do piso |

Regras do relatório:

- As porcentagens contam linhas instrumentadas. Teste, fixture, mock,
  `node_modules`, build e o harness de fuzzing ficam fora do denominador.
- Arquivo de produção versionado que nenhum relatório cita entra como
  **descoberto**, com linhas estimadas. Não importar um arquivo não melhora a
  média.
- Componente cujo coletor não rodou aparece como "sem medição", e o Pages não
  é publicado com dado parcial. Badge antigo não é evidência atual.
- 100% exige cobertas igual a instrumentadas.

Pisos e catraca:

- `floors.json` guarda, por componente, `min_percent` (0,5 ponto abaixo da
  última medição), `target_percent` (a meta) e `min_lines` (denominador
  mínimo, para que arquivo que some do relatório não suba a média). Abaixo do
  piso, o job "Pisos de cobertura" reprova e diz o componente e quantos
  pontos faltam.
- Linhas de produção alteradas precisam de pelo menos 80% de cobertura nos
  componentes de `changed_production_lines.components` (pipeline, Control
  Room, ferramentas e Hub React). Android e Electron ficam fora até
  COV-08/09/10 e o dashboard até COV-11, com o motivo em
  `changed_production_lines.excluded`; os pisos deles continuam valendo.
  Arquivo sem instrumentação no run (estimado) não entra na conta.
- No PR, o job "Cobertura das linhas alteradas" do `ci.yml` confere as linhas
  do diff com o LCOV que o pytest e o Vitest do próprio run gravam: mede
  `src/` e o renderer do Hub, sem rodar a suíte de novo. `tools/` fica com o
  workflow noturno, que confere as linhas alteradas desde o último run que
  chegou ao fim (verde ou vermelho), para que um dia reprovado não congele a
  janela.

Quando e como mexer num piso:

1. **Subir:** no PR que aumenta a cobertura, depois de um relatório
   completo no commit final (workflow `Coverage` por `workflow_dispatch` no
   branch, ou os coletores locais). Novo `min_percent` = medido no CI menos
   0,5 ponto, arredondado para baixo; `min_lines` = linhas instrumentadas
   medidas. Use o número do CI (Python 3.11), não o local.
2. **Descer:** só com `lowered_reason` (pelo menos 20 caracteres) no
   componente, ou em `changed_production_lines` quando a mudança é na regra
   das linhas alteradas, dizendo por que e qual tarefa sobe de novo. O job
   "Cobertura das linhas alteradas" roda `coverage_ratchet.py guard` contra
   a base do PR e reprova a descida sem motivo. Remova o `lowered_reason` no
   PR que voltar a subir o piso.

Gate do PR (`ci.yml`), que este relatório não substitui:

- `pytest` com `--cov=src --cov-branch --cov-fail-under=93`, no Python 3.11.
- `npm run test:coverage` no Hub, com os limites de `apps/hub/vitest.config.ts`
  sobre o renderer.
- "Cobertura das linhas alteradas": 80% das linhas do diff em `src/` e no
  renderer, e a guarda dos pisos.

## O que ainda não é medido

Lista completa, com a tarefa dona de cada item, em
[`.tasks/testing/INVENTORY.md`](.tasks/testing/INVENTORY.md#fora-de-qualquer-medição).

| Código | Por quê | Tarefa |
|---|---|---|
| Scripts de operação (`tools/ci/*.sh`, `tools/docker/*.sh`) | só ShellCheck; sem cobertura de linha | COV-13 |
| Empacotamento e aparelhos (`tools/*.sh`) | só ShellCheck | COV-14 |
| Lançador `streamworks` | chamado por subprocesso, que o `pytest-cov` não segue | COV-06 |
| Testes instrumentados do Android (`androidTest/`) | rodam no emulador do CI sem coleta | COV-10 |
| Relatório estático (`app.js`) | exercitado só pelo Playwright, sem instrumentação | COV-11 |
| Service worker e fluxos E2E (Playwright web e Electron) | usam `mockBackend.ts`; sem coleta | COV-12 |
| Pipeline completo em container | sem teste de integração em escala | COV-13 |
| iOS (PWA no Safari), Android em aparelho, Electron empacotado | sem teste automatizado | COV-14 |
| Fuzzing (`tools/fuzz/`) | harness fora do denominador | COV-15 |
| Site público (`site/`) | Vitest sem coleta | COV-18 |

Cobertura medida no Linux não comprova macOS, Windows nem iOS.

## Rodar localmente

```bash
tools/coverage/coverage_python.sh coverage/python
tools/coverage/coverage_hub.sh coverage/hub
JAVA_HOME=/usr/lib/jvm/java-27-openjdk tools/coverage/coverage_android.sh coverage/android
python3 tools/coverage/coverage_report.py coverage/site \
  coverage/python/python.lcov coverage/hub/lcov.info@apps/hub \
  coverage/android/android-unit.xml
python3 tools/coverage/coverage_ratchet.py check \
  --floors tools/coverage/floors.json --summary coverage/site/summary.json \
  --lcov coverage/site/merged.lcov --diff-base origin/main
xdg-open coverage/site/index.html
```

Cada coletor funciona sozinho; o relatório aceita qualquer subconjunto e marca
o resto como "sem medição". `coverage/` é ignorado pelo git.

## Publicação

O workflow `Coverage` publica o site no GitHub Pages quando a variável do
repositório `COVERAGE_PAGES` vale `true` e o Pages usa a origem "GitHub
Actions". Os badges acima leem `badges/coverage.json` e
`badges/component-<id>.json` desse site (formato endpoint do shields.io).
