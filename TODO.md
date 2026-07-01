<!-- markdownlint-disable MD013 MD029 -->

# TODO.md - Streamworks

Itens pendentes apenas. Historico concluido em [DONE.md](DONE.md). Backlog exploratorio e dependencias em [PLAN.md](PLAN.md).

Estado verificado em 2026-06-16:

- Android: `./gradlew testDebugUnitTest` passou.
- Android: `./gradlew assembleDebug` passou; APK debug atual com ~29 MB.
- Android: `./gradlew lintDebug --no-daemon` passou.
- Runtime Android: APK instalado e aberto no device `ZY225DFMGB`.
- Runtime Android: home exibiu `29272 canais`, `88 fontes`, cache com `1d`.
- Runtime Android: logcat por PID sem crash na abertura, mas com avisos de Cast/Play Services, contenção Coil `DiskLruCache` e `HWUI Image decoding logging dropped`.
- Android observabilidade: `DiagnosticsLogger` e exportacao ZIP implementados; smoke em device criou `events.jsonl` e `streamworks-diagnostics-20260616-155628.zip`.
- Android UI arquitetura: `Screens.kt` reduzido para coordenacao root/catalogo; player, detalhe, sync, barras, conteudo de catalogo e adapters movidos para arquivos coesos com previews leves.
- Android UI home: primeira dobra redesenhada com `HeroCompact`; chips, favoritos e recentes priorizados; hero cinematografico so em tablet HIGH.
- Runtime Android: `dumpsys gfxinfo` registrou 3946 frames, 346 janky frames (8.77%), p50 38 ms, p90 73 ms, p95 101 ms, p99 150 ms.
- Runtime Android: `dumpsys meminfo` registrou PSS total ~240 MB e RSS total ~347 MB apos home carregada.
- Observacao de validacao: Gradle em paralelo pode provocar falha de cache incremental Kotlin (`Storage ... already registered`). Validar Android em serie ou com `--no-daemon`.

---

## Pendencias Ativas - Android

