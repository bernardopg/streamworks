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
| P2-ANDROID-BUILD-001 | Build / CI | Media | Aberto | Adicionar script/CI Android em serie com `testDebugUnitTest`, `lintDebug --no-daemon`, `assembleDebug`; bloquear execucoes paralelas que corrompam cache Kotlin. |
| P2-ANDROID-CAST-001 | Cast / Compatibilidade | Media | Aberto | Tratar ausencia de Google Cast/Play Services sem ruido, revisar APIs Media3 Cast deprecated e esconder/explicar Cast quando indisponivel. |
| P2-ANDROID-REL-001 | Release | Media | Aberto | Remover defaults fracos de assinatura release local, documentar keystore fora do repo, validar R8/shrink em release e gerar checklist de publicacao. |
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

## Pendencias Ativas - Projeto Geral

| ID | Area | Prioridade | Status | Criterio de conclusao |
| --- | --- | --- | --- | --- |
| P2-TEST-011 | Tests Python/Electron | Media | Aberto | Instalar/rodar `coverage`, publicar percentual real por modulo e elevar cobertura total para 80%+ sem mascarar linhas criticas. |
| P2-ELECTRON-UI-001 | Electron UI / Acessibilidade | Media | Aberto | Revalidar auditoria Electron antiga em estado atual antes de executar; nao assumir achados de 2026-06-01 sem nova captura. |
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
| Cobertura Python/Electron | 80%+ | Pendente de medicao real |

---

## Criterios para Nao Reabrir Tarefa

- Nao marcar logging como concluido sem exportacao testada em device real.
- Nao aceitar melhoria visual sem screenshot antes/depois em phone e pelo menos uma validacao landscape ou tablet/TV quando aplicavel.
- Nao marcar performance como concluida por sensacao; usar `gfxinfo`, logcat e comparativo reproduzivel.
- Nao reabrir rewrite Rust/Go sem benchmark reproduzivel mostrando gargalo estrutural do Python.
- Nao marcar cobertura 80% por estimativa; somente relatorio real vale.
- Todo novo item funcional Android deve entrar com unit test ou `androidTest`, conforme risco.
