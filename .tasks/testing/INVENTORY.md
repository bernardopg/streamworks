# Inventário de referência

Baseline completo do `main` em `2a033d51b9cb` (mesma árvore de `65827c4`),
medido em 2026-12-03 no Linux local com os coletores de `tools/coverage/`:
Python 3.14 com `pytest-cov` (`--cov=src --cov=tools --cov-branch`), Vitest v8
com `coverage_hub.sh` (renderer, main e preload) e JaCoCo do AGP para os
testes unitários JVM do Android. O dashboard estático não tem instrumentação:
suas linhas são estimadas pelo coletor e contam como descobertas.

Este é um diagnóstico, não a ordem de execução: a ordem está em
[README.md](README.md). Arquivo com zero hits foi instrumentado e não
executado. Arquivo que nenhum relatório citou entra como descoberto
"(estimado)". Os números de cada arquivo vêm de `files.json` no artifact
`coverage-site` do workflow `Coverage`; para reproduzir localmente:

```bash
tools/coverage/coverage_python.sh coverage/python
tools/coverage/coverage_hub.sh coverage/hub
tools/coverage/coverage_android.sh coverage/android
python3 tools/coverage/coverage_report.py coverage/site coverage/python/python.lcov \
  coverage/hub/lcov.info@apps/hub coverage/android/android-unit.xml
```

## Conferência com o primeiro run do CI

O primeiro run completo do workflow `Coverage` no `main` (run 47283697286,
commit `2bedb1ad2164`, 2026-12-04, `ubuntu-24.04` com Python 3.11, Node 24 e
o JaCoCo do AGP) reproduz o baseline local. As contagens de cada arquivo desse
run estão versionadas em [baseline-2bedb1a.tsv](baseline-2bedb1a.tsv), porque
o artifact `coverage-site` expira em 30 dias.

| Componente | Local em `2a033d5` (Python 3.14) | CI em `2bedb1a` (Python 3.11) | Diferença |
|---|---:|---:|---|
| pipeline | 12.721/12.721 | 12.718/12.721 | 3 linhas, ambiente (abaixo) |
| control-room | 3.420/3.420 | 3.420/3.420 | nenhuma |
| tools | 2.942/4.003 | 3.583/4.606 | +603 linhas e +641 cobertas de código novo |
| hub-ui | 3.328/3.564 | 3.328/3.564 | nenhuma |
| hub-electron | 287/1.183 | 287/1.183 | nenhuma |
| android | 1.236/5.396 | 1.236/5.396 | nenhuma |
| dashboard | 0/1.186 (estimado) | 0/1.186 (estimado) | nenhuma |

As diferenças têm causa conhecida:

- **tools:** entre os dois commits entraram `tools/coverage/coverage_ratchet.py`
  (93/94), `tools/coverage/coverage_report.py` (208/223) e
  `tools/tasks_check.py` (262/265), e `tools/check_agent_instructions.py`
  ganhou testes (0/61 para 79/82). Somam 582 linhas novas, 21 alteradas e 642
  cobertas. `tools/ci/telegram_bot.py` perdeu 1 linha (943 para 942): um ramo
  que depende do relógio do teste. Por isso o piso de `tools` partiu de 77,8%,
  não de 73,5%.
- **pipeline:** 3 linhas de `src/iptv_pipeline.py` dependem do estado da
  máquina, não do código. A 8243 e a 8244 somam o RSS de processos `ffmpeg`
  em `/proc`: aqui o pipeline roda `ffmpeg`, no runner não há nenhum. A 818 é
  o `print` sem o prefixo do journald, decidido por `_USE_JOURNAL`, estado do
  módulo que os testes trocam; a máquina local passa por ela e o runner não.
  Teste que depende da máquina é defeito de teste e fica com a
  [COV-04](COV-04-backend-mutation.md).
- Hub, Electron, Android e Control Room batem linha a linha.

Os 20 maiores déficits de linhas por componente:

## tools: Ferramentas operacionais e de CI (Python)

2942/4003 linhas (73.49%), 8/30 arquivos sem nenhuma linha executada.

