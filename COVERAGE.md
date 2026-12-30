# Cobertura de testes

[![Cobertura total](https://img.shields.io/endpoint?url=https%3A%2F%2Fbernardopg.github.io%2Fstreamworks%2Fbadges%2Fcoverage.json)](https://bernardopg.github.io/streamworks/)
[![Pipeline](https://img.shields.io/endpoint?url=https%3A%2F%2Fbernardopg.github.io%2Fstreamworks%2Fbadges%2Fcomponent-pipeline.json)](https://bernardopg.github.io/streamworks/)
[![Control Room](https://img.shields.io/endpoint?url=https%3A%2F%2Fbernardopg.github.io%2Fstreamworks%2Fbadges%2Fcomponent-control-room.json)](https://bernardopg.github.io/streamworks/)
[![Ferramentas](https://img.shields.io/endpoint?url=https%3A%2F%2Fbernardopg.github.io%2Fstreamworks%2Fbadges%2Fcomponent-tools.json)](https://bernardopg.github.io/streamworks/)
[![Hub React](https://img.shields.io/endpoint?url=https%3A%2F%2Fbernardopg.github.io%2Fstreamworks%2Fbadges%2Fcomponent-hub-ui.json)](https://bernardopg.github.io/streamworks/)
[![Hub Electron](https://img.shields.io/endpoint?url=https%3A%2F%2Fbernardopg.github.io%2Fstreamworks%2Fbadges%2Fcomponent-hub-electron.json)](https://bernardopg.github.io/streamworks/)
[![Android](https://img.shields.io/endpoint?url=https%3A%2F%2Fbernardopg.github.io%2Fstreamworks%2Fbadges%2Fcomponent-android.json)](https://bernardopg.github.io/streamworks/)
[![Relatório estático](https://img.shields.io/endpoint?url=https%3A%2F%2Fbernardopg.github.io%2Fstreamworks%2Fbadges%2Fcomponent-dashboard.json)](https://bernardopg.github.io/streamworks/)
[![Site público](https://img.shields.io/endpoint?url=https%3A%2F%2Fbernardopg.github.io%2Fstreamworks%2Fbadges%2Fcomponent-site.json)](https://bernardopg.github.io/streamworks/)

Estado real da cobertura de **todos** os componentes do StreamWorks, não só do
backend que o gate do PR mede. Os badges e o [relatório completo](https://bernardopg.github.io/streamworks/)
vêm do workflow [`Coverage`](.github/workflows/coverage.yml), que roda toda
noite no `main` e publica o site no GitHub Pages. O relatório de cada run
também fica no artifact `coverage-site`.

O plano para fechar as lacunas e testar o app completo de verdade está em
[`.tasks/testing/README.md`](.tasks/testing/README.md) (épico `COV-00`). Todo
agente segue a skill [`streamworks-test-coverage`](.agents/skills/streamworks-test-coverage/SKILL.md).

## Componentes

Medição do CI publicada no Pages: workflow `Coverage` no `main`, run
52130120490, commit `95642f866f4c`, 2026-12-27, `ubuntu-24.04`, Python 3.11,
Vitest v8 e JaCoCo do AGP. O baseline de 2026-12-03 e a
conferência dele com o primeiro run do CI estão em
[`.tasks/testing/INVENTORY.md`](.tasks/testing/INVENTORY.md).

| Componente | Caminho | Linhas | Branches | Arquivos sem teste | Piso | Meta |
|---|---|---:|---:|---:|---:|---:|
| Pipeline, CLI e catálogo | `src/` | **100,0%** (23.456/23.456) | 100,0% (8.040/8.040) | 0/65 | 99,5% | 100% |
| Control Room | `src/control_room_*` | **100,0%** (5.345/5.345) | 100,0% (1.914/1.914) | 0/2 | 99,5% | 100% |
| Ferramentas | `tools/` | **92,3%** (6.232/6.751) | 87,1% (1.971/2.262) | 2/46 | 90,0% | 90% |
| Hub React | `apps/hub/src/renderer/` | **97,5%** (5.951/6.107) | 90,4% (6.660/7.368) | 0/89 | 95,0% | 95% |
| Hub Electron | `apps/hub/src/main/`, `src/preload/` | **89,9%** (1.269/1.411) | 78,4% (782/998) | 0/18 | 89,3% | 90% |
| Android (JVM e emulador) | `apps/android/app/src/main/` | **90,8%** (11.995/13.214) | 72,9% (8.365/11.475) | 2/97 | 80,0% | 80% |
| Relatório estático | `src/reporting/dashboard/` | **90,9%** (1.078/1.186), no Chromium | sem medição | 0/1 | 90,4% | 95% |
| Site público | `site/src/`, `site/scripts/` | **98,1%** (507/517) | 89,6% (320/357) | 1/21 | 95,0% | 95% |
| **Total medido** | | **96,3%** (55.833/57.987) | | | | |

O total anterior publicado no `main` era de 77,4% (31.634/40.858), em
2026-12-10. O relatório estático só é medido com o Chromium do Playwright. O
Vitest do site passou a renderizar os `.astro` em 2026-12-27, com o compilador
do Astro; até então o relatório só estimava as linhas deles, e por isso o
denominador caiu de 705 para 517. Os números do site e do Android são de
medições locais dessa data; os outros são do run do CI.

Pipeline e Control Room voltaram ao piso de 99,5% com a COV-04, 0,5 ponto
abaixo dos 100% de linhas e ramos medidos em 2026-12-27.

As metas do Android (de 60% para 80%) e do site (de 80% para 95%) subiram em
2026-12-27, por decisão do dono, e os pisos foram junto.

O Control Room também conta dentro do pipeline (`src/`); o total soma cada
arquivo uma vez. Desde 2026-12-27 os testes de tela do Android também rodam na
JVM (`src/sharedTest`, COV-09), o que levou o app de 44,6% para 81,9%. Com a
tela do player testada inteira e a soma do emulador (COV-10), chegou a 90,8%.
Por pacote, na medição de 81,9%: `addons` 97,0%, `catalog` 96,8%, `data` 89,3%, `player` 74,8%, `ui`
73,7%, raiz 5,0%. O `min_lines` de cada componente usa a contagem do
`coverage_report.py`, a mesma que a catraca compara; no Android ela é menor que
a do relatório do JaCoCo (13.203 contra 13.250). A lista de arquivos com
mais linhas descobertas no baseline está em
[`.tasks/testing/INVENTORY.md`](.tasks/testing/INVENTORY.md); a atual, no
`files.json` do [relatório publicado](https://bernardopg.github.io/streamworks/).

## Como é medido

| Componente | Coletor | Ferramenta | Relatório |
|---|---|---|---|
| Pipeline, Control Room, ferramentas | `tools/coverage/coverage_python.sh` | `pytest-cov` com `--cov=src --cov=tools --cov-branch` | LCOV e JSON |
| Hub React e Electron | `tools/coverage/coverage_hub.sh` | Vitest com provider v8, incluindo renderer, `main` e `preload` | LCOV e `json-summary` |
| Relatório estático | `tools/coverage/coverage_dashboard.sh` | cobertura V8 do Chromium no `apps/hub/e2e/dashboard.spec.ts`, convertida por `tools/coverage/v8_to_lcov.py` (linhas executáveis estimadas do arquivo, contagem do bloco mais interno) | LCOV por linha |
| Android (JVM) | `tools/coverage/coverage_android.sh` | JaCoCo do AGP (`createDebugUnitTestCoverageReport`) | XML JaCoCo |
| Android (emulador) | `tools/coverage/coverage_android_instrumented.sh` | testes instrumentados no emulador API 34, JaCoCo do AGP (`createDebugAndroidTestCoverageReport`) | XML JaCoCo, somado ao da JVM |
| Site público | `tools/coverage/coverage_site.sh` | Vitest com provider v8 em `site/src/` (com os `.astro`) e `site/scripts/` | LCOV e `json-summary` em `coverage/site-src` |
| Todos | `tools/coverage/coverage_report.py` | junta os relatórios por componente | `summary.json`, `summary.md`, `files.json`, `merged.lcov`, HTML, badges |
| Pisos | `tools/coverage/coverage_ratchet.py` | compara com `tools/coverage/floors.json` | `ratchet.json`, exit 1 abaixo do piso |

O Hub tem ainda uma medição à parte, que não entra no total, nos pisos nem no
Pages: `tools/coverage/coverage_hub_e2e.sh` compila o renderer com source maps,
roda o Playwright inteiro e grava o que cada fluxo executou, convertido por
`tools/coverage/v8_maps_to_lcov.py`. Ela mostra o que o uso real alcança; o
Vitest mostra o que os testes conferem. Em 2026-12-27 foram 65,4% das linhas
(8.752 de 13.382). O denominador é maior que o do Vitest porque o source map
traz também as linhas de JSX e de objetos, e as duas porcentagens não se
comparam. Ficam fora a janela do Electron e os contextos que o teste abre à mão.
O job "Hub E2E (renderer compilado)" publica a tabela no resumo do run.

Regras do relatório:

- As porcentagens contam linhas instrumentadas. Teste, fixture, mock,
  `node_modules`, build e o harness de fuzzing ficam fora do denominador.
- Arquivo de produção versionado que nenhum relatório cita entra como
  **descoberto**, com linhas estimadas. Não importar um arquivo não melhora a
  média.
- Componente cujo coletor não rodou aparece como "sem medição", e o Pages não
  é publicado com dado parcial. Badge antigo não é evidência atual.
- O Android soma JVM e emulador. Sem um dos dois relatórios o componente fica
  "sem medição": só com um deles o número cairia abaixo do piso sem que
  ninguém tivesse perdido teste.
- 100% exige cobertas igual a instrumentadas.

Pisos e catraca:

- `floors.json` guarda, por componente, `min_percent` (0,5 ponto abaixo da
  última medição), `target_percent` (a meta) e `min_lines` (denominador
  mínimo, para que arquivo que some do relatório não suba a média). Abaixo do
  piso, o job "Pisos de cobertura" reprova e diz o componente e quantos
  pontos faltam.
- Linhas de produção alteradas precisam de pelo menos 80% de cobertura nos
  componentes de `changed_production_lines.components` (pipeline, Control
  Room, ferramentas, Hub React, Electron, site, relatório estático e, desde a
  COV-09, Android). Componente que sair da regra leva o motivo em
  `changed_production_lines.excluded`. Arquivo sem instrumentação no run
  (estimado) não entra na conta.
- No PR, o job "Cobertura das linhas alteradas" do `ci.yml` confere as linhas
  do diff com o LCOV que o pytest e o Vitest do próprio run gravam: mede
  `src/` e o Hub (renderer, main e preload) sem repetir a suíte. No PR que toca
  o app Android entra também o JaCoCo do job `android-debug`. `tools/` fica com o
  workflow noturno, que confere as linhas alteradas desde o último run que
  chegou ao fim (verde ou vermelho), para que um dia reprovado não congele a
  janela.

Quando e como mexer num piso:

1. **Subir:** no PR que aumenta a cobertura, depois de um relatório
   completo no commit final (workflow `Coverage` por `workflow_dispatch` no
   branch, ou os coletores locais). Novo `min_percent` = medido no CI menos
   0,5 ponto, arredondado para baixo. Use o número do CI (Python 3.11), não
   o local. `min_lines` não acompanha cada PR: ele só impede que o
   denominador encolha abaixo do baseline.
2. **Descer:** só com `lowered_reason` (pelo menos 20 caracteres) no
   componente, ou em `changed_production_lines` quando a mudança é na regra
   das linhas alteradas, dizendo por que e qual tarefa sobe de novo. O job
   "Cobertura das linhas alteradas" roda `coverage_ratchet.py guard` contra
   a base do PR e reprova a descida sem motivo. Remova o `lowered_reason` no
   PR que voltar a subir o piso.

Gate do PR (`ci.yml`), que este relatório não substitui:

- `pytest` com `--cov=src --cov-branch --cov-fail-under=93`, no Python 3.11.
- `npm run test:coverage` no Hub, com os limites de `apps/hub/vitest.config.ts`
  separados para renderer, main e preload.
- "Cobertura das linhas alteradas": 80% das linhas do diff em `src/` e no
  Hub (renderer, main e preload), e a guarda dos pisos.

## O que ainda não é medido

Lista completa, com a tarefa dona de cada item, em
[`.tasks/testing/INVENTORY.md`](.tasks/testing/INVENTORY.md#fora-de-qualquer-medição).

| Código | Por quê | Tarefa |
|---|---|---|
| Scripts de operação (`tools/ci/*.sh`, `tools/docker/*.sh`) | só ShellCheck; sem cobertura de linha | COV-13 |
| Empacotamento e aparelhos (`tools/*.sh`) | só ShellCheck | COV-14 |
| Lançador `streamworks` | chamado por subprocesso, que o `pytest-cov` não segue | COV-06 |
| Branches do relatório estático (`app.js`) | o V8 do Chromium dá blocos, e o conversor só traduz linhas | COV-11 |
| Service worker e fluxos E2E (Playwright web e Electron) | usam `mockBackend.ts`; sem coleta | COV-12 |
| Pipeline completo em container | sem teste de integração em escala | COV-13 |
| iOS (PWA no Safari), Android em aparelho | sem teste automatizado | COV-14 |
| Electron empacotado | `packagedElectron.spec.ts`, sem coletor de cobertura | COV-14 |
| Fuzzing (`tools/fuzz/`) | harness fora do denominador | COV-15 |

Cobertura medida no Linux não comprova macOS, Windows nem iOS.

## Rodar localmente

```bash
tools/coverage/coverage_python.sh coverage/python
tools/coverage/coverage_hub.sh coverage/hub
JAVA_HOME=/usr/lib/jvm/java-27-openjdk tools/coverage/coverage_android.sh coverage/android
# Com o emulador ligado (`tools/android_device.sh emulator up phone`) e os APKs já compilados:
JAVA_HOME=/usr/lib/jvm/java-27-openjdk tools/coverage/coverage_android_instrumented.sh coverage/android-instrumented
tools/coverage/coverage_site.sh coverage/site-src
tools/coverage/coverage_dashboard.sh coverage/dashboard   # Chromium do Playwright
tools/coverage/coverage_hub_e2e.sh coverage/hub-e2e   # evidência separada, ~6 min
python3 tools/coverage/coverage_report.py coverage/site \
  coverage/python/python.lcov coverage/hub/lcov.info@apps/hub \
  coverage/android/android-unit.xml coverage/android-instrumented/android-instrumented.xml \
  coverage/site-src/lcov.info@site \
  coverage/dashboard/lcov.info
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
