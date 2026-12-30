---
id: ADD-20
title: "Provedores FAST direto da origem (Pluto TV, Samsung TV Plus, Plex)"
status: Done
assignee: bernardopg
parent: ADD-00
priority: Low
milestone: M8
sprint: S06
tags: [addons, iptv]
related_tasks: [ADD-09]
last_updated: 2026-12-30
---
## Descrição

Os canais FAST chegam hoje por listas de terceiros, que somem (um repositório com listas do Pluto saiu do ar por DMCA em 2026-12-02) ou passam por proxy de quem publica. As origens têm API pública de canais e de guia. Um provedor embutido por origem dá canais, logos e guia sem intermediário.

## Passos de implementação

- [x] Levantar a API do Pluto TV e registrar a decisão em `docs/architecture/addons.md`. `api.pluto.tv/v2/channels` entrega canais, categoria, logo, fluxo HLS e programação numa chamada sem login; a API nova (`boot.pluto.tv` + `service-channels`) exige token de sessão por pedido e não traz nada a mais para este uso. Samsung TV Plus e Plex não foram levantados.
- [x] Provedor embutido "Pluto TV" como addon interno: catálogo por categoria, stream HLS com os parâmetros de sessão e guia convertido para o índice do Hub. `src/addon_fast.py`, tipo `fast` no `ListStore` (`_load_fast`, `_guide_fetch`) e opção "Pluto TV" no formulário do Hub até 2026-12-30.
- [x] Mesmo molde para as outras origens que passarem no levantamento. Samsung TV Plus, Plex, Tubi e Roku Channel foram reprovadas em 2026-12-28; motivos e fontes em `docs/architecture/addons.md`, "Levantamento das outras origens". As APIs e os termos oficiais não foram acessados: a rede da máquina os recusa.
- [x] Decidir a troca das listas de terceiros pela origem direta. Não há troca: em 2026-12-29 a origem direta só entregava um clipe de aviso (58 de 60 fluxos sorteados; 2 sem resposta), e as listas tocavam pelo redirecionador (35 de 36). `src/fast_pluto.py` fica como cliente único, e a dependência das listas continua.
- [x] Reconhecer o clipe de aviso: o Hub e o `discover-fast` recusam a carga com o motivo (`fast_pluto.only_notice`).

## Critérios de aceite

- [x] Com a origem sintética de teste, o provedor lista os canais, devolve o fluxo e mostra "agora". `tests/test_addon_fast.py::test_the_provider_becomes_a_list_with_guide`. Com a origem real, em 2026-12-12: 189 canais em 22 categorias em 1,8 s, guia "agora" casado e 8 de 8 fluxos de uma amostra respondendo. Tocar no player não foi conferido, e era aí que estava o defeito: ver a nota de 2026-12-29.
- [x] Origem fora do ar não derruba os outros addons e o erro aparece no card. A releitura que falha mantém os canais e guarda o erro (mesmo teste); provedor desconhecido e origem vazia são recusados (`test_unknown_provider_and_empty_origin_are_refused`).
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto. `ruff check`, `ruff format --check`, `mypy src`, pytest 3.11 com cobertura (3.770 passed, TOTAL 99%; `addon_fast.py` em 96%), Hub `lint`/`typecheck`/`test:coverage` (659 passed)/`build`, `./gradlew testDebugUnitTest lintDebug assembleDebug` (exit 0), site `npm test`/`build`, `tasks_check`, gitleaks na árvore.
- [x] Merge no `main` com o `CI ok` verde (#333, `dbe14a68`, 2026-12-29).

## Notas

- 2026-12-12: primeira fatia, só o Pluto TV. Ficam abertos: as outras origens (Samsung TV Plus, Plex), que precisam do próprio levantamento, e a unificação com o `fetch_fast_pluto` do pipeline, que usa a API com token e grava M3U para o daily.
- O formulário do celular e da TV ainda não tem a opção; o aparelho mostra e toca o provedor criado pelo Hub (rótulo "Canais FAST").
- 2026-12-28: levantamento das outras origens e cliente único.
- 2026-12-29: prova contra a origem real. Todo fluxo direto que respondeu tocou o clipe `takedownslates`, até para canal inventado (10 de 10); a medição de 12/12 só olhava o HTTP 200. Imitar a sessão do player oficial foi descartado pela regra do levantamento.
- 2026-12-30: por decisão do dono, o Hub deixa de oferecer Pluto TV em "Sua lista ou conta" enquanto a origem entrega o clipe de aviso. A API, as listas existentes e a releitura automática continuam disponíveis. O teste de `AddonListForm` confere as cinco opções restantes.
