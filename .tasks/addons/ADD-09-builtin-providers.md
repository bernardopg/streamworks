---
id: ADD-09
title: "Provedores embutidos: lista M3U, conta Xtream Codes, portal Stalker e guia XMLTV"
status: In Progress
assignee: bernardopg
parent: ADD-00
priority: High
milestone: M8
sprint: S04
tags: [addons, iptv, android]
related_tasks: [ADD-01]
last_updated: 2026-12-28
---
## Descrição

O que todo player de IPTV aceita: o usuário cola a própria lista ou conta. Entram como provedores embutidos, com a mesma gestão dos addons.

## Passos de implementação

- [x] Lista M3U por URL ou arquivo, várias ao mesmo tempo, com atualização agendada e `M3uParser` existente. — servidor: `ListStore.add`/`add_file`, até 8 listas, releitura a cada 12 h (arquivo não se relê). Envio por `POST /api/addons/lists/upload`, gravado em disco aos poucos.
- [x] Conta Xtream Codes (`player_api.php`): ao vivo, filmes, séries, EPG curto e catch-up (`timeshift`). — lista `m3u_plus`; guia pelo `xmltv.php`; arquivo por `get_live_streams` (`tv_archive`); programas anteriores na ficha do canal, tocando pela URL `timeshift` no fuso do painel (`server_info.time_now`).
- [x] Portal Stalker/MAG (MAC + URL), atrás de uma interface própria e desligado até ser testado com um portal sintético. — `src/addon_stalker.py`, conferido contra o portal sintético de `tests/support/stalker_portal.py` (`tests/test_addon_stalker.py`, `tests/test_addon_deadline.py`).
- [x] Guia XMLTV do usuário somado ao guia do servidor; mapeamento por `tvg_id`. — `ListStore.guide_lookup` (dois índices `hub_guide.GuideIndex`: agora/depois e dias passados dos canais com arquivo); `/api/guide` completa o que o guia do servidor não tem, também pelo id do canal da lista.
- [x] Credenciais cifradas no aparelho; no servidor, segredo (CFG-03). URLs com usuário e senha nunca em log. — servidor: a URL fica só em `data/addon_lists.db` (0600) e não sai em API, log ou erro. Aparelho: a URL da lista e da conta ficam em `LocalAddonRegistry` (`EncryptedSharedPreferences`, chave no Keystore); a tela recebe só nome e contagens.
- [ ] Limites para a caixa de 1 GB: listas grandes em streaming, sem carregar tudo em memória. — servidor feito: pico de 1,7 MB de memória na carga, igual com 10 mil, 40 mil e 200 mil entradas (medido em 2026-12-08; `tests/test_addon_lists.py` confere dois tamanhos). Aparelho: `LocalListStore` lê linha a linha (linha com teto de 64 KB) e grava canais, filmes e episódios em arquivos na área privada; consultar é ler o arquivo do tipo pedido. Falta medir na caixa.

## Critérios de aceite

- [ ] Adicionar uma lista M3U e uma conta Xtream sintéticas pelo celular e pela TV e tocar um canal de cada.
- [x] Remover o provedor apaga os canais, o cache e a credencial. — servidor: `forget`; aparelho: `addonRemove` apaga o registro e o diretório da lista (`LocalAddonBackendTest`).
- [ ] Lista com 200 mil entradas sintéticas não estoura a memória na caixa.

## Notas

Desenho, decisões e limites em [addons.md](../../docs/architecture/addons.md).

2026-12-08: primeira fatia, no servidor e no Hub. Lista M3U por URL e conta
Xtream (pela lista `m3u_plus` da conta) viram addon interno
(`src/addon_lists.py`, `POST /api/addons/lists`): ao vivo, filmes e séries,
com releitura a cada 12 h. O Android e a TV já mostram e tocam o conteúdo
pela aba Addons, lido do servidor. Faltam: envio de arquivo, guia curto e
catch-up da API Xtream, portal Stalker, guia XMLTV e o modo standalone.

2026-12-08: formulário no celular. A tela Addons do app Android tem o quadro
"Sua lista ou conta" (lista M3U ou conta Xtream), que chama o mesmo
`POST /api/addons/lists` com o token do aparelho (escopo `addons`); o card
da lista mostra o resumo ("Lista M3U · 1 canal · 2 filmes · 1 série") e o
erro da última releitura. Validado no emulador contra um servidor isolado e
uma lista sintética: lista adicionada pelo app e filme da lista tocando no
player. A TV continua sem o formulário (lista, habilita e remove).

2026-12-08: envio de arquivo, guia XMLTV das listas e catch-up da conta
Xtream, no servidor e no Hub. Conferido na PWA com um painel Xtream
sintético (lista, `player_api.php`, `xmltv.php`, ao vivo e `timeshift` em
TS): arquivo e conta adicionados, canal ao vivo com "agora/a seguir" no
player, três programas anteriores na ficha e um deles tocando. Faltam o
portal Stalker e o modo standalone no aparelho.

2026-12-08: listas no aparelho, sem servidor. Conta Xtream sintética
adicionada no emulador de celular e canal ao vivo tocando. No aparelho ainda
não há guia nem catch-up (só pelo servidor). Falta a TV e a caixa de 1 GB.

2026-12-12: conta Xtream de verdade conferida no servidor (banco temporário,
apagado em seguida). A conta entrou em 22 s com pico de 34 MB: 2.281 canais,
33.955 filmes e 9.453 séries, guia pelo `xmltv.php` e 74 canais com catch-up.
O painel recusa com 403 agentes genéricos (`curl`, `Python-urllib`) e aceita
o `StreamWorks-addons/1` do baixador. Dois limites apareceram: a lista tem
323 mil entradas e o teto de 300 mil cortava o fim (sobe para 600 mil na
ADD-15), e nenhum canal traz `tvg-id`, então o guia do painel não casa por
esse campo. O daily do pipeline não é lugar para conta: o validador abre
dezenas de conexões por host e a conta aceita uma ou duas.

2026-12-28: portal Stalker no servidor e no Hub, com prazo total por leitura e
endereço do canal pedido só na hora de tocar. Nomes vindos do portal perdem
etiquetas HTML e links antes de aparecer na tela. O prazo é conferido depois de
cada bloco lido; não interrompe a escrita do bloco, que vai para arquivo local.
