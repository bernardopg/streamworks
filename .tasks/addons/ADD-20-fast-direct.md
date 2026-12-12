---
id: ADD-20
title: "Provedores FAST direto da origem (Pluto TV, Samsung TV Plus, Plex)"
status: To Do
assignee: bernardopg
parent: ADD-00
priority: Low
milestone: M8
sprint: S06
tags: [addons, iptv]
related_tasks: [ADD-09]
last_updated: 2026-12-12
---
## Descrição

Os canais FAST chegam hoje por listas de terceiros, que somem (um repositório com listas do Pluto saiu do ar por DMCA em 2026-12-02) ou passam por proxy de quem publica. As origens têm API pública de canais e de guia. Um provedor embutido por origem dá canais, logos e guia sem intermediário.

## Passos de implementação

- [ ] Levantar a API de cada origem (canais, guia, parâmetros de sessão e de região) e o que os termos de uso permitem; registrar a decisão em `docs/architecture/addons.md` antes de escrever código.
- [ ] Provedor embutido "Pluto TV" como addon interno: catálogo por categoria, stream HLS com os parâmetros de sessão e guia convertido para o índice do Hub.
- [ ] Mesmo molde para as outras origens que passarem no levantamento.
- [ ] O pipeline deixa de depender das listas de terceiros dessas origens (`fetch_fast_pluto` já existe; unificar).

## Critérios de aceite

- [ ] Com a origem sintética de teste, o provedor lista os canais, toca um e mostra "agora/a seguir".
- [ ] Origem fora do ar não derruba os outros addons e o erro aparece no card.
- [ ] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [ ] Merge no `main` com o `CI ok` verde.