| ID | Area | Prioridade | Status | Criterio de conclusao |
| --- | --- | --- | --- | --- |
| P0-ANDROID-LOG-001 | Observabilidade | Alta | Concluido em 2026-06-16 | `DiagnosticsLogger` persistente em `files/diagnostics/events.jsonl`, ring buffer, timestamps wall-clock/monotonicos e eventos de app, cache, sync, UI, player e crash. |
| P0-ANDROID-LOG-002 | Observabilidade / Suporte | Alta | Concluido em 2026-06-16 | Acao "Exportar diagnostico" no top bar gera ZIP compartilhavel via `FileProvider` com resumo app/build/device, eventos e crashes redigidos. Smoke no device validou arquivo exportado. |
| P0-ANDROID-LOG-003 | Playback / Diagnostico | Alta | Concluido em 2026-06-16 | Player registra play, variante, URL hash, fonte, qualidade, buffering, ready com tempo ate pronto, erro Media3 e fonte marcada como ruim. |
| P1-ANDROID-UI-001 | UI / Organizacao | Alta | Concluido em 2026-06-16 | Primeira dobra da home redesenhada: chips de categoria, favoritos e recentes agora aparecem antes do hero; HeroCompact (16:6.5) substitui HeroCarousel em phones/MID/LOW; hero cinematográfico mantido apenas em tablets HIGH. |
| P1-ANDROID-UI-002 | UI / Arquitetura | Alta | Concluido em 2026-06-16 | `Screens.kt` foi reduzido de 1073 para 212 linhas; `PlayerOverlay`, `ChannelDetailSheet`, `SyncScreen`, top/search bars, conteudo de catalogo e adapters foram extraidos com previews leves e sem alterar comportamento. |
| P1-ANDROID-PERF-001 | Performance UI | Alta | Aberto | Otimizar pipeline de logos/imagens: resize por alvo, placeholders estaveis, limite de concorrencia/cache e medicao; meta inicial: jank <5%, p95 <50 ms na home carregada. |
| P1-ANDROID-TEST-001 | Testes | Alta | Aberto | Criar suite `androidTest`/Compose para smoke da home, busca, filtros, detalhes, player overlay, estado de erro e exportacao de diagnostico. |
| P1-ANDROID-A11Y-001 | Acessibilidade | Alta | Aberto | Auditar TalkBack, content descriptions, semantica de botoes, ordem de foco e alvos de toque 48dp+ para home, busca, cards, player e dialogs. |
| P1-ANDROID-OFFLINE-001 | Catalogo / Offline | Alta | Aberto | Exibir estado offline/stale/partial sync com fontes ok/falhas, idade do cache, retry claro e historico curto da ultima sincronizacao. |
| P2-ANDROID-TV-001 | TV / Controle remoto | Media | Aberto | Validar Leanback/remote: foco visivel, navegacao por D-pad, atalhos, player e rails sem depender de toque. |
| P2-ANDROID-SEC-001 | Rede / Seguranca | Media | Aberto | Revisar `cleartextTrafficPermitted=true`: documentar necessidade IPTV HTTP, preferir allowlist quando viavel e sinalizar fontes inseguras no diagnostico. |
| P2-ANDROID-BUILD-001 | Build / CI | Media | Parcial em 2026-07-01 | Adicionar script/CI Android em serie com `testDebugUnitTest`, `lintDebug --no-daemon`, `assembleDebug`; bloquear execucoes paralelas que corrompam cache Kotlin. Feito: job `android` no `.gitlab-ci.yml` roda `testDebugUnitTest assembleDebug --no-daemon` em serie com cache de SDK/Gradle e artifacts de APK/junit (`b7beea6`, corrigido em `999799a`). Falta: `lintDebug` no job. |
| P2-ANDROID-CAST-001 | Cast / Compatibilidade | Media | Aberto | Tratar ausencia de Google Cast/Play Services sem ruido, revisar APIs Media3 Cast deprecated e esconder/explicar Cast quando indisponivel. |
| P2-ANDROID-REL-001 | Release | Media | Parcial em 2026-07-01 | Remover defaults fracos de assinatura release local, documentar keystore fora do repo, validar R8/shrink em release e gerar checklist de publicacao. Feito (`b7beea6`): removido `.orElse("streamworks")` das senhas — release exige `STREAMWORKS_STORE_PASSWORD/KEY_ALIAS/KEY_PASSWORD` explicitas; keystore regenerado com senha forte fora do repo; `.gitignore` reforcado (`*.db/*.sqlite*`, `app/.gitignore`). Falta: documentar procedimento do keystore, validar R8/shrink em build release e checklist de publicacao. |
| P3-ANDROID-UX-001 | UX Writing | Baixa | Aberto | Padronizar marca e microcopy (`Streamworks` vs `StreamWorks`, fontes, favoritos, ruim, retry) em strings centralizadas. |
| P3-ANDROID-METRICS-001 | Produto | Baixa | Aberto | Definir metricas locais opt-in para uso sem servidor: canais mais abertos, fontes reportadas, tempo medio ate play, falhas por origem e buscas sem resultado. |

---

## Auditoria Android - 2026-06-16

Escopo: revisao estatica e runtime do app Android nativo em Compose/Media3, com foco em UI, organizacao, logs, diagnostico, performance, acessibilidade, build e testabilidade.

### Pontos fortes atuais

- O app ja e standalone: baixa/parseia M3U no dispositivo, cacheia catalogo e exibe catalogo local sem depender obrigatoriamente do backend.
- Base visual acima de scaffold: tema proprio, fontes locais, splash, hero, cards, chips, shimmer, PiP, Cast e atalhos Android.
- Build Android atual esta verde para unit test, lint e assemble debug.
- App abriu em device fisico e mostrou catalogo carregado sem crash na primeira execucao.

### Achados de Alta Prioridade

1. Logging atual nao e suficiente para suporte real.

- `CrashLogger` captura apenas uncaught exceptions em arquivos locais.
- Eventos de sync, rede, parser, player, fallback, Cast, cache e acao do usuario nao entram em um trilho unico.
- Logcat filtrado por tag `Streamworks` ficou vazio na primeira leitura; por PID mostrou ruidos do runtime, mas sem narrativa de produto.
- Impacto: quando uma fonte falha ou o player nao abre, o usuario nao consegue exportar um pacote conclusivo.

2. Primeira dobra da home esta visualmente boa, mas operacionalmente pesada.

- Screenshot runtime: topo claro, hero grande e bonito, porem a lista util aparece depois de um bloco alto.
- Para app de IPTV usado repetidamente, busca, favoritos, recentes e categorias precisam ter prioridade maior que um hero cinematografico permanente.
- Recomendacao: hero compacto/adaptativo ou carrossel menor depois de uma faixa operacional.

