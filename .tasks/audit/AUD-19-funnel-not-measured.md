---
id: AUD-19
title: "Funil não mede canais, títulos nem fases do validate"
status: Done
assignee: bernardopg
parent: AUD-00
priority: High
milestone: M13
sprint: S00
tags: [audit, alto, pipeline, fase-0]
related_tasks: [AUD-20, COV-15]
last_updated: 2026-12-15
---
## Descrição

**Nível: Alto.** Sem esse funil nenhuma outra correção do S00 pode ser provada: ele é a régua dos benchmarks.

O funil conta URLs. Não existe contagem de canais ou títulos por estágio, nem preflight aprovado por URL, nem tempo de parede de cada fase do validate, nem descarte por host, nem sucesso de playback de VOD. Os títulos distintos do VOD só foram contados por script.

### Evidência

Auditoria de 2026-12-10 no SHA `7490c22`. [M] é medido e [I] é inferido.

- `validation_stages` traz contagens de estágio (http_preflight 29.762, manifest 25.459, active_probe 25.865), não degraus [M].
- `normalize.json` só traz o total da blocklist [M].
- `data/playback-diagnostics` tem uma entrada de VOD [M].

### Impacto

Toda decisão sobre o pipeline é feita sem a métrica que importa ao usuário [M].

### Abordagem correta

Um `funnel.json` por run, em canais (chave do índice) e títulos (`match_key` + ano), com tempo de parede por fase e perdas por motivo. Ele é a fonte dos benchmarks.

## Passos de implementação

- [x] `funnel-<run_id>.json` por run (`src/run_funnel.py`), ao lado do `run-<run_id>.json`, e
      `data/run-state/latest-funnel-<tipo>.json`: fontes, merge, normalize, validação e
      publicação com entrada, saída e perdas por motivo; canais (cards do índice com e
      sem variante ok, e o motivo da maioria); títulos distintos do VOD por (título, ano).
- [x] Tempo de parede por fase: o pipeline já gravava as fases em
      `data/run-progress/<run_id>.json` (a auditoria não as tinha visto); o funil as soma
      por nome (`validate.probes`, `validate.preflight.batch`, `merge.catalog_persist`...).
- [x] Descarte por host no normalize: movido para a AUD-23, que já pede a contagem por
      host e por canal no relatório do normalize.
- [x] Sucesso de playback de VOD no diagnóstico dos clientes. Decidido em 2026-12-15
      implementar aqui, e não mover para a PIPE-08. Cada tentativa vira um evento
      `started` (chegou ao primeiro quadro) ou `failed` (desistiu antes), sem URL nem
      título, com tipo (`live`/`vod`), tempo até o primeiro quadro, classe do erro e
      cliente. Em três partes:
  - [x] Servidor e funil: `POST /api/playback-events` no control-room (bearer de
        aparelho com o escopo padrão `catalog` ou token de controle; rota no gateway
        só com `POST` e 64 KB), soma em `data/playback-stats/<tipo>-<run>.json` com
        id contra contagem dupla e retenção de 90 dias (`src/playback_stats.py`); o
        `publish_to_host.sh` traz os arquivos do host e grava a seção `playback` no
        funil (`run_funnel.py --refresh-playback`).
  - [x] Hub e PWA relatam a abertura de cada reprodução (`lib/playbackReport.ts`):
        uma tentativa por canal ou título aberto, ou por "Tentar novamente", que
        atravessa a troca automática de fonte; `started` no primeiro quadro e
        `failed` quando o Hub desiste, com a classe (`probe_http_<status>`,
        `probe_<erro de rede>`, `sem_url`, `externo`, `dash`, `drm`, `player`).
        Lote no `localStorage`, envio 5 s depois e ao fechar a página. O Hub
        desktop relata ao backend embutido dele; só a PWA chega ao host.
  - [x] Android (celular e TV) relata a abertura de cada reprodução, no fluxo de
        `docs/platforms/android-delivery.md` (`data/PlaybackReport.kt`): a
        tentativa vive no `PlaybackController` (recriar a tela não é outra
        tentativa), `started` no primeiro READY e `failed` no erro que o player
        não recupera, com a classe do Media3 (`io_bad_http_status`...); cliente
        `android` ou `android-tv`; fila em arquivo gravada fora da thread
        principal e envio 5 s depois com o bearer do aparelho. Caixa de TV:
        nada piorou na bancada, e o evento chegou ao host e ao funil
        ([relatório](../../docs/platforms/android-benchmarks.md)). A rota do
        gateway só entrou no ar com o #203.