| Arquivo | Linhas cobertas/instrumentadas | Linhas | Branches | Sem execução |
|---|---|---:|---:|---:|
| `tools/ci/telegram_bot.py` | 943/1056 | 89.3% | 322/390 | 113 |
| `tools/ci/connection_context.py` | 56/148 | 37.8% | 15/50 | 92 |
| `tools/ci/run_state.py` | 199/284 | 70.1% | 64/94 | 85 |
| `tools/svg_to_android_icon.py` | 27/112 | 24.1% | 3/46 | 85 |
| `tools/ci/telegram_outbox.py` | 96/161 | 59.6% | 20/40 | 65 |
| `tools/check_agent_instructions.py` | 0/61 | 0.0% | 0/28 | 61 |
| `tools/check_release_metadata.py` | 0/60 | 0.0% | 0/22 | 60 |
| `tools/ci/validate_full_run.py` | 178/236 | 75.4% | 58/92 | 58 |
| `tools/android_fixture_server.py` | 0/55 | 0.0% | 0/16 | 55 |
| `tools/render_aur_package.py` | 0/53 | 0.0% | 0/16 | 53 |
| `tools/test_pwa.py` | 0/40 | 0.0% | 0/4 | 40 |
| `tools/check_snapshot_budget.py` | 18/51 | 35.3% | 5/16 | 33 |
| `tools/gen_grouping_parity_fixture.py` | 0/33 | 0.0% | 0/6 | 33 |
| `tools/profile_discover.py` | 0/32 | 0.0% | 0/2 | 32 |
| `tools/ci/sync_config.py` | 113/144 | 78.5% | 31/50 | 31 |
| `tools/brand/build_brand.py` | 96/124 | 77.4% | 13/20 | 28 |
| `tools/openssf_answers.py` | 0/27 | 0.0% | 0/8 | 27 |
| `tools/check_android_release_config.py` | 27/53 | 50.9% | 12/26 | 26 |
| `tools/ci/pipeline_runner.py` | 111/132 | 84.1% | 26/36 | 21 |
| `tools/ci/full_validation_guard.py` | 43/63 | 68.3% | 7/12 | 20 |

+9 arquivo(s) com lacuna menor; lista completa em `files.json`.

## hub-ui: Hub: interface React (desktop e PWA)

3328/3564 linhas (93.38%), 0/57 arquivos sem nenhuma linha executada.

| Arquivo | Linhas cobertas/instrumentadas | Linhas | Branches | Sem execução |
|---|---|---:|---:|---:|
| `apps/hub/src/renderer/src/App.tsx` | 229/301 | 76.1% | 189/266 | 72 |
| `apps/hub/src/renderer/src/components/VideoPlayer.tsx` | 637/674 | 94.5% | 584/681 | 37 |
| `apps/hub/src/renderer/src/components/CategoryGrid.tsx` | 130/158 | 82.3% | 115/162 | 28 |
| `apps/hub/src/renderer/src/components/PipelinePanel.tsx` | 89/112 | 79.5% | 65/106 | 23 |
| `apps/hub/src/renderer/src/components/SearchOverlay.tsx` | 128/149 | 85.9% | 105/140 | 21 |
| `apps/hub/src/renderer/src/components/CinemaPanel.tsx` | 173/183 | 94.5% | 224/277 | 10 |
| `apps/hub/src/renderer/src/components/Sidebar.tsx` | 43/52 | 82.7% | 73/87 | 9 |
| `apps/hub/src/renderer/src/components/RemoteStatusPanel.tsx` | 40/48 | 83.3% | 55/77 | 8 |
| `apps/hub/src/renderer/src/components/StatusOverview.tsx` | 46/51 | 90.2% | 103/137 | 5 |
| `apps/hub/src/renderer/src/hooks/useSidebarPreferences.ts` | 55/60 | 91.7% | 24/39 | 5 |
| `apps/hub/src/renderer/src/components/ChannelCard.tsx` | 66/70 | 94.3% | 86/91 | 4 |
| `apps/hub/src/renderer/src/api/client.ts` | 107/110 | 97.3% | 98/106 | 3 |
| `apps/hub/src/renderer/src/components/StatsPanel.tsx` | 44/47 | 93.6% | 83/132 | 3 |
| `apps/hub/src/renderer/src/components/ConfigListPanel.tsx` | 115/117 | 98.3% | 158/184 | 2 |
| `apps/hub/src/renderer/src/components/RuntimeSettingsForm.tsx` | 67/69 | 97.1% | 102/117 | 2 |
| `apps/hub/src/renderer/src/components/ChannelLogo.tsx` | 46/47 | 97.9% | 47/57 | 1 |
| `apps/hub/src/renderer/src/components/DeviceTokensPanel.tsx` | 53/54 | 98.1% | 27/35 | 1 |
| `apps/hub/src/renderer/src/components/FilterDropdown.tsx` | 37/38 | 97.4% | 45/49 | 1 |
| `apps/hub/src/renderer/src/lib/configItems.ts` | 45/46 | 97.8% | 60/66 | 1 |

