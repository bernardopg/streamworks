---
id: ADD-23
title: "Seções do Cinema: Animes, Doramas, Novelas, Novelinhas e Desenhos"
status: Done
assignee: bernardopg
parent: ADD-00
priority: Medium
milestone: M8
sprint: S05
tags: [addons, hub, cinema]
related_tasks: [ADD-04, ADD-09, ADD-15, ADD-22]
last_updated: 2026-12-27
---
## Descrição

O Cinema só conhecia filme, série e canal. Um catálogo de tipo `anime` (Anime Kitsu, o "Top seeded" de animes do Torrent Catalogs) era descartado na instalação, e o addon ficava sem fileira nenhuma. Com dez addons instalados o Cinema passava de 40 fileiras e mostrava só as doze primeiras, sem jeito de chegar às outras. E o catálogo próprio tinha animes, doramas, novelas e dramas curtos espalhados por gêneros como `Series | Dorama`, `Animes Dublados` e `Dramas Curtos`, sem uma porta para cada estante.

A tarefa cria as seções do Cinema: Animes, Doramas, Novelas, Novelinhas (minisséries em pé, de episódios curtos) e Desenhos. Uma regra só decide a estante, pelo tipo ou pelo nome do catálogo do addon, pelo grupo da lista do usuário e pelo gênero do catálogo próprio. O Hub ganha uma barra de cartões no topo do Cinema, e a seção escolhida filtra as fileiras dos addons e a grade do catálogo.

Regra, contrato e limites estão em [Addons: arquitetura](../../docs/architecture/addons.md#seções-do-cinema); o uso, em [Addons](../../docs/integrations/addons.md#seções-do-cinema).

## Passos de implementação

- [x] Regra única em `src/cinema_sections.py`: `classify` (nome da estante), `for_catalog` (tipo vence nome; canal ao vivo nunca vira seção) e a forma pública da seção. A ordem das regras decide o empate (novelinha, anime, dorama, novela, desenho).
- [x] Contrato: `anime`, `dorama`, `novela`, `novelinha` e `desenho` valem como tipo de catálogo (`addon_contract.SECTION_TYPES`), no servidor e no validador Kotlin (`AddonContract.SECTION_TYPES`), com um vetor compartilhado novo.
- [x] `GET /api/addons/catalogs`: cada fileira leva `section` e a resposta lista `sections` com a contagem de fileiras. Fileira que só responde a busca não conta.
- [x] Listas do usuário (M3U, Xtream, Saimo): grupo de filme ou série com nome de seção vira um catálogo da seção no manifesto interno, com séries e filmes juntos, busca e paginação. Os itens seguem `movie` ou `series`, com a mesma ficha e os mesmos streams.
- [x] Catálogo próprio: `/api/vod/summary` lista `sections` com filmes e séries de cada uma; `/api/vod/movies` e `/api/vod/series` aceitam `section`. A classificação dos gêneros é memorizada por geração do catálogo.
- [x] Hub: barra de cartões `CinemaSections` com capas da seção ao fundo; a seção escolhida filtra `AddonShelf` e a grade do catálogo; "Tudo" desfaz. A prateleira de addons abre doze fileiras e guarda o resto atrás de "Mostrar mais fileiras".
- [x] Hub: título de tipo de seção espera a ficha para ser tratado como série (tem episódios) ou filme.
- [x] Hub: a barra de seções e a prateleira seguem montadas quando o resumo do catálogo chega; antes a prateleira remontava e pedia as fileiras dos addons de novo.
- [x] Documentação: arquitetura, guia de addons, contratos do catálogo, página do Hub e changelog.
- [x] Android e TV: barra de seções na aba Addons do Cinema (`RemoteHubScreen`), com "Tudo" e as seções que têm fileira. As fileiras vêm em levas de oito, e a rolagem busca as seguintes.
- [x] Android sem servidor: catálogos de seção nas listas do `LocalListStore`. A regra é a mesma do servidor (`CinemaSections.kt`), conferida pelo vetor compartilhado `tests/fixtures/addons/section_vectors.json`.
- [x] Saimo: decidido não ler os arquivos próprios. Em 2026-12-27 `links-animes.txt` e `links-doramas.txt` respondem 404 (desligados na origem) e o acervo deles chega pelo `categorias.txt`, com 1.937 séries de anime, 1.310 doramas e 528 novelas marcadas. O `novelinhas.txt` está no ar, mas episódios e capas respondem 403 de dois endereços e com quatro clientes: seriam 36.411 itens sem nenhum tocável.

## Critérios de aceite

- [x] Anime Kitsu instalado mostra as fileiras de anime no Cinema; antes não mostrava nenhuma. Conferido num backend local isolado: 4 fileiras do Kitsu e o "Top seeded" de animes do Torrent Catalogs na seção Animes, e a ficha de "Attack on Titan" com 25 episódios e 200 fontes.
- [x] Com o catálogo próprio real (74.784 filmes e 11.108 séries), o resumo lista Animes (69 séries), Doramas (53), Novelas (45), Novelinhas (2.100 filmes) e Desenhos (2.336 filmes), e o filtro por seção devolve só os títulos dela.
- [x] Seção que só existe nos addons esconde a grade do catálogo próprio e não a consulta; seção sem título do tipo pedido devolve lista vazia, não o catálogo inteiro.
- [x] Testes com efeito observável em todas as camadas: `tests/test_cinema_sections.py` (regra, fileiras de addon, listas), `tests/test_vod_catalog.py` e `tests/test_control_room_http_endpoints.py` (catálogo próprio e rotas), vetor compartilhado do contrato, e no Hub `cinemaSections.test.ts`, `CinemaSections.test.tsx`, `AddonShelf.test.tsx` e `CinemaPanel.test.tsx`.
- [x] Conferência no simulador de iOS: a barra de seções rola de lado e o toque escolhe a seção, na PWA em pé. iPhone 17 Pro com iOS 27.2 simulado, backend local isolado: rolagem a 60 quadros por segundo sem quadro perdido, Animes e Doramas escolhidas por toque. Registro em [PWA no iOS](../../docs/platforms/web-ios.md). Fica por conferir no iPhone físico.
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto. `ruff check`, `ruff format --check`, `mypy src`, pytest com cobertura (4.121 passed, TOTAL 99,40%), Hub `lint`/`typecheck`/`test:coverage` (779 passed)/`build`, `./gradlew testDebugUnitTest lintDebug assembleDebug`, site `npm test` (36)/`build`, `tasks_check`, `check_agent_instructions`, `check_release_metadata` e gitleaks.
- [x] Merge no `main` com o `CI ok` verde. PR #262, `6541f0ca`.

## Notas

- Só o nome da estante é lido, nunca o título da obra: um filme chamado "A Novela" não vira novela.
- O título não sai de Filmes e de Séries; a seção é mais uma porta para ele.
- Addon instalado antes desta versão ganha os catálogos de anime na releitura do manifesto (a cada 24 horas) ou no botão de atualizar.
- 2026-12-20: fica `To Do` no quadro porque o S05 já tem duas tarefas `In Progress` (ADD-05 e ATV-06), o limite de WIP; o trabalho está no PR.
- A organização em seções vem do pedido do dono, que citou como referência a aba On Demand de outro player. O visual é o do Hub: cartões com capas da própria seção, cor por seção e contagem.
