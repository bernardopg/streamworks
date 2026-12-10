---
id: CAT-01
title: "Mesclar e implantar classificação, referência, índice único, playlist por país e cofre parcial"
status: In Progress
assignee: bernardopg
parent: CAT-00
priority: High
milestone: M9
sprint: S02
tags: [catalog, classification, hub, android, release]
related_tasks: [OPS-01]
last_updated: 2026-12-09
---
## Descrição

O trabalho da branch `feat/classificacao-familias` está implementado e
testado, e falta chegar ao `main` e à produção. Ele cobre o registro de
famílias de canais (Hub e Android), o catálogo de referência, o índice único
com filtros no Hub, a playlist completa por país, a liberação parcial do cofre
e as correções da conferência visual de 2026-12-09.

Como os runs usam a imagem Docker, o merge só vale em produção depois do
rebuild da imagem de cálculo (agora automático, ver passos) e da implantação
do host de publicação ([OPS-01](../ops/OPS-01-host-continuous-deploy.md)).

## Passos de implementação

- [x] Registro de famílias (`src/channel_families.json`, cópia no Android) e
      prateleiras temáticas com família fixa e repescagem com teto.
- [x] Catálogo de referência do iptv-org: país, prateleira, logo oficial e +18,
      com `tvg-id` conferido contra o nome do canal.
- [x] Índice único (`src/channel_index.py`, `src/channel_index_build.py`) e as
      rotas `/api/categories`, `/api/channel-groups`, `/api/category-brands` e
      `/api/catalog.m3u` servidas por ele.
- [x] Hub: filtros de país, modalidade, emissora, categoria, qualidade, formato,
      saúde e classificação; abre em "Funcionando" e "Livre"; total do
      servidor no cabeçalho; faixa de filtros com rolagem no celular.
- [x] Precedência da categoria pelo grupo da fonte; rádio pelo bitrate e por
      grupo de diretório; outdoor em Entretenimento; gênero específico do
      pipeline vence palavra-chave genérica.
- [x] Card: edição brasileira primeiro, cópias de stream FAST consolidadas,
      nomes sem enfeite nem plataforma FAST, FIFA PLUS e FIFA+ num card, o
      player mostra o nome do card.
- [x] Proxy de logo aceita os logos do índice e responde sem recarregar o
      catálogo inteiro (de 150 s para menos de 1 s no primeiro acesso).
- [x] Playlist por país (`streamworks playlist-pais`) e funil do país.
- [x] Liberação parcial do cofre (5% e 25% para famílias).
- [x] `tools/ci/post_publish.sh` em todo run publicado (timer, cron ou bot) e
      rebuild automático da imagem quando o `main` anda.
- [ ] PR com Conventional Commits; `CI ok` verde; merge no `main`.
- [ ] Primeiro daily depois do merge: imagem reconstruída sozinha, índice e
      playlist do Brasil no log do run, índice publicado no host.
- [ ] Host de publicação com o código novo ([OPS-01](../ops/OPS-01-host-continuous-deploy.md)).

## Critérios de aceite

- [ ] Em produção, a aba Esportes filtrada por Brasil mostra SporTV, ESPN,
      Premiere, CazéTV, Canal OFF e GE, e nenhum filme, rádio ou canal de agro.
- [ ] `/api/channel-groups` responde do índice (`source: channel_index`) com o
      `run_id` do snapshot publicado, depois de um run disparado pelo bot.
- [ ] Gates de `AGENTS.md` verdes no PR, com exit code 0.

## Notas

A conferência visual de 2026-12-09 passou por navegador, viewport de iPhone,
Safari do iOS (simulador, que não reproduz vídeo nenhum na VM; o playback foi
confirmado no iPhone real) e Electron. Achados e correções no CHANGELOG.