- [x] CLI `streamworks cli funnel <run_id> [--vod-db] [--stdout]`. O card na aba Operações
      vai com a AUD-33, que reescreve o que a aba lê do host.
- [x] Gerado em todo run: passo `funnel` no `post_publish.sh` (daily e full) e no fim do
      `run_vod_remote.sh` (com o `vod.db`).
- [x] Linha de base gravada na produção em 2026-12-10 (`funnel-<run>.json` dos três runs):
      - daily `48dc5477`: 1.751 fontes → 1.714; 693.064 entradas → 270.895 após dedup →
        230.884 após normalize (39.973 por host bloqueado) → 135.783 válidas (80.384 no
        cofre, 5.534 `dead_http`, 4.299 transitórias, 1.779 no circuito) → 136.603
        publicadas; 118.257 canais, 75.035 com variante ok (36.036 só com variantes em
        descanso); validate 6.802 s, probes 3.296 s, preflight 1.509 s, 2ª passagem
        1.082 s; merge 1.384 s, dos quais 1.135 s em `merge.catalog_persist`.
      - full `2057cb55`: 247.137 → 131.832 válidas (84.466 no cofre, 21.774
        transitórias); validate 23.921 s, probes 14.888 s.
      - VOD `38c9ec76`: 2.472.189 → 626.480 válidas (1.526.844 no prefilter, 208.520 no
        circuito, 75.560 transitórias); 36.277 filmes e 10.077 séries distintos;
        validate 23.883 s.

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [x] Fechamento entrada = saída + perdas por degrau:
      `test_funnel_closes_entrada_equals_saida_plus_perdas` (`tests/test_run_funnel.py`).
      Ele achou contagem dupla do DRM (em `not_tested_reasons` e em `failure_classes`),
      corrigida; no daily real a validação fechava com 284 a mais.
- [x] Cada motivo aparece: `test_build_funnel_accounts_every_stage`, mais testes de
      canais, títulos, fases, CLI, VOD e entradas ruins (12 testes).

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Métricas do funil em canais e títulos | inexistentes | em todo run | `funnel.json` |
| Custo do funil no run | — | < 30 s | tempo do estágio |

- [x] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui.
      Medido em 2026-12-15: `funnel-<run>.json` em todos os 9 runs depois do #103
      (7 dailies e 2 VOD, de `22af809b` a `c208589e`); o passo `funnel` do
      pós-publicação levou de 0 a 1 s nos dailies (`post_publish.steps.funnel` do
      run-state), e o funil do VOD `58cfffd0` com o `vod.db` levou 5,3 s gerado de
      novo no `pipeline-runner`. Meta de 30 s cumprida.
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto. Em cada PR:
      #201 (pytest com cobertura, ruff, mypy, ShellCheck, site), #202 (lint,
      typecheck, Vitest com cobertura, build do Hub), #203 (pytest, ShellCheck) e o
      do Android (`testDebugUnitTest lintDebug assembleDebug assembleRelease`).
- [x] Merge no `main` com o `CI ok` verde: #103 (funil), #201, #202, #203 e o PR
      do Android.

## Notas

- 2026-12-10: implementada no branch `feat/aud-19-run-funnel`, empilhado sobre a AUD-41.
  Fica `To Do` até a AUD-03 ou a AUD-41 sair do WIP (limite de 2). O sucesso de
  playback de VOD nos clientes é o único passo aberto.
- Fase 0 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
