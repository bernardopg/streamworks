---
id: ADD-09
title: "Provedores embutidos: lista M3U, conta Xtream Codes, portal Stalker e guia XMLTV"
status: In Progress
assignee: bernardopg
parent: ADD-00
priority: High
milestone: M8
tags: [addons, iptv, android]
related_tasks: [ADD-01]
last_updated: 2026-12-08
---
## Descrição

O que todo player de IPTV aceita: o usuário cola a própria lista ou conta. Entram como provedores embutidos, com a mesma gestão dos addons.

## Passos de implementação

- [ ] Lista M3U por URL ou arquivo, várias ao mesmo tempo, com atualização agendada e `M3uParser` existente.
- [ ] Conta Xtream Codes (`player_api.php`): ao vivo, filmes, séries, EPG curto e catch-up (`timeshift`).
- [ ] Portal Stalker/MAG (MAC + URL), atrás de uma interface própria e desligado até ser testado com um portal sintético.
- [ ] Guia XMLTV do usuário somado ao guia do servidor; mapeamento por `tvg_id`.
- [ ] Credenciais cifradas no aparelho; no servidor, segredo (CFG-03). URLs com usuário e senha nunca em log. — servidor feito: a URL fica só em `data/addon_lists.db` (0600) e não sai em API, log ou erro. Falta o aparelho (standalone).
- [ ] Limites para a caixa de 1 GB: listas grandes em streaming, sem carregar tudo em memória. — servidor feito: pico de 1,7 MB de memória na carga, igual com 10 mil, 40 mil e 200 mil entradas (medido em 2026-12-08; `tests/test_addon_lists.py` confere dois tamanhos). Falta o leitor do aparelho.

## Critérios de aceite

- [ ] Adicionar uma lista M3U e uma conta Xtream sintéticas pelo celular e pela TV e tocar um canal de cada.
- [ ] Remover o provedor apaga os canais, o cache e a credencial.
- [ ] Lista com 200 mil entradas sintéticas não estoura a memória na caixa.

## Notas

Desenho, decisões e limites em [addons.md](../../docs/architecture/addons.md).

2026-12-08: primeira fatia, no servidor e no Hub. Lista M3U por URL e conta
Xtream (pela lista `m3u_plus` da conta) viram addon interno
(`src/addon_lists.py`, `POST /api/addons/lists`): ao vivo, filmes e séries,
com releitura a cada 12 h. O Android e a TV já mostram e tocam o conteúdo
pela aba Addons, lido do servidor. Faltam: envio de arquivo, guia curto e
catch-up da API Xtream, portal Stalker, guia XMLTV, o formulário no Android
e o modo standalone.