3. Performance visual precisa de controle de imagens.

- Logcat mostrou contenção Coil `DiskLruCache` e avisos HWUI de decoding.
- `gfxinfo` mostrou p95 101 ms e p99 150 ms na sessao analisada.
- Recomendacao: limitar tamanho das logos por alvo, estabilizar placeholders, reduzir blur/backdrop quando device for fraco e medir antes/depois.

4. Arquitetura de UI concentrada demais.

- `Screens.kt` tem mais de mil linhas e mistura sync, home, busca, player overlay, detalhes e helpers.
- Isso aumenta risco de regressao visual e dificulta testes Compose.
- Recomendacao: modularizar sem refatorar comportamento no mesmo passo.

### Achados de Media Prioridade

1. Falta validacao instrumentada.

- Existe unit test de logica de catalogo, mas nao ha `androidTest`.
- Recomendacao: smoke tests Compose com dados fake para home, busca, detalhes, player e diagnostico.

2. Estado offline e sincronizacao parcial precisam ficar mais explicitos.

- O catalogo pode ter fontes ok/falhas, cache antigo e rede indisponivel.
- Recomendacao: transformar `SyncProgress` em diagnostico visivel e persistido.

3. Cast aparece como capacidade, mas ambiente pode nao ter modulo Play Services.

- Logcat indicou modulo Cast dynamite ausente.
- Recomendacao: detectar indisponibilidade e reduzir ruido visual/log.

4. Permissao global de HTTP cleartext precisa de decisao explicita.

- IPTV frequentemente depende de HTTP, entao a permissao pode ser pragmatica.
- Mesmo assim, o app deve registrar/expor essa condicao no diagnostico e evitar ampliar superficie sem necessidade.

### Achados de Baixa Prioridade

1. Centralizar strings e polir marca/microcopy.

- A UI usa `StreamWorks` visualmente, enquanto recursos usam `Streamworks`.
- Padronizar evita aspecto inacabado em launcher, atalhos, tela e docs.

2. Criar matriz visual por device profile.

- Phone estreito, tablet, landscape e TV devem ter densidades diferentes.
- Recomendacao: previews por perfil e screenshots de regressao.

---

## Plano de Execucao Recomendado

1. Fazer observabilidade antes de mexer mais no visual.

- Entregaveis: `DiagnosticsLogger`, exportacao de pacote, logs de sync/player/rede/cache e teste de redacao.
- Motivo: qualquer melhoria seguinte fica mensuravel e depuravel.

2. Modularizar UI com snapshots funcionais.

- Entregaveis: dividir `Screens.kt`, criar previews/fakes e preservar comportamento.
- Motivo: reduz risco antes de redesign.

3. Ajustar home para uso diario.

- Entregaveis: primeira dobra mais densa, hero adaptativo, categorias/favoritos/recentes mais acessiveis, validacao por screenshot.
- Motivo: melhora organizacao percebida sem perder identidade.

4. Corrigir performance de logos e medir.

- Entregaveis: resize/cache/limite de concorrencia e comparativo `gfxinfo` antes/depois.
- Motivo: os sinais runtime apontam custo real de imagem.

5. Cobrir com `androidTest`.

- Entregaveis: smoke Compose, acessibilidade basica e player/error states.
- Motivo: estabiliza a evolucao do app.

---

## Pendencias Ativas - Desktop (GUI Tk + App Electron)

Estado verificado em 2026-07-01 (auditoria de implementacao real vs declarada):