## hub-electron: Hub: main e preload do Electron

287/1183 linhas (24.26%), 2/10 arquivos sem nenhuma linha executada.

| Arquivo | Linhas cobertas/instrumentadas | Linhas | Branches | Sem execução |
|---|---|---:|---:|---:|
| `apps/hub/src/main/index.ts` | 0/869 | 0.0% | 0/513 | 869 |
| `apps/hub/src/preload/index.ts` | 0/15 | 0.0% | 0/2 | 15 |
| `apps/hub/src/main/backendLifecycle.ts` | 38/44 | 86.4% | 33/37 | 6 |
| `apps/hub/src/main/streamGate.ts` | 15/18 | 83.3% | 11/12 | 3 |
| `apps/hub/src/main/events.ts` | 31/33 | 93.9% | 26/29 | 2 |
| `apps/hub/src/main/liveRelay.ts` | 97/98 | 99.0% | 69/74 | 1 |

## android: App Android (Kotlin/Compose)

1236/5396 linhas (22.91%), 31/52 arquivos sem nenhuma linha executada.

| Arquivo | Linhas cobertas/instrumentadas | Linhas | Branches | Sem execução |
|---|---|---:|---:|---:|
| `apps/android/app/src/main/java/com/streamworks/android/ui/PlayerOverlay.kt` | 4/391 | 1.0% | 4/242 | 387 |
| `apps/android/app/src/main/java/com/streamworks/android/ui/Components.kt` | 4/328 | 1.2% | 4/120 | 324 |
| `apps/android/app/src/main/java/com/streamworks/android/ui/CatalogViewModel.kt` | 6/329 | 1.8% | 4/155 | 323 |
| `apps/android/app/src/main/java/com/streamworks/android/ui/PlayerControls.kt` | 0/311 | 0.0% | 0/214 | 311 |
| `apps/android/app/src/main/java/com/streamworks/android/catalog/CatalogRepository.kt` | 10/310 | 3.2% | 0/112 | 300 |
| `apps/android/app/src/main/java/com/streamworks/android/ui/HeroCarousel.kt` | 0/243 | 0.0% | 0/84 | 243 |
| `apps/android/app/src/main/java/com/streamworks/android/player/PlaybackController.kt` | 0/230 | 0.0% | 0/177 | 230 |
| `apps/android/app/src/main/java/com/streamworks/android/ui/CatalogContent.kt` | 0/230 | 0.0% | 0/92 | 230 |
| `apps/android/app/src/main/java/com/streamworks/android/ui/Screens.kt` | 0/229 | 0.0% | 0/178 | 229 |
| `apps/android/app/src/main/java/com/streamworks/android/ui/SyncScreen.kt` | 0/212 | 0.0% | 0/56 | 212 |
| `apps/android/app/src/main/java/com/streamworks/android/ui/CatalogDrawer.kt` | 0/119 | 0.0% | 0/44 | 119 |
| `apps/android/app/src/main/java/com/streamworks/android/ui/RemoteHubScreen.kt` | 0/108 | 0.0% | 0/238 | 108 |
| `apps/android/app/src/main/java/com/streamworks/android/data/DiagnosticsLogger.kt` | 10/103 | 9.7% | 2/26 | 93 |
| `apps/android/app/src/main/java/com/streamworks/android/player/StreamPlayer.kt` | 0/92 | 0.0% | 0/80 | 92 |
| `apps/android/app/src/main/java/com/streamworks/android/ui/TopSearchBars.kt` | 0/90 | 0.0% | 0/24 | 90 |
| `apps/android/app/src/main/java/com/streamworks/android/ui/Theme.kt` | 0/86 | 0.0% | 0/6 | 86 |
| `apps/android/app/src/main/java/com/streamworks/android/ui/RemoteHubViewModel.kt` | 0/85 | 0.0% | 0/64 | 85 |
| `apps/android/app/src/main/java/com/streamworks/android/data/UserPrefs.kt` | 0/74 | 0.0% | 0/14 | 74 |
| `apps/android/app/src/main/java/com/streamworks/android/ui/Interactions.kt` | 0/62 | 0.0% | 0/35 | 62 |
| `apps/android/app/src/main/java/com/streamworks/android/MainActivity.kt` | 0/51 | 0.0% | 0/22 | 51 |

