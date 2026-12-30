# Backlog organizado e plano de ação

Consolidado em 2026-12-04 a partir de tudo que estava pendente: as tarefas
de `.tasks/`, o `TODO.md` local (planos MEM, CFG-LIVE, IOS, ATV, D, PERF,
HUB-DIST e U) e as notas da [SITE-01](site/SITE-01-player-screenshots.md).
Método, Definition of Ready/Done e rituais em [PLANNING.md](PLANNING.md);
milestones em [ROADMAP.md](ROADMAP.md).

## Onde cada pendência foi parar

| Origem (backlog local) | Tarefa | Observação |
| --- | --- | --- |
| ATV1 (minSdk 25) | [ATV-01](android/ATV-01-api24-compat.md) | piso baixado para **24** (Android 7.0), não 25 |
| ATV2 | [ATV-03](android/ATV-03-tv-mode-focus.md) | |
| ATV3 | [ATV-04](android/ATV-04-detail-sheet-focus.md) | reproduzido também no emulador |
| ATV4 | [ATV-05](android/ATV-05-tv-home.md) | ampliado para layout 10-foot completo |
| ATV5 | [ATV-07](android/ATV-07-sync-timeout.md) | |
| ATV6 | [ATV-08](android/ATV-08-weak-hw-playback.md) | |
| ATV7 | [ATV-09](android/ATV-09-perf-memory-1gb.md) | com Baseline Profile |
| ATV8 | [ATV-02](android/ATV-02-emulator-ci-gate.md), [ATV-12](android/ATV-12-distribution-android7.md) | decisão tomada: APK único |
| ATV9 | [ATV-10](android/ATV-10-tls-android7.md) | inclui a ISRG Root X1 (ausente no 7.0/7.1.0) |
| — (novo) | [ATV-06](android/ATV-06-tv-player-remote.md), [ATV-11](android/ATV-11-search-settings-dpad.md) | player e telas de texto com o controle |
| — (pedido de 2026-12-04) | [UX-00](android/UX-00-android-premium-design.md) e [UX-01](android/UX-01-audit-baseline.md) a [UX-11](android/UX-11-accessibility.md) | design premium e desempenho do celular, mesmo design system da TV |
| MEM-2 (resto) | [PIPE-01](pipeline/PIPE-01-vod-streaming-spill.md) | |
| MEM-3 | [PIPE-02](pipeline/PIPE-02-merge-memory-diet.md) | |
| MEM-5 | [PIPE-03](pipeline/PIPE-03-vod-sources-split.md) | |
| MEM-4 (cadência) | [PIPE-04](pipeline/PIPE-04-cadence-global-lock.md) | tuning de workers e memória continua local |
| V3-PREFLIGHT, D5, R10 | [PIPE-05](pipeline/PIPE-05-preflight-fairness.md) | unificadas |
| D6 | [PIPE-06](pipeline/PIPE-06-source-cost-policy.md) | |
| D7 | [PIPE-07](pipeline/PIPE-07-catalog-persist-cost.md) | |
| D8 | [PIPE-08](pipeline/PIPE-08-consumption-quality.md) | |
| CFG-LIVE itens 1–8 | [CFG-01](config/CFG-01-env-inventory-catalog.md) a [CFG-07](config/CFG-07-docs-e2e-demo.md) | entrega 1 já no `main` |
| IOS3 (subitens) | [HUB-01](hub/HUB-01-safari-live-cold-start.md) | |
| IOS1, IOS2, IOS4 (validação manual) | [HUB-02](hub/HUB-02-ios-manual-validation.md) | |
| SITE-01 (nota do player) | [HUB-03](hub/HUB-03-live-validating-origin.md) | bug de playback |
| HUB-DIST-AUTOUPDATE | [HUB-04](hub/HUB-04-auto-update.md) | feed agora no GitHub, não no GitLab |
| HUB-DIST-FLATPAK | [HUB-05](hub/HUB-05-flatpak.md) | |
| HUB-DIST-PLATFORMS | [HUB-06](hub/HUB-06-windows-macos.md) | |
| U5-TS-7, HUB-PERF-REVALIDATE | [HUB-07](hub/HUB-07-typescript-7.md) | bloqueada por dependência externa |
| T2-* (Hub) e T3-* (Android) | [COV-07](testing/COV-07-hub-react.md), [COV-09](testing/COV-09-android-unit.md), [COV-10](testing/COV-10-android-instrumented.md) | substituídas pelo épico de cobertura |

