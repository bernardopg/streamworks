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
48466717816, commit `ce5834370f2f`, 2026-12-10, `ubuntu-24.04`, Python 3.11,
Vitest v8 e JaCoCo do AGP. O baseline de 2026-12-03 e a
conferência dele com o primeiro run do CI estão em
[`.tasks/testing/INVENTORY.md`](.tasks/testing/INVENTORY.md).

| Componente | Caminho | Linhas | Branches | Arquivos sem teste | Piso | Meta |
|---|---|---:|---:|---:|---:|---:|
| Pipeline, CLI e catálogo | `src/` | **99,6%** (16.213/16.275) | 99,2% (5.361/5.402) | 0/39 | 99,1% | 100% |
| Control Room | `src/control_room_*` | **99,6%** (4.106/4.124) | 98,6% (1.452/1.472) | 0/2 | 99,0% | 100% |
| Ferramentas | `tools/` | **92,5%** (6.032/6.524) | 87,4% | — | 90,0% | 90% |
| Hub React | `apps/hub/src/renderer/` | **93,5%** (3.870/4.137) | 85,0% (4.098/4.823) | 0/65 | 93,0% | 95% |
| Hub Electron | `apps/hub/src/main/`, `src/preload/` | **89,8%** (1.258/1.401) | 78,0% (771/989) | 0/18 | 89,3% | 90% |
| Android (JVM) | `apps/android/app/src/main/` | **44,5%** (5.460/12.271) | 42,9% (4.327/10.084) | 18/87 | 44,0% | 60% |
| Relatório estático | `src/reporting/dashboard/` | **90,9%** (1.078/1.186), no Chromium | sem medição | 0/1 | 90,4% | 95% |
| Site público | `site/src/`, `site/scripts/` | **24,3%** (154/633), `.astro` estimado | 46,9% (122/260) | 11/21 | 23,8% | 80% |
| **Total medido** | | **77,4%** (31.634/40.858) | | | | |

A linha do Android vem da coleta local de 2026-12-26 com JaCoCo e JDK 27.0.1.1.
A COV-09 partiu de 5.149/12.163 linhas (42,33% em `503c32a0`). A medição com
as alterações de AUD-15 e COV-09 sobre `ea020018` cobre os testes JVM.
A linha das ferramentas também é local, de 2026-12-26 (COV-06, Python 3.11, com
os testes que exercitam `tools/`); o run anterior do CI dava 80,3%.
A confirmação no CI e a meta de 60% continuam pendentes.

A linha do Electron vem da medição local da COV-08 em 2026-12-26 (Linux,
Node 24.24.0, Vitest 5.1.2 com V8), ainda sem confirmação no `main`. O Hub
passou de 443/1.398 linhas do Electron para 1.233/1.376 no processo principal
e 25/25 no preload. O total histórico da tabela continua sendo o do CI.

A linha do relatório estático vem do run 48595617501 do `Coverage` no
branch da COV-11 (commit `e05b7d15e33f`); com ela e o site o total do run
foi 79,5% (33.411/42.050). O `app.js` antes aparecia como 0% estimado: só o
Playwright o exercitava, sem coleta.

A linha do site vem do run 48577371046 do `Coverage` no branch da COV-18
(commit `9c12bc122679`); com ele o total do run foi 76,8% (32.096/41.805). O
Vitest do site não carrega `.astro`: o relatório estima só o frontmatter e o
`<script>` inline de cada componente, e a marcação HTML fica fora. O
conferidor do build (`site/scripts/check-dist.ts`) tem 43 de 44 linhas
cobertas; o que falta é o script do navegador (`src/scripts/site.ts`, 0%) e
os componentes.

Pipeline e Control Room tinham piso de 99,5% e ficaram em 0,5 ponto abaixo
da medição, como os demais (decisão do dono em 2026-12-10, motivo no
`floors.json`); sobem de novo com a COV-04 e a COV-05.

O Control Room também conta dentro do pipeline (`src/`); o total soma cada
arquivo uma vez. No Android, por pacote: `addons` 94,0%, `catalog` 75,5%,
`data` 62,9%, `player` 9,9%, `ui` 4,6%, raiz 0%. A lista de arquivos com
mais linhas descobertas no baseline está em
[`.tasks/testing/INVENTORY.md`](.tasks/testing/INVENTORY.md); a atual, no
`files.json` do [relatório publicado](https://bernardopg.github.io/streamworks/).

## Como é medido

| Componente | Coletor | Ferramenta | Relatório |
|---|---|---|---|
| Pipeline, Control Room, ferramentas | `tools/coverage/coverage_python.sh` | `pytest-cov` com `--cov=src --cov=tools --cov-branch` | LCOV e JSON |
| Hub React e Electron | `tools/coverage/coverage_hub.sh` | Vitest com provider v8, incluindo renderer, `main` e `preload` | LCOV e `json-summary` |
| Relatório estático | `tools/coverage/coverage_dashboard.sh` | cobertura V8 do Chromium no `apps/hub/e2e/dashboard.spec.ts`, convertida por `tools/coverage/v8_to_lcov.py` (linhas executáveis estimadas do arquivo, contagem do bloco mais interno) | LCOV por linha |
| Android | `tools/coverage/coverage_android.sh` | JaCoCo do AGP (`createDebugUnitTestCoverageReport`) | XML JaCoCo |
| Site público | `tools/coverage/coverage_site.sh` | Vitest com provider v8 em `site/src/` e `site/scripts/`; `.astro` estimado | LCOV e `json-summary` em `coverage/site-src` |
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
  Room, ferramentas, Hub React, Electron, site e relatório estático). Android
  fica fora até COV-09/10, com o motivo em `changed_production_lines.excluded`.
  O piso do Android continua valendo.
  Arquivo sem instrumentação no run (estimado) não entra na conta.
- No PR, o job "Cobertura das linhas alteradas" do `ci.yml` confere as linhas
  do diff com o LCOV que o pytest e o Vitest do próprio run gravam: mede
  `src/` e o Hub (renderer, main e preload) sem repetir a suíte. `tools/` fica com o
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
| Testes instrumentados do Android (`androidTest/`) | rodam no emulador do CI sem coleta | COV-10 |
| Branches do relatório estático (`app.js`) | o V8 do Chromium dá blocos, e o conversor só traduz linhas | COV-11 |
| Service worker e fluxos E2E (Playwright web e Electron) | usam `mockBackend.ts`; sem coleta | COV-12 |
| Pipeline completo em container | sem teste de integração em escala | COV-13 |
| iOS (PWA no Safari), Android em aparelho, Electron empacotado | sem teste automatizado | COV-14 |
| Fuzzing (`tools/fuzz/`) | harness fora do denominador | COV-15 |
| Componentes do site (`site/src/**/*.astro`) | o Vitest não renderiza Astro; linhas estimadas do frontmatter e do `<script>` | COV-18 |

Cobertura medida no Linux não comprova macOS, Windows nem iOS.

## Rodar localmente

```bash
tools/coverage/coverage_python.sh coverage/python
tools/coverage/coverage_hub.sh coverage/hub
JAVA_HOME=/usr/lib/jvm/java-27-openjdk tools/coverage/coverage_android.sh coverage/android
tools/coverage/coverage_site.sh coverage/site-src
tools/coverage/coverage_dashboard.sh coverage/dashboard   # Chromium do Playwright
python3 tools/coverage/coverage_report.py coverage/site \
  coverage/python/python.lcov coverage/hub/lcov.info@apps/hub \
  coverage/android/android-unit.xml coverage/site-src/lcov.info@site \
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
