---
id: ADD-16
title: "Conta Xtream pela API do painel: categorias, capas, sinopse e temporadas"
status: To Do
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

- [ ] Carga da conta pela API em vez da lista: categorias viram `grp`, `stream_icon`/`cover` viram `logo`, `epg_channel_id` vira `tvg_id`. A lista `m3u_plus` fica como reserva para painel sem API.
- [ ] Séries como entidade do painel (`series_id`), com temporadas e episódios lidos sob demanda de `get_series_info` e guardados em cache; sem baixar 280 mil episódios na carga.
- [ ] Ficha de filme e de série com sinopse, ano, nota e elenco de `get_vod_info`/`get_series_info`, sob demanda.
- [ ] Respostas grandes lidas em streaming (o `get_vod_streams` de uma conta grande passa de 30 MB de JSON), sem estourar a memória do servidor.
- [ ] A senha continua só no banco (0600); nenhuma URL da API em log, erro ou resposta.
- [ ] Android sem servidor (`LocalListStore`): mesma carga, com o teto de memória da caixa de 1 GB.

## Critérios de aceite

- [ ] Painel Xtream sintético (API completa): conta adicionada, canal com guia casado pelo `epg_channel_id`, filme com capa e sinopse, série com temporadas e episódio tocando.
- [ ] Painel sem `player_api.php` (só `get.php`) continua entrando pela lista.
- [ ] Carga de uma conta sintética com 300 mil títulos dentro do teto de memória medido na ADD-09.
- [ ] Testes de regressão para: resposta não-JSON, `auth: 0`, conta vencida, categoria vazia e série sem episódios.
- [ ] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [ ] Merge no `main` com o `CI ok` verde.

## Notas

- O catch-up (`timeshift`) e o relógio do painel já usam a API (`_xtream_archive`, `_xtream_clock`); esta tarefa estende o mesmo caminho.
- Nada de painel, conta ou credencial de verdade em teste ou registro versionado.
