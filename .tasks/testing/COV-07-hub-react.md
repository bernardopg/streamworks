---
id: COV-07
title: "Hub React: 95% das linhas e 90% dos branches"
status: To Do
assignee: bernardopg
parent: COV-00
priority: Medium
milestone: M2
sprint: S07
tags: [coverage, testing, hub, react]
related_tasks: [COV-05, COV-12]
last_updated: 2026-12-09
---
## Descrição

O renderer mede 93,4% das linhas e 84,0% dos branches. As lacunas se
concentram em fluxos de estado: `App.tsx`, `VideoPlayer.tsx` (98 branches
descobertos), `CategoryGrid`, `PipelinePanel`, `SearchOverlay`, `CinemaPanel`
e `StatsPanel`. São exatamente os caminhos de erro e de fallback do playback.

Meta: 95% das linhas e 90% dos branches.

## Passos de implementação

- [ ] Cobrir em `VideoPlayer.tsx` cada fallback de `docs/architecture/playback.md` (HLS nativo, hls.js, proxy, transcode, erro final) com `<video>` falso.
- [ ] Cobrir os estados de carregamento, vazio e erro de `App.tsx`, `CategoryGrid`, `SearchOverlay` e `PipelinePanel`.
- [ ] Cobrir os ramos de `StatsPanel`, `StatusOverview` e `CinemaPanel` com dados de borda (zero, nulo, muito grande).
- [ ] Subir os limites de `apps/hub/vitest.config.ts` junto com o piso de `floors.json`.
- [ ] Registrar todo defeito achado em [BUGS.md](BUGS.md), corrigir a causa e manter o teste que o reproduz.
- [ ] Subir o piso do componente em `tools/coverage/floors.json` para 0,5 ponto abaixo da nova medição.

## Critérios de aceite

- [ ] Renderer com 95% das linhas e 90% dos branches no `Coverage` do `main`.
- [ ] Cada fallback de playback documentado tem teste que confere a troca de estratégia visível ao usuário.
- [ ] O denominador medido não encolhe, salvo arquivo que deixa de ser código de produção (com motivo no PR).
- [ ] Cada defeito achado tem teste de regressão que falha sem a correção.
