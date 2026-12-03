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

- Scripts shell (`tools/**/*.sh`, `deploy/docker/*.sh`): só ShellCheck, sem
  cobertura de linha. Comportamento crítico (entrypoint do container,
  `tools/ci/*.sh`) deve ser exercido por teste de integração (COV-13).
- Testes instrumentados do Android (`androidTest/`): rodam no job
  `android-emulator-smoke` do CI, sem coleta de cobertura (COV-10).
- Playwright (`apps/hub/e2e/`): roda no job `hub-e2e`, sem coleta de
  cobertura; o dashboard estático só é exercido ali (COV-11, COV-12).
- Fuzzing (`tools/fuzz/`): roda no `fuzz.yml`; o harness fica fora do
  denominador de `tools/` (COV-15).
