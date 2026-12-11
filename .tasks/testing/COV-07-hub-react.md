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
last_updated: 2026-12-11
---
## Descrição

O renderer mede 93,4% das linhas e 84,0% dos branches. As lacunas se
concentram em fluxos de estado: `App.tsx`, `VideoPlayer.tsx` (98 branches
descobertos), `CategoryGrid`, `PipelinePanel`, `SearchOverlay`, `CinemaPanel`
e `StatsPanel`. São exatamente os caminhos de erro e de fallback do playback.

Meta: 95% das linhas e 90% dos branches.

## Passos de implementação

- [ ] Cobrir em `VideoPlayer.tsx` cada fallback de `docs/architecture/playback.md` (HLS nativo, hls.js, proxy, transcode, erro final) com `<video>` falso.
- [ ] Cobrir os estados de carregamento, vazio e erro de `App.tsx`, `CategoryGrid`, `SearchOverlay` e `PipelinePanel`. Feito em `SearchOverlay` e `PipelinePanel`; faltam `App.tsx` e `CategoryGrid`.
- [ ] Cobrir os ramos de `StatsPanel`, `StatusOverview` e `CinemaPanel` com dados de borda (zero, nulo, muito grande). Feito em `StatsPanel` (132/134 branches) e `StatusOverview`; falta `CinemaPanel`.
- [ ] Subir os limites de `apps/hub/vitest.config.ts` junto com o piso de `floors.json`. Limites do vitest subidos para 93/91/88/86 (linhas, statements, funções, ramos).
- [x] Registrar todo defeito achado em [BUGS.md](BUGS.md), corrigir a causa e manter o teste que o reproduz. Dois em 2026-12-11: faixa vazia de 48 px na busca do desktop e decimais com ponto em Estatísticas e presets.
- [ ] Subir o piso do componente em `tools/coverage/floors.json` para 0,5 ponto abaixo da nova medição.

## Critérios de aceite

- [ ] Renderer com 95% das linhas e 90% dos branches no `Coverage` do `main`.
- [ ] Cada fallback de playback documentado tem teste que confere a troca de estratégia visível ao usuário.
- [ ] O denominador medido não encolhe, salvo arquivo que deixa de ser código de produção (com motivo no PR).
- [ ] Cada defeito achado tem teste de regressão que falha sem a correção.

## Medições

Coletor oficial `tools/coverage/coverage_hub.sh`, Node 24, Vitest 4, provider v8, só os arquivos de `apps/hub/src/renderer/`:

| SHA | Linhas | Branches | Testes |
|---|---|---|---|
| `f2b84a0` (linha de base) | 3919/4186 (93,62%) | 4202/4934 (85,16%) | 549 |
| lote 1 de 2026-12-11 | 3991/4185 (95,36%) | 4340/4932 (88,00%) | 594 |

O denominador caiu uma linha e dois branches porque o espaçador da busca saiu do código (BUGS.md).

Lote 1:

- `VideoPlayer`: segunda tentativa do transcode, autoplay recusado, volume externo, trava de foco, saída da tela cheia e fundo do painel.
- `StatsPanel`, `StatusOverview`, `PipelinePanel` e `SearchOverlay`: bordas e caminhos de erro.

Faltam 99 branches para 90%; as maiores lacunas estão em `App.tsx` (77), `VideoPlayer.tsx` (77), `CinemaPanel` (54) e `CategoryGrid` (46).