- Pipeline GitLab real esta VERDE em `main` (#2645141153), apos serie de correcoes em 2026-07-01: ESLint real no app (antes `ruff-app` nunca tinha funcionado), `pytest-cov` faltante, `git` ausente na imagem python-base, `cd app` duplicado nos jobs node, e `signingConfig` quebrando o job android.
- `P1-DESKTOP-TEST-002` tinha sido declarado concluido sem validar: `VideoPlayer.test.tsx` estava quebrado (mock do `dashjs` com parentese nao fechado derrubava o arquivo inteiro no esbuild). Reescrito em `a9c5a01` e **fechado de verdade ainda em 2026-07-01**: suite de componente completa levou `VideoPlayer.tsx` a 94.85% de linhas (meta era 70%).
- Cobertura Electron re-medida em 2026-07-01 (`app/coverage/coverage-summary.json`): TOTAL 83.1% linhas; `VideoPlayer.tsx` 94.85%, `client.ts` 40.16%, `SettingsPanel.tsx` 59.14%.
- Job `android` adicionado ao `.gitlab-ci.yml` (`testDebugUnitTest` + `assembleDebug --no-daemon`, em serie, cache de SDK/Gradle); ainda sem `lintDebug`.
- Assinatura release Android: fallback fraco de senha removido em `b7beea6` (exige `STREAMWORKS_STORE_PASSWORD/KEY_ALIAS/KEY_PASSWORD` explicitas); keystore regenerado fora do repo; `.gitignore` reforcado.
- Jobs `build-electron` e `release` existem no CI, mas nunca rodaram com tag real: a unica tag (`v1.0.0`, 2026-06-15) precede o CI.

Estado verificado em 2026-06-30 (revisao completa de app desktop, execucao real):

- Python: `ruff check src/iptv_gui.py` passou; `mypy src/iptv_pipeline.py src/iptv_ops.py` passou; `mypy src/iptv_gui.py` falhou com 46 erros; `mypy src/control_room_server.py` falhou com 1 erro.
- Testes Python: `pytest tests/ -q` -> 314 passaram, 1 falhou de forma intermitente (`test_predictive_failures.py::test_validate_playlist_writes_prediction_report_playlist_and_validation_json`, falhou em 3 de 4 execucoes consecutivas na mesma maquina).
- Cobertura Python real (`coverage report --include="src/*"`): TOTAL 54%. `control_room_server.py` 37%, `iptv_ops.py` 25%, `iptv_pipeline.py` 70%, `iptv_qos.py` 89%, `iptv_predictive.py` 86%, `iptv_live.py` 83%.
- Electron/React: `npm run typecheck` limpo (tsc --noEmit, main+web); `npx vitest run` -> 15 arquivos, 36 testes, todos verdes.
- Cobertura Electron real (`app/coverage/coverage-summary.json`): `VideoPlayer.tsx` em 0% (maior componente do app, 1053 linhas, lógica de fallback HLS/MPEG-TS/DASH/nativo); `client.ts` 45%; `SettingsPanel.tsx` 59%.
- Nao existe pipeline de CI configurado (`.github/workflows/` e `.gitlab-ci.yml` ausentes) apesar do remoto real ser GitLab (`origin` = `gitlab.com/bernardopg/streamworks`). Toda validacao hoje depende de execucao manual e disciplina do operador.
- Nao existe bot de atualizacao de dependencias (Dependabot/Renovate) para `app/package.json` nem para `pyproject.toml`/`requirements-dev.txt`.

### Decisoes de Arquitetura (tomadas nesta revisao)

| Decisao | Escolha | Motivo |
| --- | --- | --- |
| Plataforma de CI | **GitLab CI nativo** (`.gitlab-ci.yml`) | O remoto real do projeto e GitLab; GitHub Actions nunca dispararia. GitLab CI cobre lint, typecheck, testes com cobertura, build Electron e cache nativo por branch/lockfile sem ferramenta externa. |
| Bot de dependencias | **Renovate** (`renovate.json`) | Host-agnostic (funciona em GitLab e GitHub), cobre `npm` e `pip` no mesmo bot com um unico arquivo de config — mais versatil que Dependabot, que e GitHub-only. |
| Hooks locais | **pre-commit** (`.pre-commit-config.yaml`) | Padrao universal e independente do host de CI; roda `ruff`, `ruff format --check` e `mypy` (arquivos staged) antes do commit, evitando que o P0 de tipagem desta revisao se repita. |
| Meta de cobertura | **Ratchet (nunca regressao)** por modulo, em vez de salto fixo para 80% | O alvo estatico de 80% ja constava do projeto e nunca foi atingido nem medido; um piso por modulo que so sobe (nunca cai abaixo do baseline real medido nesta revisao) e mensuravel a cada MR e evita otimizar so os modulos faceis. |
| Duas superficies desktop (Tk GUI vs Electron) | **Manter as duas, com contrato de papel explicito**, sem fundir | Tk GUI = cockpit operacional (pipeline, automacao, config); Electron = app de consumo (navegacao/playback). Fundir teria custo e risco altos para ganho baixo; documentar o criterio de escolha resolve a ambiguidade real sem reescrita. |
| Presets de performance duplicados | **Extrair para modulo compartilhado, servido via `/api/presets`** | Hoje `build_runtime_presets()` so existe em `iptv_gui.py`; o Electron ja consome `/api/presets` do backend. Centralizar a logica elimina drift de comportamento entre as duas GUIs para o mesmo hardware. |
| Empacotamento/distribuicao | **Job de release no GitLab CI usando o `electron-builder` ja configurado** (target AppImage) | `app/package.json` ja declara `build.linux.target: AppImage`; falta apenas o job de CI que gera o artefato em tags, sem introduzir ferramenta nova. |

### Tabela de Pendencias

| ID | Area | Prioridade | Status | Criterio de conclusao |
| --- | --- | --- | --- | --- |
| P0-DESKTOP-TEST-001 | Testes / Determinismo | Alta | **Concluído em 2026-06-30** | `test_validate_playlist_writes_prediction_report_playlist_and_validation_json` passa em 20 execucoes consecutivas; fixado `today_str()` via monkeypatch no teste (`monkeypatch.setattr(iptv_pipeline, \"today_str\", lambda: \"2026-05-28\")`) eliminando dependencia do relogio real. |
| P0-DESKTOP-TYPE-001 | Tipagem / GUI Tk | Alta | **Concluído em 2026-06-30** | `mypy src/iptv_gui.py` passa sem erros (era 46); corrigidos: `_WorkerMixin` com atributos tipados (Protocol-style), `_help_window` declarado no `__init__`, `apply_theme()` aceita `tk.Tk | tk.Toplevel`, `PhotoImage.subsample(4)` unario, `partial` no lugar de lambdas, `DEFAULT_GUI_SETTINGS: dict[str, Any]`, `messagebox.showerror/askyesno parent=self._settings_window or self.root`. |
| P0-DESKTOP-TYPE-002 | Tipagem / Control Room | Alta | **Concluído em 2026-06-30** | `mypy src/control_room_server.py` passa sem erros (era 1); corrigido: `control_room_url: str` anotado, `Mapping` importado e usado no retorno de `launch_kodi` para compatibilidade covariante com `dict[str, str]`. |
| P0-DESKTOP-OPS-001 | Robustez / Control Room | Alta | **Concluído em 2026-06-30** | `_on_serve_toggle()` na GUI Tk detecta porta 8472 ja em uso via `socket.connect_ex(('127.0.0.1', port))`; mostra mensagem clara sugerindo abrir no navegador (já rodando via Electron) em vez de falhar silenciosamente; método `_port_in_use` estático e reutilizável. |
| P1-DESKTOP-CI-001 | CI/CD | Alta | **Concluído em 2026-06-30; validado em 2026-07-01** | `.gitlab-ci.yml` com stages lint (ruff/eslint), typecheck (mypy/tsc), test (pytest/vitest --cov), build (electron-builder AppImage), release (tag v*); cache por lockfile; artifacts cobertura. Pipeline real verde em `main` (#2645141153) apos correcoes de 2026-07-01 (ESLint real, pytest-cov, git na imagem, signingConfig android). |
| P1-DESKTOP-CI-002 | Dependencias / Supply chain | Alta | **Concluído em 2026-06-30** | `renovate.json` configurado: schedule 02:00 dias uteis; agrupa patch/minor Python (pytest,ruff,mypy,coverage) + npm devDeps com automerge PR; major separado sem auto-merge; Electron/runtime conservador. |
| P1-DESKTOP-CI-003 | Qualidade local | Media | **Concluído em 2026-06-30** | `.pre-commit-config.yaml`: ruff/ruff-format (--fix), mypy (staged), prettier (app/), trailing-whitespace/eof/yaml/json/toml/merge-conflict checks. `pre-commit install` habilita.
| P1-DESKTOP-TEST-002 | Testes / Electron player | Alta | **Concluído em 2026-07-01** | `VideoPlayer.tsx` com cobertura de linha >= 70% (baseline 0%). Medido: **94.85% linhas / 84.36% branches** via `vitest run --coverage` (suite 16 arquivos / 87 testes, todos verdes; total `app/src` 83.1% linhas). Testes de componente com mocks instrumentados (`vi.hoisted`) de `hls.js`/`mpegts.js`/`dashjs` cobrindo: fallback `mpegts -> hls -> nativo`, `detectKindFromContentType` sobrepondo extensao (`.ts` + `video/mp4` -> nativo), DASH direto -> proxy -> aviso DRM, mensagens HTTP 401/403/404/406/410/418/500/503 e codigos de rede (timeout/refused/dns/reset/tls), modo mpv (ok/falha/sem Electron), fontes alternativas no erro, atalhos (Esc/M/F/setas/espaco/?), drawer com variantes, seletor de qualidade HLS, focus trap. Historico: fora declarado concluido sem validar (teste nem compilava); corrigido em `a9c5a01` e fechado de verdade nesta data. |
| P1-DESKTOP-TEST-003 | Cobertura / Control Room | Alta | Aberto | `control_room_server.py` com cobertura de linha >= 65% (baseline 37%); priorizar `do_POST`/`do_GET`, autenticacao por token (`_authorized_mutation`), proxy HLS e endpoints Kodi. |
| P1-DESKTOP-TEST-004 | Cobertura / Ops | Alta | Aberto | `iptv_ops.py` com cobertura de linha >= 55% (baseline 25%); priorizar `run_full_validation`, integracao systemd/cron e `launch_kodi`/`launch_player`. |
| P2-DESKTOP-ARCH-001 | Arquitetura / GUI Tk | Media | Aberto | Editor de perfis (`_build_profiles_editor_tab`, ~380 linhas de closures) extraido para classe propria (`ProfilesEditor`) em modulo separado, testavel isoladamente sem instanciar `IptvGUI` completo. |
| P2-DESKTOP-ARCH-002 | Arquitetura / Presets | Media | Aberto | `build_runtime_presets()` movido para modulo compartilhado consumido tanto por `iptv_gui.py` quanto por `/api/presets` em `control_room_server.py`; Electron e Tk GUI passam a mostrar os mesmos presets para o mesmo hardware. |
| P2-DESKTOP-ARCH-003 | Arquitetura / Tema | Baixa | Aberto | Paleta de cores movida para fonte unica estruturada (ex.: modulo Python ou `theme.json`) consumida por `iptv_gui.py`, `webui/styles.css` (via geracao) e relatorios HTML; `test_visual_theme_contract.py` passa a validar parsing real em vez de substring solta. |
| P2-DESKTOP-OPS-002 | Robustez / Conflito de porta | Media | Aberto — mitigado | Tratar o caso de Tk GUI e Electron tentando iniciar `control_room_server.py` na mesma porta simultaneamente: checar `/api/status` antes de subir um novo processo e reaproveitar o servidor ja ativo quando responder. Ja mitigado por P0-DESKTOP-OPS-001 (checagem de porta via `connect_ex` + oferta de abrir no navegador); falta apenas confirmar via HTTP `/api/status` que o processo na porta e de fato o control room. |
| P2-DESKTOP-DOC-001 | Documentacao | Baixa | Aberto | `docs/GUI.md` e `README.md` ganham secao explicita "Quando usar GUI Tk vs App Electron" com o criterio de escolha (operacao/pipeline vs. consumo/playback). |
| P3-DESKTOP-PKG-001 | Distribuicao | Baixa | Implementado, nao validado | Job `release` no `.gitlab-ci.yml`, disparado por tag (`v*`), gera AppImage via `electron-builder` ja configurado e publica como release/artefato do GitLab. Jobs `build-electron` e `release` ja existem no CI desde 2026-06-30, mas nunca rodaram com tag real (unica tag `v1.0.0` e de 2026-06-15, anterior ao CI). Concluir somente apos push de tag `v*` com pipeline verde publicando o AppImage. |

### Plano de Execucao Recomendado

1. Estabilizar o que ja existe antes de expandir.

- Entregaveis: P0-DESKTOP-TEST-001, P0-DESKTOP-TYPE-001, P0-DESKTOP-TYPE-002, P0-DESKTOP-OPS-001.
- Motivo: hoje mypy e o teste de predicao falham porque nada os executa automaticamente; corrigir antes de ligar CI evita que o pipeline ja nasca vermelho.

2. Ligar a rede de seguranca (CI + dependencias + hooks).

- Entregaveis: P1-DESKTOP-CI-001, P1-DESKTOP-CI-002, P1-DESKTOP-CI-003.
- Motivo: sem isso, qualquer correcao futura pode regredir sem ninguem notar — e a causa raiz de todos os achados desta revisao.

3. Fechar os maiores buracos de cobertura.

- Entregaveis: P1-DESKTOP-TEST-002, P1-DESKTOP-TEST-003, P1-DESKTOP-TEST-004.
- Motivo: `VideoPlayer.tsx`, `control_room_server.py` e `iptv_ops.py` sao os componentes com mais logica condicional e menos rede de protecao; sao onde bugs de producao apareceriam primeiro.

4. Reduzir duplicacao estrutural entre as duas superficies.

- Entregaveis: P2-DESKTOP-ARCH-001, P2-DESKTOP-ARCH-002, P2-DESKTOP-ARCH-003.
- Motivo: elimina drift de comportamento/tema entre Tk GUI e Electron sem exigir reescrever nenhuma das duas.

5. Fechar lacunas operacionais e de distribuicao.

- Entregaveis: P2-DESKTOP-OPS-002, P2-DESKTOP-DOC-001, P3-DESKTOP-PKG-001.
- Motivo: polimento final — evita confusao de porta ocupada, deixa claro qual app usar, e prepara o projeto para distribuir builds versionadas.

---

## Pendencias Ativas - Projeto Geral

| ID | Area | Prioridade | Status | Criterio de conclusao |
| --- | --- | --- | --- | --- |
| P2-TEST-011 | Tests Python/Electron | Media | Aberto — detalhado em P1-DESKTOP-TEST-002/003/004 | Cobertura real medida nesta revisao (Python 54%, Electron `VideoPlayer.tsx` 0%); metas por modulo com ratchet substituem o alvo generico de 80%. |
| P2-ELECTRON-UI-001 | Electron UI / Acessibilidade | Media | Aberto | Revalidar auditoria Electron antiga em estado atual antes de executar; nao assumir achados de 2026-06-01 sem nova captura. Ver tambem `Pendencias Ativas - Desktop` para achados de arquitetura/tipagem/cobertura verificados em 2026-06-30. |
| P4-IMP-015 | Performance backend | Baixa / condicionada | Adiado por evidencia | So iniciar rewrite Rust/Go se validacoes recorrentes de 100k+ streams provarem gargalo estrutural do Python via benchmark/cProfile. |
| P4-AUDIT-003 | Seguranca | Condicionada | Depende de distribuicao publica | Contratar auditoria externa antes de distribuicao publica/producao com terceiros. |

---

## Metricas

| Metrica | Alvo | Status em 2026-06-16 |
| --- | --- | --- |
| Android unit tests | Verde | `testDebugUnitTest` passou |
| Android lint | Verde | `lintDebug --no-daemon` passou |
| Android debug build | Verde | `assembleDebug` passou |
| Android runtime smoke | Abre sem crash | Passou em `ZY225DFMGB` |
| Android jank home | <5% | 8.77% medido; abrir `P1-ANDROID-PERF-001` |
| Android p95 frame | <50 ms | 101 ms medido; abrir `P1-ANDROID-PERF-001` |
| Android memoria home | Baseline registrado | PSS ~240 MB / RSS ~347 MB |
| Logs exportaveis | Pacote completo | Implementado; ZIP validado em device |
| Android UI tests | Smoke Compose | Pendente; `P1-ANDROID-TEST-001` |
| Cobertura Python/Electron | 80%+ | Substituido por ratchet por modulo (ver tabela abaixo); alvo generico nunca foi medido nem atingido |
| Cobertura `src/*` (Python) | Ratchet, nunca abaixo do baseline | 54% total medido em 2026-06-30 (`control_room_server.py` 37%, `iptv_ops.py` 25%, `iptv_pipeline.py` 70%, `iptv_qos.py` 89%, `iptv_predictive.py` 86%, `iptv_live.py` 83%) |
| Cobertura Electron (`app/src`) | Ratchet, nunca abaixo do baseline | Re-medido em 2026-07-01 (pos P1-DESKTOP-TEST-002): TOTAL 83.1% linhas; `VideoPlayer.tsx` **94.85%** (era 0%), `client.ts` 40.16% (era 45% — investigar regressao ou mudanca de metrica), `SettingsPanel.tsx` 59.14% |
| mypy `src/iptv_gui.py` | 0 erros | **CONCLUÍDO 2026-06-30** — `Success: no issues found` após tipar `_WorkerMixin`, `apply_theme(tk.Tk \| tk.Toplevel)`, `_apply_window_icon`, `_help_window`, `partial` em lambdas, `DEFAULT_GUI_SETTINGS: dict[str, Any]`, e `messagebox.showerror(parent=self._settings_window or self.root)` |
| mypy `src/control_room_server.py` | 0 erros | **CONCLUÍDO 2026-06-30** — `Success: no issues found` após tipar `control_room_url: str`, `state: Mapping[str, object]`, e importar `Mapping` de `collections.abc` |
| Estabilidade `test_predictive_failures.py` | 20/20 execucoes verdes | **CONCLUÍDO 2026-06-30** — fixado `today_str()` via `monkeypatch` no teste; 20/20 verdes consecutivos (`for i in $(seq 20); do pytest tests/test_predictive_failures.py -q || break; done`) |
| CI configurado (GitLab CI) | Existe e roda em MR/main | **VERDE em 2026-07-01** — pipeline #2645141153 em `main` com todos os stages (lint, typecheck, test, android, build) apos correcoes de 2026-07-01 |
| Bot de dependencias (Renovate) | Ativo cobrindo npm + pip | Ausente em 2026-06-30; abrir `P1-DESKTOP-CI-002` |

---

## Criterios para Nao Reabrir Tarefa

- Nao marcar logging como concluido sem exportacao testada em device real.
- Nao aceitar melhoria visual sem screenshot antes/depois em phone e pelo menos uma validacao landscape ou tablet/TV quando aplicavel.
- Nao marcar performance como concluida por sensacao; usar `gfxinfo`, logcat e comparativo reproduzivel.
- Nao reabrir rewrite Rust/Go sem benchmark reproduzivel mostrando gargalo estrutural do Python.
- Nao marcar cobertura 80% por estimativa; somente relatorio real vale.
- Todo novo item funcional Android deve entrar com unit test ou `androidTest`, conforme risco.
- Nao marcar `P0-DESKTOP-TEST-001` como concluido sem rodar o teste 20x consecutivas e colar a saida real (nao "passou uma vez").
- Nao marcar `P0-DESKTOP-TYPE-001`/`P0-DESKTOP-TYPE-002` como concluido sem colar a saida completa de `mypy` mostrando `Success: no issues found`.
- Nao marcar cobertura desktop (Python `src/*` ou Electron `app/src`) como melhorada sem comparar o relatorio novo contra o baseline de 2026-06-30 registrado nesta tabela — regressao em qualquer modulo bloqueia o merge.
- Nao marcar `P1-DESKTOP-CI-001` como concluido sem um MR real disparando o pipeline no GitLab e todos os stages verdes.
- Todo novo item funcional desktop (GUI Tk ou Electron) deve entrar com teste automatizado (pytest ou vitest) proporcional ao risco, seguindo o padrao ja usado no restante do projeto.
- **P0-DESKTOP-TEST-001 CONCLUÍDO 2026-06-30** — 20/20 execucoes verdes consecutivas registradas.
- **P0-DESKTOP-TYPE-001 CONCLUÍDO 2026-06-30** — `mypy src/iptv_gui.py` = `Success: no issues found`.
- **P0-DESKTOP-TYPE-002 CONCLUÍDO 2026-06-30** — `mypy src/control_room_server.py` = `Success: no issues found`.
- **P0-DESKTOP-OPS-001 CONCLUÍDO 2026-06-30** — `_on_serve_toggle()` com `_port_in_use()` via `socket.connect_ex`; mensagem clara quando porta ocupada; mypy limpo.
- **P1-DESKTOP-CI-001 CONCLUÍDO 2026-06-30, VALIDADO 2026-07-01** — `.gitlab-ci.yml` stages lint/typecheck/test/build/release; cache por lockfile; artifacts cobertura; pipeline real verde em `main` (#2645141153).
- **P1-DESKTOP-TEST-002 CONCLUÍDO 2026-07-01** — `VideoPlayer.tsx` 94.85% linhas / 84.36% branches via `vitest run --coverage` (87 testes verdes); antes houve conclusao falsa (teste nem compilava — mock dashjs), corrigida em `a9c5a01`.
- **P1-DESKTOP-CI-002 CONCLUÍDO 2026-06-30** — `renovate.json` schedule 02:00 dias úteis; agrupa patch/minor Python+npm com automerge; major separado; Electron/runtime conservador.
- **P1-DESKTOP-CI-003 CONCLUÍDO 2026-06-30** — `.pre-commit-config.yaml`: ruff/ruff-format (--fix), mypy (staged), prettier (app/), trailing-whitespace/eof/yaml/json/toml/merge-conflict checks. `pre-commit install` habilita.
