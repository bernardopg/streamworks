---
id: ADD-17
title: "Capas e sinopses para títulos de lista sem arte (TMDB pelo título)"
status: Done
assignee: bernardopg
parent: ADD-00
priority: Medium
milestone: M8
sprint: S05
tags: [addons, vod, hub]
related_tasks: [ADD-15, ADD-16]
last_updated: 2026-12-12
---
## Descrição

Filmes e séries de lista M3U e do acervo do Saimo (ADD-15) chegam sem capa: o card mostra só o nome. O servidor já tem o enriquecimento do VOD por TMDB (`vod_metadata.db`, usado pelo catálogo do pipeline). Falta usar o mesmo cache para os títulos das listas do usuário, pelo nome e pelo ano.

## Passos de implementação

- [x] Proxy de imagem para capas e logos `http://` das listas. A lista guarda a imagem `http`; `addon_contract.image_url` a deixa passar em pôster, fundo e miniatura; o Hub pede por `/api/logo-proxy` (`listImage`); o proxy só atende URL da tabela `images` (`ListStore.image_allowed`, 0,2 ms por consulta). Conta real em 2026-12-12: canais com logo de 156 para 2.075 de 2.281, filmes de 25.046 para 33.854 de 33.854, séries todas; 52.597 imagens no índice.
- [x] Levantar o que o enriquecimento do VOD expõe e definir uma consulta só de leitura para as listas. `iptv_vod_metadata.lookup_cached` (chave `match_key` com o ano, AUD-26); `src/addon_list_artwork.py` lê o cache do pipeline sem escrever.
- [x] Na prévia e na ficha dos itens de lista sem `logo`: capa, sinopse, ano e gêneros do cache, casando por título normalizado e ano. `ListStore._catalog` (só a capa, uma consulta por página) e `_with_artwork` na ficha de filme e de série; o que a lista e o painel já deram vale mais.
- [x] Título fora do cache entra numa fila com orçamento próprio, sem travar a resposta da página; a capa aparece na próxima abertura. Só ao abrir a ficha; `STREAMWORKS_LIST_TMDB_DAILY_BUDGET` (padrão 300 por dia); o resultado vai para `data/addon_lists_meta.db`, porque o cache do pipeline é publicado pela máquina de cálculo e seria sobrescrito. "Não achou" fica gravado; falha de rede tenta de novo.
- [x] Sem chave do TMDB configurada, nada muda e nada falha. `ListArtwork.from_env`.

## Critérios de aceite

- [x] Lista sintética com filmes e séries conhecidos do cache mostra capa e sinopse; título desconhecido segue só com o nome. `test_cached_sheets_fill_the_catalog_and_the_meta` e `test_a_missing_title_is_looked_up_once_in_the_background`.
- [x] Homônimos de anos diferentes não trocam de capa (o ano decide). `test_homonyms_of_another_year_do_not_swap_posters`.
- [x] O orçamento de consultas por execução é respeitado e medido em teste. `test_the_daily_budget_is_respected` e `test_not_found_is_remembered_and_network_failure_is_retried`.
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto. Proxy (PR #149) e fichas do TMDB: `ruff check`, `ruff format --check`, `mypy src`, pytest 3.11 com cobertura (3.764 passed, TOTAL 99%; `addon_list_artwork.py` em 98%), site `npm test`/`build`, `tasks_check`.
- [x] Merge no `main` com o `CI ok` verde. PRs #149 (`dc40af9`) e #152 (`253e066`), `CI ok` verde. Em produção em 2026-12-12: 6 de 6 capas `http` pelo proxy e capas do TMDB em 82 de 100 filmes de uma lista sem imagem.

## Notas

- A AUD-26 (chave da ficha sem o ano) e a AUD-27 (casamento com o TMDB falha em títulos grandes) tratam do mesmo casamento no pipeline; reusar o que sair delas.
- Medição de 2026-12-12 numa conta Xtream real, pela API do painel, a partir da máquina de cálculo:
  - canais: 2.281 no total, 206 sem imagem, 1.919 com imagem `http://`; amostra de 60 das `http`, 59 respondem imagem;
  - filmes: 33.738 no total, 80 sem imagem, 8.696 com `http://`; amostra 50/60;
  - séries: 10.024 no total, 6 sem imagem, 2.423 com `http://`; amostra 60/60.
  - Trocar `http` por `https` no mesmo host não serve: dos 7 hosts de imagem `http`, só 2 (18 itens) respondem em `https`.
  - Conclusão: nessa conta o proxy de imagem recupera perto de 13 mil imagens; a consulta ao TMDB só faria diferença para menos de 300 títulos. O proxy vem primeiro.
- Desenho do proxy (feito em 2026-12-12, opção escolhida pelo dono por ser a mais leve): a tela carrega o pôster direto (`<img src>`), e o contrato (`addon_contract._https_url`) descarta imagem que não é `https`. O caminho é (1) a lista guardar a imagem `http`, (2) o contrato deixar passar `http` em pôster, fundo e miniatura, (3) o Hub e o Android pedirem imagem `http` por `/api/logo-proxy`, e (4) o proxy autorizar a URL que está em `items.logo` ou em `details` do banco das listas, com índice próprio.
- 2026-12-12, cache do pipeline da máquina de cálculo contra o acervo publicado do Saimo (que não traz capa nenhuma): 9.139 de 12.068 filmes (76%) e 279 de 368 séries (76%) de uma amostra têm ficha, quase todas com pôster; a consulta de uma página de 100 títulos leva 2 ms.