Ficam **só no backlog local**, por envolverem homelab, fontes reais ou
produção: medir o pico de memória da próxima full depois do MEM-2,
zram/cgroups, reativar e classificar lotes de fontes, observar os ciclos
diários (PERF-OBSERVE-DAILY), o rollout acompanhado (D3) e a linha de base
instrumentada (D4), a porta do servidor no Tailscale e o backlog da caixa de
referência. Quando uma dessas medições pedir mudança de código, a mudança
vira tarefa aqui, sem os dados de produção.

## Revisão de 2026-12-09

A conferência crítica do catálogo (navegador, iPhone, Safari no simulador e
Electron) abriu duas áreas e dois milestones: `catalog/` (M9, catálogo único
classificado e em produção) e `ops/` (M10, operação contínua e observável).
O que a branch `feat/classificacao-familias` já entrega está no checklist de
[CAT-01](catalog/CAT-01-merge-and-deploy.md); o que ficou de fora virou
CAT-02 a CAT-08, OPS-01 a OPS-05, HUB-08, HUB-09 e COV-17. Toda tarefa aberta
ganhou sprint (S02 a S12) e milestone.

Prioridade nova: **M9 antes de M4** enquanto a classificação não estiver em
produção, porque catálogo errado é catálogo perdido para quem assiste. O
item 1 abaixo continua valendo para bug de playback.

## Revisão de 2026-12-10

O dono abriu duas frentes de distribuição: app nativo para iOS por sideload
(área `ios/`, M11, épico [IOS-00](ios/IOS-00-native-ios-sideload.md)) e app
para TV Samsung com Tizen (área `tizen/`, M12, épico
[TZN-00](tizen/TZN-00-samsung-tv-tizen.md)). Entram depois do M3, nos
sprints S13 e S14, sem mexer na prioridade de catálogo e Android.

## Revisão de 2026-12-10

Uma auditoria crítica dos pipelines (canais, VOD, metadados, addons,
operação e entrega) mediu onde o resultado se perde. Só 27% dos filmes
distintos chegam ao Cinema, 34% do pool linear nunca é testado e o Hub e o
Android veem catálogos diferentes. Os 40 defeitos viraram a área `audit/`,
o milestone M13, o épico [AUD-00](audit/AUD-00-pipeline-remediation.md) e o
sprint [S00](sprints/S00.md). Por decisão do dono, o S00 passa na frente do
S02. O raciocínio está em
[pipeline-audit-2026-12-10.md](../docs/architecture/pipeline-audit-2026-12-10.md).

Tarefas antigas que a auditoria toca seguem abertas e são ligadas por
`related_tasks`: PIPE-05 (AUD-01, AUD-05), PIPE-02 e PIPE-07 (AUD-24),
PIPE-03 (AUD-29), PIPE-01 (AUD-37), CAT-02 (AUD-06, AUD-15, AUD-39), CAT-06
(AUD-18, AUD-39), ADD-07 e ADD-08 (AUD-32) e CFG-02 (AUD-36).

## Prioridade

A regra do [PLANNING.md](PLANNING.md) vale: risco de quebrar o playback ou
perder o catálogo primeiro; depois, o que mais acha bug real por hora. O
pedido do dono de 2026-12-04 coloca o app Android (TV e celular) como a
frente de produto do momento.

1. **Playback quebrado hoje.** ATV-04 (não dá para tocar um canal pela TV)
   e HUB-03 (ao vivo do Hub parado em "Validando origem").
2. **Piso de compatibilidade, foco e linha de base.** ATV-01 a ATV-03 e
   UX-01: sem eles nada é testável nem comparável.
3. **Design system.** UX-02 e UX-03 antes de qualquer tela nova, para a TV
   e o celular não serem desenhados duas vezes.
4. **Modo conectado na TV.** ATV-07 e ATV-10.
5. **Medição de qualidade em andamento.** COV-01 a COV-03 (sprint S01).
6. **Telas novas.** UX-04 com ATV-05 (tela inicial), UX-05 (navegação),
   UX-06 (detalhes), UX-08 com ATV-06 (player), UX-07 com ATV-11 (busca).
7. **Memória do pipeline.** PIPE-01 a PIPE-03. Sobe para o item 1 se uma run
   de produção morrer por falta de memória.
8. **Desempenho e distribuição do app.** UX-10, ATV-08, ATV-09, UX-09,
   UX-11 e ATV-12.
9. **Lacunas de cobertura** (COV-04 a COV-11) e **tempo de validação**
   (PIPE-04 a PIPE-08).
10. **Configuração ao vivo** (CFG-01 a CFG-07).
11. **Hub e PWA** (HUB-01, HUB-02, HUB-04 a HUB-07) e **testes de sistema**
    (COV-12 a COV-16).

## Dependências