+28 arquivo(s) com lacuna menor; lista completa em `files.json`.

## dashboard: Relatório estático (JS)

0/1186 linhas (0.0%), 1/1 arquivos sem nenhuma linha executada.

| Arquivo | Linhas cobertas/instrumentadas | Linhas | Branches | Sem execução |
|---|---|---:|---:|---:|
| `src/reporting/dashboard/app.js` (estimado) | 0/1186 | 0.0% | - | 1186 |

## pipeline: Pipeline, CLI e catálogo (Python)

12721/12721 linhas (100.0%), 0/27 arquivos sem nenhuma linha executada.

Sem linha ou branch descoberto no baseline.

## control-room: Control Room: servidor HTTP do Hub (Python)

3420/3420 linhas (100.0%), 0/2 arquivos sem nenhuma linha executada.

Sem linha ou branch descoberto no baseline.

## Fora de qualquer medição

Levantado em 2026-12-10 cruzando `git ls-files` com o `files.json` do último
run do `Coverage` (`4fd0aa1`). Todo código versionado de produção que nenhum
coletor mede tem tarefa dona:

| Código | Como roda hoje | Tarefa dona |
|---|---|---|
| Scripts de operação (`tools/ci/*.sh`, `tools/docker/*.sh`) | ShellCheck no CI; rodam nos timers e no contêiner | [COV-13](COV-13-pipeline-container-scale.md) |
| Empacotamento e ícones (`tools/package_linux_archives.sh`, `smoke_linux_package.sh`, `prepare_python_runtime.sh`, `prepare_electron_icons.sh`, `stage_aur_icons.sh`, `icon_sizes.sh`, `generate_brand_assets.sh`) | ShellCheck; o workflow de release roda o pacote | [COV-14](COV-14-devices-simulators.md) |
| Aparelhos Android (`tools/android_device.sh`, `tools/android_emulator.sh`) | ShellCheck; uso manual e pelos agentes | [COV-14](COV-14-devices-simulators.md) |
| Coletores (`tools/coverage/*.sh`) | rodam toda noite no workflow `Coverage`, que reprova se falharem | [COV-02](COV-02-coverage-workflow.md) |
| Lançador `streamworks` (raiz, Python sem extensão) | testes o chamam por subprocesso, que o `pytest-cov` não segue | [COV-06](COV-06-tools.md) |
| Testes instrumentados do Android (`androidTest/`) | job `android-emulator-smoke`, sem coleta | [COV-10](COV-10-android-instrumented.md) |
| Relatório estático (`src/reporting/dashboard/app.js`) | só o Playwright o abre, sem coleta | [COV-11](COV-11-dashboard-js.md) |
| Service worker do PWA (`apps/hub/src/renderer/public/sw.js`) | só no navegador; o Vitest não o carrega | [COV-12](COV-12-e2e-real-backend.md) |
| Fluxos E2E (`apps/hub/e2e/`) | job `hub-e2e` contra `mockBackend.ts`, sem coleta | [COV-12](COV-12-e2e-real-backend.md) |
| Fuzzing (`tools/fuzz/`) | `fuzz.yml`; o harness fica fora do denominador de `tools/` | [COV-15](COV-15-fuzzing.md) |
| Site público (`site/src/`, `site/scripts/check-dist.ts`) | Vitest e build no job `Site público`, sem coleta | [COV-18](COV-18-site-coverage.md) |

Fora por regra, sem tarefa, porque não é código de produção com lógica a
testar:

- entrada que só monta a aplicação: `apps/hub/src/renderer/src/main.tsx`
  (o Vitest do CI também a exclui);
- só tipos: `apps/hub/src/renderer/src/types/index.ts` e os `*.d.ts`;
- configuração de build e de teste: `apps/hub/*.config.{ts,js}`,
  `site/*.config.{ts,mjs}`, `apps/android/**/*.gradle.kts`;
- atalho de desenvolvimento: `apps/android/dev-quick.sh`.

Arquivo novo em `src/`, `tools/`, `apps/hub/src/` ou `apps/android/app/src/main/`
entra sozinho no relatório: o que nenhum teste carrega conta como descoberto
(estimado).
