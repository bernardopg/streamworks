---
id: ADD-16
title: "Conta Xtream pela API do painel: categorias, capas, sinopse e temporadas"
status: Done
assignee: bernardopg
parent: ADD-00
priority: High
milestone: M8
sprint: S05
tags: [addons, iptv]
related_tasks: [ADD-09, ADD-15]
last_updated: 2026-12-12
---
## Descrição

A conta Xtream entra hoje pela lista `m3u_plus` da conta (ADD-09). Funciona, mas perde o que o painel sabe: a série é deduzida do nome ("S01E02"), filme e série não têm capa nem sinopse, e o canal não traz o `epg_channel_id`. Numa conta real conferida em 2026-12-12 (323 mil entradas), 181 itens de `/series/` viraram filme por não casar o padrão e nenhum canal tinha `tvg-id`, então o guia do painel não casava com os canais.

O `player_api.php` entrega isso pronto: `get_live_categories`/`get_live_streams` (com `epg_channel_id` e `tv_archive`), `get_vod_categories`/`get_vod_streams`/`get_vod_info`, `get_series_categories`/`get_series`/`get_series_info`.

## Passos de implementação

- [x] Decisão de desenho: a lista `m3u_plus` continua sendo a origem dos itens (as URLs estão nela e ela vem num pedido só); a API completa o que falta. Trocar a carga pela API exigiria um pedido de episódios por série (perto de 10 mil numa conta real). Registrado em `docs/architecture/addons.md`.
- [x] Canais: `epg_channel_id` do `get_live_streams` vira `tvg_id` quando a lista não traz um; o arquivo de catch-up segue pelo mesmo pedido (`_xtream_live`).
- [x] Séries: sinopse, elenco, direção, gênero, ano, nota, capa e fundo do `get_series`, casados pelo nome da série e guardados na tabela `details` (`_xtream_series`).
- [x] Filmes: ano e nota do `get_vod_streams` pelo id do stream (`stream_ref` passa a valer para filme); sinopse, elenco e capa do `get_vod_info` na primeira ficha, com 8 s de prazo e guardados (`_movie_details`).
- [x] Respostas grandes lidas em streaming: `addon_list_formats.iter_json_rows` decodifica objeto a objeto (o `get_vod_streams` da conta conferida tem 12,9 MB).
- [x] A senha continua só no banco (0600); nenhuma URL da API em log, erro ou resposta. Remover a conta apaga os detalhes.

## Critérios de aceite

- [x] Painel Xtream sintético: canal sem `tvg-id` ganha o do painel e o da lista é mantido; série com sinopse, elenco, ano e capa; filme com ano, nota e sinopse na ficha. `test_xtream_api_completes_guide_ids_and_details`.
- [x] Painel sem API continua entrando pela lista, e uma releitura com a API fora do ar ou vazia mantém os detalhes já guardados. `test_xtream_api_failures_keep_the_list` e `test_xtream_details_survive_a_panel_without_them`.
- [x] Conta real conferida em 2026-12-12 (banco temporário, apagado em seguida): carga em 28 s com pico de 53 MB; 954 de 2.281 canais com id de guia (antes 0); 9.889 de 9.907 séries e 33.458 de 33.854 filmes com ficha; ficha de filme em 0,3 s.
- [x] Testes de regressão para resposta não-JSON, resposta que não é lista, série sem nome (virava uma linha de detalhe; achado pelo teste), nota inválida e ficha vazia.
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto. `ruff check`, `ruff format --check`, `mypy src`, pytest 3.11 com cobertura (3.751 passed, TOTAL 99%; `addon_lists.py` em 99%), site `npm test`/`build`, `tasks_check`.
- [x] Merge no `main` com o `CI ok` verde. PR #148 (`4d8fd97`), `CI ok` verde. Em produção em 2026-12-12: 954 canais com id de guia e 43.574 fichas na conta de teste do dono.

## Notas

- O catch-up (`timeshift`) e o relógio do painel já usam a API (`_xtream_archive`, `_xtream_clock`); esta tarefa estende o mesmo caminho.
- Nada de painel, conta ou credencial de verdade em teste ou registro versionado.
- Ficou de fora, com o motivo:
  - Itens de `/series/` sem "S01E02" no nome (181 na conta conferida) seguem como filme: a API não diz a que série o arquivo pertence sem um pedido por série.
  - Capa `http://` continua descartada (a tela só carrega imagem `https`). Na conta conferida são 1.919 canais, 8.696 filmes e 2.423 séries com imagem `http` que responde; a saída é um proxy de imagem, que entra na ADD-17 (medição lá).
  - `cast` e `director` saem na ficha da lista, mas o agregador ainda não os repassa ao Hub.
  - Android sem servidor (`LocalListStore`): fica na ADD-22.