```text
ATV-01 ─┬─ ATV-02
        ├─ ATV-03 ─┬─ ATV-04 ─────────────┐
        │          └─ ATV-11              │
        └─ ATV-10                          │
UX-01 ── UX-02 ─┬─ UX-03 ─┬─ UX-04 + ATV-05 ─┬─ UX-05
                │         └─ UX-06 (com ATV-04)
                ├─ UX-08 + ATV-06 ── ATV-08
                ├─ UX-07 + ATV-11
                └─ UX-09, UX-11
UX-10 ── ATV-09
ATV-07 (independente)
tudo de M4 ── ATV-12 (release)

PIPE-01 ─┬─ PIPE-02 ── PIPE-07
         └─ PIPE-03 ── PIPE-04
PIPE-05 ── PIPE-06          PIPE-08 (independente)

CFG-01 ─┬─ CFG-02 ─┬─ CFG-03
        │          └─ CFG-07
        └─ CFG-06   CFG-04 ── CFG-05

COV-01 ── COV-02 ── COV-03 ── COV-04..COV-11 ── COV-12..COV-16

CAT-02 ── IOS-01 ── IOS-02 ── IOS-03 ── IOS-04 ── IOS-05
TZN-01 ── TZN-02 ─┬─ TZN-03 ─┐
                  └─ TZN-04 ─┴─ TZN-05 ── TZN-06 ── TZN-09
TZN-07 ── TZN-08 ────────────────┘
```

## Plano por sprint

Cada sprint tem duas semanas e no máximo duas tarefas `In Progress` ao mesmo
tempo: uma de produto e uma de qualidade. As datas a partir do S02 são
proposta; o planning de cada sprint confirma.

| Sprint | Datas | Meta | Produto | Qualidade |
| --- | --- | --- | --- | --- |
| S01 | 2026-12-03 a 12-16 | Cobertura medida e publicada; Android 7+ no `main` | ATV-01 e UX-01 (fora do compromisso); OPS-01, OPS-02, OPS-03, OPS-05, CAT-03, CAT-08, HUB-03 e HUB-09 (adiantadas) | COV-01, COV-02, COV-03 |
| S02 | 2026-12-17 a 12-30 | Catálogo único no `main` e em produção; canal tocando com o controle | CAT-01, ATV-04, ATV-02, HUB-08 | — |
| S03 | 2026-12-31 a 2027-01-13 | Android no índice único; design system v2 | CAT-02, UX-01, ATV-11, UX-02, UX-03 | COV-09 |
| S04 | 2027-01-14 a 01-27 | Tela inicial nova | ATV-05, ADD-09, UX-04, UX-05, CAT-04 | COV-04, COV-17 |
| S05 | 2027-01-28 a 02-10 | Detalhes, player e busca no padrão novo | ATV-06, ADD-05, UX-06, UX-07, UX-08, CAT-05 | COV-05 |
| S06 | 2027-02-11 a 02-24 | App rápido em aparelho modesto e release Android 7+ | ATV-09, SITE-01, UX-09, UX-10, UX-11, ATV-08, ATV-12 | COV-06 |
| S07 | 2027-02-25 a 03-10 | Pipeline em memória limitada; índice leve no host | PIPE-01, PIPE-02, PIPE-03, CAT-06 | COV-07, COV-08 |
| S08 | 2027-03-11 a 03-24 | Cadência, preflight e custo de catálogo | PIPE-04, PIPE-05, PIPE-07, CAT-07 | COV-10, COV-11, COV-18 |
| S09 | 2027-03-25 a 04-07 | Configuração ao vivo, primeira metade | CFG-01, CFG-02, CFG-03, PIPE-06, PIPE-08, OPS-04 | — |
| S10 | 2027-04-08 a 04-21 | Configuração ao vivo, segunda metade; Safari e iPad | CFG-04..07, HUB-01, HUB-02 | — |
| S11 | 2027-04-22 a 05-05 | Debrid, torrent e servidores remotos; distribuição do Hub | ADD-07, ADD-08, ADD-10, ADD-14, HUB-04, HUB-05 | — |
| S12 | 2027-05-06 a 05-19 | App completo testado de verdade | ADD-11, ADD-13, HUB-06, HUB-07 | COV-12..16 |
| S13 | 2027-01-11 a 01-24 | App iOS por sideload | IOS-01, IOS-02, IOS-03, IOS-04 | — |
| S14 | 2027-01-11 a 01-24 | App na TV Samsung; validação do iOS | TZN-01..09, IOS-05 | — |

Se uma run de produção morrer por falta de memória, PIPE-01 entra no sprint
corrente no lugar da tarefa de produto.

