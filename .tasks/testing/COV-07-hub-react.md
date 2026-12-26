---
id: COV-07
title: "Hub React: 95% das linhas e 90% dos branches"
status: In Progress
assignee: bernardopg
parent: COV-00
priority: Medium
milestone: M2
sprint: S07
tags: [coverage, testing, hub, react]
related_tasks: [COV-05, COV-12]
last_updated: 2026-12-26
---
## Descrição

O renderer mede 93,4% das linhas e 84,0% dos branches. As lacunas se
concentram em fluxos de estado: `App.tsx`, `VideoPlayer.tsx` (98 branches
descobertos), `CategoryGrid`, `PipelinePanel`, `SearchOverlay`, `CinemaPanel`
e `StatsPanel`. São exatamente os caminhos de erro e de fallback do playback.

Meta: 95% das linhas e 90% dos branches.

## Passos de implementação

- [x] Cobrir em `VideoPlayer.tsx` cada fallback de `docs/architecture/playback.md` (HLS nativo, hls.js, proxy, transcode, erro final) com `<video>` falso.
- [x] Cobrir os estados de carregamento, vazio e erro de `App.tsx`, `CategoryGrid`, `SearchOverlay` e `PipelinePanel`. Feito em `SearchOverlay`, `PipelinePanel` e `CategoryGrid`; falta `App.tsx`.
- [x] Cobrir os ramos de `StatsPanel`, `StatusOverview` e `CinemaPanel` com dados de borda (zero, nulo, muito grande). Feito em `StatsPanel` (132/134 branches), `StatusOverview` e `CinemaPanel`.
- [x] Subir os limites de `apps/hub/vitest.config.ts` junto com o piso de `floors.json`. Limites do vitest em 95/92/90/88 (linhas, statements, funções, ramos) desde o lote 3.
- [x] Registrar todo defeito achado em [BUGS.md](BUGS.md), corrigir a causa e manter o teste que o reproduz. Dois em 2026-12-11: faixa vazia de 48 px na busca do desktop e decimais com ponto em Estatísticas e presets.
- [x] Subir o piso do componente em `tools/coverage/floors.json` para 0,5 ponto abaixo da nova medição. 94,8% sobre os 95,36% do `Coverage` em `d828d92`.

## Critérios de aceite

- [x] Renderer com 95% das linhas e 90% dos branches no `Coverage` do `main`. `76e750d`, run 48877657769 (`workflow_dispatch`, relatório completo): 4060/4185 linhas (97,01%) e 4457/4932 branches (90,37%).
- [x] Cada fallback de playback documentado tem teste que confere a troca de estratégia visível ao usuário.
- [x] O denominador medido não encolhe, salvo arquivo que deixa de ser código de produção (com motivo no PR). Caiu 1 linha e 2 branches com a remoção do espaçador da busca, explicada no PR #133.
- [x] Cada defeito achado tem teste de regressão que falha sem a correção.

## Medições

Coletor oficial `tools/coverage/coverage_hub.sh`, Node 24, Vitest 4, provider v8, só os arquivos de `apps/hub/src/renderer/`:

| SHA | Linhas | Branches | Testes |
|---|---|---|---|
| `f2b84a0` (linha de base) | 3919/4186 (93,62%) | 4202/4934 (85,16%) | 549 |
| lote 1 de 2026-12-11 | 3991/4185 (95,36%) | 4340/4932 (88,00%) | 594 |
| lote 1 no workflow `Coverage` (`d828d92`, run 48856198555) | 3991/4185 (95,36%) | 4339/4932 (87,98%) | 594 |
| lote 2 de 2026-12-11 | 4023/4185 (96,13%) | 4396/4932 (89,13%) | 606 |
| lote 3 de 2026-12-11 | 4060/4185 (97,01%) | 4458/4932 (90,39%) | 641 |
| lote 3 no workflow `Coverage` (`4761133`, run 48870971413) | 4060/4185 (97,01%) | 4457/4932 (90,37%) | 641 |
| `main` no workflow `Coverage` (`76e750d`, run 48877657769) | 4060/4185 (97,01%) | 4457/4932 (90,37%) | 641 |

O denominador caiu uma linha e dois branches porque o espaçador da busca saiu do código (BUGS.md).

Lote 1:

- `VideoPlayer`: segunda tentativa do transcode, autoplay recusado, volume externo, trava de foco, saída da tela cheia e fundo do painel.
- `StatsPanel`, `StatusOverview`, `PipelinePanel` e `SearchOverlay`: bordas e caminhos de erro.

Lote 2: `CinemaPanel` (lista indisponível, carregar mais, painel sem ficha, ficha de série, erros de episódios) e `CategoryGrid` (rótulos de país, carregar mais, busca vazia, favoritos filtrados).

Piso `hub-ui` em `tools/coverage/floors.json`: 93,0% → 94,8% (lote 2) → 95,0% (lote 3; o piso não pode passar da meta `target_percent`, e subir a meta fica para outra decisão), e `min_lines` 3564 → 4185, pelo número do workflow `Coverage`.

Lote 3: rotas do cliente HTTP (filtros completos, configuração, addons e envio de lista em arquivo), `RemoteStatusPanel` (tempos relativos, job desconhecido, Telegram, polling parado sem remoto) e `OperationsOverview` (rede sem VPN, versões ausentes, auditoria vazia). Achou mais um decimal com ponto, no progresso da validação remota (BUGS.md).

A meta local foi batida no lote 3. As maiores lacunas restantes estão em `App.tsx` (77 branches) e `VideoPlayer.tsx` (77); o critério de aceite pede a medição do `Coverage` no `main`.

## Notas

- 2026-12-26: entraram o carregamento, o erro e a recuperação do `App.tsx` e a sequência completa de fallbacks do player. Renderer em 97,42% das linhas e 90,26% dos branches, com 973 testes (medição local).