## Plano de ação detalhado: próximos passos

### 1. Fechar ATV-01 (S01)

1. Conferir o PiP num aparelho API 26+ (HOME durante a reprodução).
2. Build release com R8 instalado no emulador API 24: abre e toca um canal.
3. Gates do Android e dos docs (`site`: `npm test` e `npm run build`).
4. PR `feat(android): instalar no Android 7.0 (minSdk 24)`; merge com o
   `CI ok` verde; ATV-01 vai para `Done`.

### 2. UX-01: linha de base (S01/S02)

1. Capturas de todas as telas em celular, tablet e TV (sem dado real).
2. Build release no Moto G7 e na caixa: abertura a frio, rolagem da tela
   inicial (`gfxinfo framestats`) e PSS; registrar no documento de design.
3. Inventário de componentes atuais para o UX-02.

### 3. ATV-02: emulador e gate (S02)

1. Feito: `tools/android_device.sh` e a skill
   [`streamworks-android-devices`](../.agents/skills/streamworks-android-devices/SKILL.md)
   (Moto G7 e caixa MXQ; USB > rede > emulador; um emulador por vez).
2. Teste instrumentado de smoke com catálogo sintético
   (`androidTest/.../TvSmokeTest.kt`): abre, foca, abre a ficha.
3. Matriz no `android-emulator-smoke`: API 34 `default` + API 24
   `android-tv`, a segunda não bloqueante por uma semana.

### 4. ATV-03: modo TV e foco (S02)

1. `ui/TvFocus.kt`: `isTelevision`, `FormFactor`, `LocalFormFactor` e
   `TvFocusIndication` (escala, contorno e véu só em `graphicsLayer`/draw).
2. Testes unitários da detecção (três caminhos) e teste Compose do contorno.
3. Prover na raiz em `StreamworksApp.kt` só na TV; revisar os
   `clickable(indication = null)`.
4. Capturas no emulador TV (cada tela, cada seta) e snapshots do celular.

### 5. ATV-04: ficha do canal (S02)

1. Teste instrumentado que falha hoje (foco não está em "Assistir agora").
2. `FocusRequester`, `focusGroup` com saída cancelada e `BackHandler` em
   `ChannelDetailSheet`; foco visível nos chips e no favorito.
3. Mesma revisão em `PlayerSettingsSheet`, drawer e `RemoteHubScreen`.
4. Registrar o defeito em `testing/BUGS.md` com o teste de regressão.
5. Conferir na caixa de referência: canal tocando com o controle.

### 6. HUB-03: ao vivo parado em "Validando origem" (S02)

1. Reproduzir com backend local e canal sintético; isolar se é o relay, a
   sonda IPC ou o estado do player.
2. Teste que falha antes da correção; corrigir mantendo os fallbacks.

## Revisão de 2026-12-27 — caminho da 1.28.0

A inspeção visual do app na TV deixou 22 achados. Os que seguiam abertos e as
pendências sem tarefa viraram ATV-19 a ATV-25, ADD-24, ADD-25, CAT-09 a CAT-12,
PIPE-09, PIPE-10, COV-21 e OPS-07, todas no [S15](sprints/S15.md). Os achados
1 a 7, 10, 13, 16 e 17 já estão corrigidos no `main`. O app iOS (S13) e o app da
TV Samsung (S14) passam para o sprint logo depois da release.

## Riscos

| Risco | Efeito | Mitigação |
| --- | --- | --- |
| Emulador x86 não reflete Cortex-A7 + Mali-400 | Meta de fluidez "passa" no emulador e falha na caixa | ATV-09 só fecha com medição em release na caixa |
| Dependência sobe o `minSdk` acima de 24 | Build quebra numa atualização do Renovate/Dependabot | manifest merger falha no CI; decidir caso a caso no PR |
| Mudança de TV vaza para o celular | Regressão de toque | modo TV só com `LocalFormFactor == TV`; snapshots do celular em todo PR de ATV |
| Redesenho pesa no aparelho fraco | Visual novo engasga na caixa ou no celular antigo | cada componente com versão `LOW`; Macrobenchmark (UX-10) barra regressão |
| Inspiração vira cópia | Risco de marca e de identidade | padrão de qualidade como referência; arte, marca e layout próprios |
| Caixa de referência trava ou perde ADB | Atraso nas medições | emulador para função; medições de desempenho agrupadas por sprint |
| OOM de produção volta | Catálogo não publicado | PIPE-01 sobe para o topo; paliativo operacional no backlog local |
| WIP estoura com bugs urgentes | Sprint sem entrega | bug de playback entra no lugar da tarefa de produto, não ao lado |
