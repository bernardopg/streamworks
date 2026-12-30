# Addons: provedores externos de catálogo, streams, legendas e servidores

Estado: **caminho com servidor implementado** no Hub, no Android e na TV
(contrato, registro, agregador, tela de Addons, fileiras no Cinema, seletor
de fontes e legendas, desde a 1.22.0), mais o verificador e o catálogo
exportado como addon e a resolução de torrent por conta debrid (Hub).
Faltam os provedores embutidos e o modo standalone do Android. As tarefas estão no épico
[ADD-00](../../.tasks/addons/ADD-00-addons-platform.md); o guia de uso é
[integrations/addons.md](../integrations/addons.md).

O StreamWorks hoje tem um catálogo só: o que o pipeline publica (ao vivo e VOD).
Este documento define como o usuário acrescenta provedores próprios, do jeito
que Stremio, Kodi e os players de IPTV (TiviMate, IPTV Smarters e afins)
permitem, sem transformar o app num executor de código de terceiros.

## O que os apps de referência fazem

| App | Como se estende | O que aproveitamos | O que não copiamos |
| --- | --- | --- | --- |
| Stremio | Addon é um serviço HTTP com `manifest.json` e recursos `catalog`, `meta`, `stream` e `subtitles`; instala-se por URL; a coleção de addons segue a conta | O protocolo (subconjunto compatível), a instalação por URL, a ficha com lista de streams por fonte | Catálogo central de addons da comunidade dentro do app |
| Kodi | Addon é código Python dentro do processo, distribuído por repositórios zip com dependências | Tipos de extensão (vídeo, PVR, legendas, metadados) e a ideia de repositório como lista de addons | Executar código de terceiros no app; skins |
| Players IPTV (TiviMate, IPTV Smarters, similares) | Não têm addons: aceitam várias listas M3U, contas Xtream Codes, portais Stalker e guias XMLTV | Provedores embutidos de lista, conta e guia, com catch-up e várias listas ao mesmo tempo | Painéis de revenda |
| Plex, Jellyfin, Emby | Servidor de mídia remoto com API própria | Conectores de servidor remoto (biblioteca, progresso, transcodificação do servidor) | Reimplementar o servidor |
| Clientes debrid e de torrent (Real-Debrid, AllDebrid, Premiumize, TorBox, TorrServer) | Resolvem um `infoHash` em link HTTPS ou em stream HTTP local | Resolvedor de `infoHash` plugável: debrid primeiro, motor de torrent como alternativa | Busca de torrents embutida |

## Decisões

1. **Addon é um serviço HTTP, nunca código dentro do app.** Vale para o Hub, o
   PWA e o Android. Motivos: o Android não roda Python, a caixa de 1 GB não
   aguenta um interpretador, e código de terceiros no processo é o maior risco
   de segurança dos apps de referência.
2. **Protocolo compatível com o do Stremio, com extensões nossas.** Um addon
   que funciona no Stremio instala aqui para `catalog`, `meta`, `stream` e
   `subtitles`. Extensões ficam em chaves com prefixo `streamworks` e são
   opcionais: `live` (canais ao vivo com `tvg_id`) e `epg` (agora/a seguir).
3. **Dois hospedeiros, uma biblioteca de regras.** No modo com servidor, o
   Control Room guarda os addons e agrega as respostas (o aparelho fala só com
   o gateway). No modo standalone do Android, o app chama os addons direto. As
   regras de validação são as mesmas e têm os mesmos vetores de teste nos dois.
   Em 2026-12-27 a AUD-32 propôs o aparelho chamar o addon direto também com
   servidor. Não vale: no host de publicação (2 núcleos), um catálogo de addon
   fora do cache custa perto de 43 ms de CPU e em cache 2,4 ms. Em troca, a URL
   do addon, que pode levar token, sairia do servidor; o cache deixaria de ser
   comum; e cada aparelho repetiria os pedidos.
4. **O app não distribui addons de terceiros nem lista de addons.** O usuário
   instala por URL, QR ou código de pareamento. O que um addon entrega é
   responsabilidade de quem o instalou; o app mostra esse aviso na instalação.
5. **Torrent não toca direto no aparelho na primeira versão.** `infoHash` é
   resolvido no servidor: debrid configurado pelo usuário, ou o motor de torrent
   do servidor (ADD-08), que expõe HTTP com `Range`. O aparelho só reproduz
   HTTP. Motor no Android fica para depois de medido na caixa de 1 GB.
6. **Addon do Kodi não roda aqui.** A ponte com o Kodi continua sendo a
   existente (`docs/integrations/kodi.md`): M3U e XMLTV publicados e "abrir no
   Kodi". No sentido contrário, o Kodi tem um addon de vídeo que lê o
   StreamWorks (ADD-13), descrito em [Addon do Kodi](kodi-addon.md).

## Contrato

### Manifesto

`GET <base>/manifest.json`, até 256 KiB, JSON UTF-8. Campos lidos:

| Campo | Regra |
| --- | --- |
| `id` | obrigatório, `[A-Za-z0-9._\|:@+~-]{3,128}` (o `\|` e o `:` aparecem em addons publicados, como o MediaFusion hospedado); identifica o addon na instalação e no cache |
| `version` | obrigatório, semver |
| `name`, `description`, `logo` | texto limitado (80 / 500 caracteres); `logo` fora de `https` é descartado |
| `resources` | lista de `catalog`, `meta`, `stream`, `subtitles`, na forma curta ou com `types` e `idPrefixes` |
| `types` | `movie`, `series`, `channel`, `tv` e os tipos de seção do Cinema: `anime`, `dorama`, `novela`, `novelinha`, `desenho`. Tipo desconhecido é ignorado, não reprova. `anime` é do protocolo (Kitsu, Torrentio): é o tipo do catálogo, e os itens dentro seguem `series` ou `movie` |
| `catalogs` | `type`, `id`, `name`, `extra` (`search`, `genre`, `skip`) |
| `idPrefixes` | filtra para qual id o addon é consultado (`tt`, `tmdb:`, próprio) |
| `behaviorHints` | `configurable`, `configurationRequired`, `adult`, `p2p` |
| `streamworks.live`, `streamworks.epg` | extensões opcionais (abaixo) |

Manifesto inválido não instala. Mudança de `id` numa atualização é tratada
como addon novo.

### Recursos

| Recurso | Caminho | Resposta lida |
| --- | --- | --- |
| Catálogo | `/catalog/{type}/{id}.json`, `/catalog/{type}/{id}/{extra}.json` | `metas[]`: `id`, `type`, `name`, `poster`, `posterShape`, `releaseInfo`, `genres`, `description` |
| Ficha | `/meta/{type}/{id}.json` | `meta` com `videos[]` (`id`, `title`, `season`, `episode`, `released`, `thumbnail`) |
| Streams | `/stream/{type}/{id}.json` | `streams[]`, um dos campos: `url`, `infoHash` (+ `fileIdx`, `sources`), `nzbUrl`, `externalUrl`, `ytId`; mais `name`, `title`/`description`, `subtitles[]`, `behaviorHints` (`notWebReady`, `bingeGroup`, `proxyHeaders.request`, `videoSize`, `filename`) |
| Legendas | `/subtitles/{type}/{id}.json` | `subtitles[]`: `id`, `url`, `lang` |
| Ao vivo (extensão) | `/streamworks/live.json` | `channels[]`: `id`, `name`, `logo`, `group`, `tvg_id`, `streams[]` |
| Guia (extensão) | `/streamworks/epg/{ids}.json` | mesmo formato de `/api/guide` (`now`, `next`) |

Tratamento de cada tipo de stream:

| Stream | Tratamento |
| --- | --- |
| `url` (HTTP, HLS, DASH) | toca no player nativo; `proxyHeaders.request` passa por `StreamHeaders.sanitize` (mesma lista de cabeçalhos permitidos do catálogo) |
| `infoHash` | com o motor de torrent ligado (ADD-08), toca pelo servidor, com o aviso de P2P; sem o motor, aparece desabilitado com o motivo. Com uma conta debrid, o item traz `debrid` e o player pede o link: [Resolvedores debrid](#resolvedores-debrid-add-07) |
| `externalUrl` | abre fora do app (navegador ou app do sistema), com confirmação |
| `ytId` | abre no app do YouTube quando existir; senão é ocultado |
| `acestream://<id>` e `nzbUrl` | precisam de resolvedor: [AceStream e NZB](#acestream-e-nzb-add-21) |

### Onde ficam os dados

| Modo | Registro de addons | Segredos |
| --- | --- | --- |
| Com servidor | SQLite `data/addons.db` (addon, URL, manifesto, ordem, estado, saúde) | URL de addon com token e chaves debrid são segredo: mesma guarda de CFG-03, nunca em log, API ou HTML |
| Standalone (Android) | arquivo no armazenamento interno do app | `EncryptedSharedPreferences`/Keystore, como a credencial do catálogo |

### API do Control Room (modo com servidor)

Todas atrás do bearer do aparelho quando chegam pelo gateway.

| Rota | Função |
| --- | --- |
| `GET /api/addons` | lista instalados, sem URL de configuração nem segredo |
| `POST /api/addons` | instala por URL (controle) |
| `GET /api/addons` → `can_manage` | diz se quem pede pode instalar e remover: token de controle, ou bearer de aparelho com o escopo `addons` |
| `POST /api/addons/update`, `/remove`, `/refresh` | habilita, ordena, libera adulto, remove e relê o manifesto (controle). O Control Room só fala `GET` e `POST`, como em `/api/devices/revoke` |
| `GET /api/addons/search?q=` | busca em todo catálogo que declara `search` |
| `GET /api/addons/catalogs` | fileiras disponíveis (addon, tipo, id, nome) e a estante de cada uma em `section`: `movie`, `series`, `live` ou uma seção do Cinema. `sections` lista as seções com fileira (`id`, `label`, `description`, `rows`). Regra em [Seções do Cinema](#seções-do-cinema) |
| `GET /api/addons/catalog/{addon}/{type}/{id}` | uma fileira, paginada, com cache; filme e série trazem `source` ([de onde o título toca](#de-onde-o-título-toca)) |
| `GET /api/addons/meta/{type}/{id}` | ficha: primeiro addon que responder, na ordem do usuário |
| `GET /api/addons/streams/{type}/{id}` | streams de todos os addons habilitados, em paralelo, com prazo por addon; cada item diz de qual addon veio |
| `GET /api/addons/subtitles/{type}/{id}` | legendas agregadas, com o caminho do proxy de cada uma |
| `GET /api/addons/subtitle?url=` | uma legenda que o agregador entregou, convertida para WebVTT (2 MiB); outra URL responde 404 |

`streams` e `subtitles` aceitam `?alt=<id>` (repetível): os outros ids do
mesmo título. Cada addon recebe o primeiro id que declara aceitar, o que liga
um título do VOD próprio (TMDB) a addons que usam `tt…` (IMDb). Os streams
saem ordenados (HTTP tocável, torrent em cache no debrid, torrent pelo motor do servidor ou por debrid que não informa o cache, externo e, por último, torrent sem quem o entregue; dentro de cada
grupo, da melhor qualidade para a pior) e trazem `quality`, `audio` e
`web_ready`, lidos do texto do addon.
| `GET /api/addons/torrent/<bilhete>/<nome>` | o arquivo do torrent, com `Range`, vindo do motor do servidor (ADD-08). O bilhete assinado sai de `/api/addons/streams` e é a credencial: o player não manda cabeçalho |
| `POST /api/addons/resolve` | resolve `infoHash` pela conta debrid do usuário: [Resolvedores debrid](#resolvedores-debrid-add-07) |
| `GET /api/addons/debrid`, `POST /api/addons/debrid/test` | contas debrid (definida ou ausente) e o teste de uma chave (só token de controle) |
| `GET /api/addons/acestream`, `POST /api/addons/acestream/test` e `/stop` | motor AceStream (definido ou ausente), o teste dele (só token de controle) e o fim de uma sessão |
| `GET /api/addons/acestream/<bilhete>/<arquivo>` | lista HLS e segmentos vindos do motor AceStream. Como no torrent, o bilhete é a credencial |
| `POST /api/addons/pair`, `/pair/status`, `/pair/send`, `/pair/finish` | leva a URL de um addon até a TV por um código curto: [Instalar por código](#instalar-por-código) |

As quatro rotas de escrita aceitam o token de controle ou o bearer de um
aparelho com o escopo `addons` (`device_tokens.SCOPES`), que fica fora do
token padrão: o dono o marca ao emitir. Pelo gateway elas chegam em
`POST /catalog/api/addons*`, sem cookie nem token de controle.

Módulos: `src/addon_contract.py` (validação, sem rede), `src/addon_fetch.py`
(busca com guarda de SSRF), `src/addon_registry.py` (SQLite),
`src/addon_hub.py` (agregador e rotas) e `src/addon_late.py` (catálogo que
passa do prazo).

### Addon que não respondeu

`/api/addons/catalog`, `/search` e `/catalogs` trazem `unanswered` (ADD-24):
uma lista, vazia quando todos responderam, com um item por addon que faltou.
Cliente antigo ignora o campo.

| Campo | Conteúdo |
| --- | --- |
| `addon`, `addon_name` | id e nome do addon. A URL nunca aparece |
| `status` | `timeout`, `circuit` (em pausa), `network`, `blocked`, `invalid`, `http_<código>`… |
| `reason` | motivo curto em pt-BR, para mostrar como "nome: motivo" |
| `pending` | `true` quando o servidor continua buscando em segundo plano |
| `catalogs` | fileiras que faltaram: `type`, `id`, `name`, `section` |

- **O aparelho espera 8 s, como antes.** O pedido lento segue por até 30 s e
  entra no cache; a próxima leitura já traz o catálogo. Uma nova tentativa
  nesse intervalo espera pelo mesmo pedido, sem abrir outro no addon.
- **No máximo oito pedidos seguem em segundo plano.** Os outros param nos 8 s
  (`pending: false`), para um addon lento com muitas fileiras não segurar os
  demais.
- **Resposta atrasada fica pelo menos 120 s no cache**, mesmo com `no-store`:
  sem isso ela nunca seria lida.
- **Nova tentativa:** peça só as fileiras de `catalogs`, em
  `/api/addons/catalog/{addon}/{type}/{id}` (com `?q=` se veio da busca). Em
  `/catalogs` o motivo é sempre a pausa: releia a lista e mantenha as fileiras
  abertas.

### Instalar por código

A TV mostra um código (e um QR); quem está no Hub, na PWA ou no app do celular
digita o código e a URL do addon; a TV recebe a URL e instala (ADD-05). O
servidor só leva a URL de um lado ao outro: **quem instala é a TV**, no
registro que ela usa (o do aparelho ou, com o escopo `addons`, o do servidor
por `POST /api/addons`). Módulo: `src/addon_pairing.py`. Exemplos em
`tests/fixtures/contracts/addons-pair*.json`.

| Rota (só `POST`) | Quem chama | Credencial | Corpo | Resposta |
| --- | --- | --- | --- | --- |
| `/api/addons/pair` | TV | bearer de aparelho com escopo `catalog` | `{}` | `code`, `ticket`, `expires_in`, `poll_seconds`, `page_url` |
| `/api/addons/pair/status` | TV | idem | `{ticket}` | `status`, `expires_in`, `addon`, `error` e, só em `received`, `url` |
| `/api/addons/pair/send` | Hub, PWA, celular | token de controle ou bearer com escopo `addons` | `{code, url}` | `status: "received"`, `receipt`, `addon`, `expires_in`, `poll_seconds` |
| `/api/addons/pair/status` | Hub, PWA, celular | token de controle ou bearer com escopo `catalog` | `{receipt}` | igual à da TV, sem `url` |
| `/api/addons/pair/finish` | TV | bearer com escopo `catalog` | `{ticket, installed, error?}` | `status` final |

As três rotas da TV também aceitam o token de controle. Pelo gateway elas
ficam em `POST /catalog/api/addons/pair*`. Tudo é `POST` para que código,
bilhete e URL nunca apareçam em caminho, histórico ou log de pedidos.

| `status` | Significado | O que a TV faz |
| --- | --- | --- |
| `waiting` | ninguém enviou ainda | espera `poll_seconds` e consulta de novo |
| `received` | a URL chegou; `url` e `addon` vêm na resposta | instala e chama `finish` |
| `installed` | a TV instalou | fim |
| `failed` | a TV recebeu e não instalou; `error` diz por quê | fim |
| `cancelled` | a TV saiu da tela antes do envio (`finish` com `installed: false`) | fim |
| `expired` | venceu, ou o bilhete é desconhecido | oferece um código novo |

- `code` tem 6 caracteres de `23456789BCDFGHJKMNPQRSTVWXZ`: sem os que se
  confundem na tela da TV e sem vogais. Quem digita pode usar minúsculas,
  espaço e hífen; a TV pode mostrar `KTR 4X9`.
- `ticket` e `receipt` são segredos de 256 bits. O código não consulta nada:
  quem o vê na tela só pode enviar, e só com credencial de gestão.
- Prazos vêm em segundos restantes, não em data: relógio de caixa de TV erra.
- `page_url` é o endereço da PWA com o código (`/app/#/addon-code/<código>`),
  para o QR. Sai de `STREAMWORKS_HUB_URL`; sem ela, do endereço que a TV usou,
  quando ela fala direto com o servidor na LAN. Vem **vazio** quando o servidor
  não sabe o próprio endereço, como pelo gateway sem a variável: a TV mostra só
  o código e o caminho "Hub → Configurações → Addons → Enviar para a TV".
- `addon` traz `id`, `name`, `version`, `description` e `logo`, ou `null`
  antes do envio.

Defesas:

- **Vida e uso:** o código vale 5 minutos e um envio aceito. Depois do envio a
  TV tem mais 5 minutos para buscar a URL, que é apagada no `finish` ou no
  vencimento. Até o `finish` a TV pode repetir a consulta: uma resposta perdida
  no Wi-Fi não perde o envio.
- **Força bruta:** além da credencial de gestão, 10 códigos errados em 5
  minutos, somando todos os clientes, bloqueiam novos envios (429) até a janela
  passar. São 387 milhões de códigos possíveis.
- **Por código:** no máximo 5 envios recusados (URL ruim, addon fora do ar);
  no quinto o código é descartado. O envio é reservado antes da inspeção: com
  cinco no ar, o excesso responde 429. No máximo 32 códigos abertos.
- **Rede:** o envio passa pela mesma normalização de URL, pela mesma guarda de
  SSRF e pelo mesmo validador de manifesto de `POST /api/addons`. URL recusada
  não chega à TV e o código continua valendo. Addon com `configurationRequired`
  responde `ok: false` com `configure_url`, como na instalação.
- **Segredo:** tudo fica na memória do processo; reiniciar o servidor invalida
  os códigos. Nada vai para disco nem log.

Erros vêm com `ok: false` e `error` em português: 400 (corpo, URL, manifesto ou
texto que não cabe em UTF-8; o estado do código não muda), 401
(credencial), 404 (código errado, usado ou vencido: a mesma mensagem para os
três), 409 (`finish` repetido ou vencido) e 429 (bloqueio, envios ou códigos demais,
com `retry_in` em segundos).

## Seções do Cinema

Filme e série dizem o formato do título. A seção diz de que estante ele é:
**Animes**, **Doramas**, **Novelas**, **Novelinhas** (minisséries em pé, de
episódios curtos) e **Desenhos** (ADD-23). A regra é uma só e vive em
`src/cinema_sections.py`, um módulo puro. O app Android repete a regra em
`addons/CinemaSections.kt` para funcionar sem servidor; os dois lados leem os
mesmos vetores, em `tests/fixtures/addons/section_vectors.json`.

| De onde vem | O que é lido | Exemplo |
| --- | --- | --- |
| Catálogo de addon | o tipo do catálogo, quando é um tipo de seção | catálogo `anime` do Kitsu |
| Catálogo de addon | o nome e o id do catálogo, quando o tipo é `movie` ou `series` | "Crunchyroll" é anime |
| Lista do usuário | o grupo (`group-title`, categoria do Saimo) de filmes e séries | `Series \| Dorama` |
| Catálogo próprio (VOD) | o gênero do título, que é o grupo declarado pela fonte | `Dramas Curtos` é novelinha |

- **Só o nome da estante é lido, nunca o título da obra.** Um filme chamado
  "A Novela" não vira novela.
- **A ordem das regras decide o empate:** novelinha, anime, dorama, novela,
  desenho. "Novelinhas" contém "novela", e "Dramas Curtos" não é dorama.
- **Canal ao vivo não tem seção.** "Canais \| [24H] Animes" continua sendo
  uma fileira de canais.
- **Grupo e gênero adultos não entram**, como nas outras fileiras.
- **O título não sai de Filmes e Séries.** A seção é mais uma porta para ele.

Numa lista do usuário, cada seção com grupo vira um catálogo a mais no
manifesto interno: o tipo e o id do catálogo são a seção (`anime`/`anime`), e
os itens dentro seguem `movie` ou `series`, com o mesmo id de sempre. A ficha
e os streams não mudam. Séries e filmes dos grupos da seção saem juntos, na
ordem da lista, com busca e paginação.

No catálogo próprio, `GET /api/vod/summary` ganha `sections` (`id`, `label`,
`description`, `movies`, `series`), só com as seções que têm título, e
`/api/vod/movies` e `/api/vod/series` aceitam `section=<id>`. Seção sem título
do tipo pedido, ou desconhecida, devolve lista vazia, não o catálogo inteiro.
A classificação dos gêneros roda uma vez por geração do catálogo: é um
`GROUP BY genre` sobre o banco, e o resultado só muda com o snapshot.

O Hub junta as duas respostas numa barra de cartões no topo do Cinema. A
seção escolhida filtra as fileiras de addon e o catálogo próprio ao mesmo
tempo; "Tudo" desfaz.

Um addon instalado antes desta versão teve os catálogos de tipo `anime`
descartados na instalação. Eles voltam sozinhos na releitura do manifesto
(a cada 24 horas) ou no botão de atualizar do addon.

O que fica para depois: a barra de seções no app Android e na TV e as seções
das listas no modo sem servidor do Android.

O acervo do Saimo chega às seções pelo `categorias.txt`, que em 2026-12-27
marcava anime, dorama e novela em milhares de séries. Os arquivos próprios
`links-animes.txt` e `links-doramas.txt` foram desligados na origem (404). O
`novelinhas.txt` continua publicado, mas os episódios e as capas respondem 403
a quem não é o app de origem, então o conversor não o lê: seriam 36 mil itens
sem nenhum tocável.

## Provedores embutidos: listas do usuário

Lista M3U e conta Xtream entram como **addon interno** (`src/addon_lists.py`).
O registro guarda o addon com a base `internal://lista/<chave>`; a busca HTTP
do agregador é embrulhada por `ListStore.wrap`, que atende essas URLs do
banco, no mesmo protocolo (manifesto, catálogo, ficha e stream). Por isso o
agregador, a tela de Addons, as fileiras do Cinema e o Android não sabem a
diferença: a lista habilita, ordena, busca e remove como qualquer addon.

- **Carga:** `addon_fetch.download` grava a lista em arquivo temporário (256
  MB no máximo, `http` aceito em host público, mesmas checagens de DNS e de
  redirecionamento); `parse_m3u` lê linha a linha e o SQLite
  `data/addon_lists.db` recebe lotes de 2 mil numa transação. Quem lê durante
  a carga vê a versão anterior; lista vazia ou falha desfaz tudo.
- **Releitura:** a cada 12 horas, em segundo plano, quando a lista é usada, e
  por `POST /api/addons/refresh`. Falha guarda o motivo e mantém o conteúdo.
- **Conta Xtream:** vira a URL `get.php?…&type=m3u_plus` da conta. A lista é
  a origem dos itens; a API do painel (`player_api.php`) completa o que ela
  não traz (ADD-16): arquivo de catch-up e id de guia (`epg_channel_id`) dos
  canais sem `tvg-id`, sinopse, elenco, ano, nota e capa das séries
  (`get_series`, casadas pelo nome), ano e nota dos filmes
  (`get_vod_streams`, pelo id do stream) e a sinopse do filme na primeira
  vez que a ficha abre (`get_vod_info`, 8 s de prazo, guardada). Os detalhes
  ficam na tabela `details` do banco. As respostas da API são lidas objeto a
  objeto, e cada pedido falha sozinho: sem a API a conta segue como lista. O
  que a lista já deu (grupo, capa, `tvg-id`) vale mais que o do painel.
- **Segredo:** a URL fica só no banco (0600). `GET /api/addons` devolve em
  `lists` o tipo, as contagens e o erro de releitura, nunca a URL.
- **Página conhecida:** addon interno serve 100 itens por página, então o
  agregador sabe que página incompleta é a última.

`POST /api/addons/lists` (`{kind: "m3u", name, url}`, `{kind: "xtream",
name, server, username, password}` ou `{kind: "saimo", name, url}` ou `{kind: "fast", name, provider}`
ou `{kind: "stalker", name, portal, mac}`) cria a
lista e a instala. Aceita o token
de controle ou o bearer de aparelho com o escopo `addons`, como as outras
escritas. Remover o addon apaga os itens e a credencial.

### No aparelho, sem servidor

O `LocalListStore` do Android lê os mesmos formatos (`ListFormats.kt`): M3U,
gzip, XSPF, PLS, JSON e o `canais.txt` e o `radios.txt` do Saimo, com as
fontes alternativas, os rótulos e as chaves ClearKey de cada canal. A pasta
do Saimo colada em "Lista M3U" entra do mesmo jeito que no servidor. Filme de
conta Xtream ganha sinopse e capa do painel ao abrir a ficha.

Ficam só com o servidor, de propósito: o acervo de filmes e séries do Saimo
(perto de 495 mil linhas, acima do teto de 300 mil itens do aparelho; a tela
diz isso), as fichas de série da conta Xtream (precisam da lista inteira de
séries do painel), o guia e o catch-up, e as fichas do TMDB.

### Capa e sinopse por TMDB

Filme e série de lista M3U ou do acervo do Saimo chegam sem capa. O cache de
fichas do TMDB que o pipeline mantém para o VOD (`data/cache/vod_metadata.db`)
é lido, sem escrita, para esses títulos (`src/addon_list_artwork.py`,
ADD-17): a chave é a mesma `match_key` do pipeline, com o ano ("Nome
(2015)"), então homônimo de outro ano não troca de capa.

- **Página do catálogo:** só o que já está em cache, numa consulta por
  página (2 ms para 100 títulos); a página nunca espera o TMDB.
- **Ficha:** sinopse, ano, nota e fundo completam o que a lista e o painel
  não deram.
- **Título fora do cache:** ao abrir a ficha, entra numa fila consultada em
  segundo plano, com orçamento diário (`STREAMWORKS_LIST_TMDB_DAILY_BUDGET`,
  padrão 300). O resultado vai para `data/addon_lists_meta.db`, porque o
  cache do pipeline é publicado pela máquina de cálculo. "Não achou" fica
  gravado; falha de rede tenta de novo depois.
- Sem `TMDB_API_TOKEN`, nada é consultado.

No acervo publicado do Saimo, 76% dos filmes e das séries de uma amostra já
tinham ficha no cache do pipeline.

### Streams DASH com ClearKey

ClearKey é a chave publicada junto do fluxo, não um DRM com servidor de
licença. Duas origens a trazem: a `chave: KID:CHAVE` do Saimo e, nas listas
M3U, o par do Kodi (`#KODIPROP:inputstream.adaptive.license_type=clearkey`
ou `org.w3.clearkey`, com `license_key=KID:CHAVE`). Licença por URL
(Widevine, PlayReady) não é ClearKey e continua sem tocar.

- **Contrato:** `behaviorHints.clearKeys` no stream, um mapa `KID -> chave`
  com 32 hexadecimais cada e até 8 pares (`addon_contract.clear_keys`). Um
  par malformado invalida o conjunto; no Saimo, a fonte sai da lista.
- **Banco:** `items.clear_keys` para a fonte principal e `clear_keys` dentro
  de cada alternativa em `items.alts`.
- **Hub:** o stream chega ao player como `clear_keys`, e o `VideoPlayer`
  entrega as chaves ao dash.js (`setProtectionData`, sistema
  `org.w3.clearkey`) antes de iniciar o fluxo.
- **Android:** as chaves ficam em memória pela URL da fonte
  (`AddonClearKeyStore`), e o player responde ao pedido de licença
  localmente (`LocalMediaDrmCallback`, sistema ClearKey do Media3).
- **DRM com servidor de licença:** entrada M3U com `license_type` Widevine
  ou PlayReady é marcada (`behaviorHints.drm`); o agregador a devolve com
  `playable: false` e o motivo, fora da escolha automática.



Painel de IPTV publica capa e logo em `http`. A tela não carrega isso direto
(a CSP do Hub só aceita `https`, e o navegador barra conteúdo misto), então a
imagem era descartada na leitura: numa conta real, 2.125 de 2.281 canais
ficavam sem logo (ADD-17). Agora:

- a lista guarda a imagem `http` ou `https` (`items.logo`, e `poster` e
  `background` em `details`);
- o contrato aceita `http` em pôster, fundo e miniatura
  (`addon_contract.image_url`); o logo do manifesto segue só `https`;
- o Hub pede a imagem `http` por `/api/logo-proxy` (`listImage` em
  `api/client.ts`); a `https` vai direto;
- o proxy só busca URL `http` que está na tabela `images` do banco das
  listas, refeita a cada carga (`ListStore.image_allowed`). Sem essa lista
  ele seria um proxy aberto. Imagem `http` de addon de terceiro não está
  nela e fica sem aparecer. Valem as defesas do proxy de logos: host
  público, tamanho, tipo de conteúdo e cache em disco.

No Android o tráfego em claro já é permitido (os streams são `http`), e o
contrato do aparelho e o `LocalListStore` aceitam a imagem `http`.

### Canais FAST direto da origem

Os canais FAST chegavam por listas de terceiros, que somem (um repositório
com listas do Pluto saiu do ar por DMCA em 2026-12-02) ou passam por proxy
de quem publica. O provedor embutido lê a origem (`src/addon_fast.py`,
ADD-20), tipo `fast` em `POST /api/addons/lists`
(`{kind: "fast", name, provider: "pluto"}`); não há URL do usuário.

- **Pluto TV:** `api.pluto.tv/v2/channels` devolve, numa chamada sem login,
  os canais da região do IP de saída do servidor, com categoria, logo,
  endereço HLS e a programação das próximas 12 horas.
- **Fluxo:** o endereço vem com os campos de sessão em branco. Cada pedido de
  stream preenche um identificador de aparelho e de sessão novos e leva
  `expires: true`, o mesmo campo do portal Stalker: o player do Hub pede outro
  endereço ao abrir e ao reconectar. A sessão nova é montada no servidor, sem
  chamar a origem.
- **Guia:** a programação da mesma resposta vira XMLTV na hora
  (`pluto_xmltv`) e entra no índice de guia das listas pelo id
  `<slug>.plutotv`.
- **Falha da origem:** a releitura mantém os canais anteriores e o erro
  aparece no card, como em qualquer lista.

#### O Pluto TV hoje só entrega um aviso

Em 2026-12-12 a origem respondia: 189 canais em 22 categorias, carga em 1,8 s e
8 de 8 fluxos de uma amostra com HTTP 200. Aquela medição olhou só o status. Em
2026-12-29, a partir da máquina de cálculo, a playlist de cada canal sorteado
foi lida até os trechos de vídeo:

| Endereço do fluxo | Canais | Amostra | Resultado |
| --- | --- | --- | --- |
| Catálogo, como o Hub monta | 189 | 30 | 28 com o clipe `takedownslates`, 2 sem resposta |
| Sessão do `boot`, como o `discover-fast` monta | 187 | 30 | 30 com o mesmo clipe |
| Identificador de canal inventado (controle) | — | 10 | 10 com o mesmo clipe |
| Listas de terceiros, pelo redirecionador `jmp2.uk` | 740 | 36 | 35 com outro conteúdo, 1 sem resposta |

O clipe diz "That's a wrap! Go to pluto.tv/where-to-watch". A playlist é válida
e o vídeo decodifica, por isso nada antes disto acusava. O servidor só entrega
o canal a quem se apresenta com a sessão do player oficial. Reproduzir essa
sessão seria se passar pelo aplicativo do Pluto para contornar a recusa, o que
a regra do levantamento abaixo proíbe. As listas de terceiros ainda funcionam
porque o redirecionador devolve um endereço já assinado
([detalhes](../reference/configuration.md#entradas-do-pluto-tv-que-ainda-vêm-de-terceiros)).
Por isso:

- `fast_pluto.only_notice` lê a playlist de até três canais. Se todos os que
  responderam mostram o aviso, a carga falha com o motivo. Provedor novo não é
  criado; no que já existe, os canais anteriores ficam e o cartão mostra o
  erro. Falha de rede, página HTML ou corpo vazio não contam como aviso, e a
  conferência toda dura no máximo 20 s. Ela usa a busca protegida de
  `addon_fetch`, porque é a playlist que escolhe o endereço da variante;
- `streamworks discover-fast` termina com erro e não grava M3U.

Desde 2026-12-30 o Hub não oferece Pluto TV em “Sua lista ou conta”. A API
e as listas já cadastradas continuam disponíveis. Se a origem voltar a
liberar os fluxos, a releitura de 12 horas recupera o provedor.

#### Um cliente para o Hub e para o pipeline

`src/fast_pluto.py` é o único código que fala com o Pluto TV: endereços,
validação e conversão de canal e de programação. `src/addon_fast.py` monta os
itens e o XMLTV do Hub; `fetch_fast_pluto` (`streamworks discover-fast`) grava
o M3U do pipeline.

- **Dois endereços, um formato:** o Hub usa o catálogo sem token
  (`api.pluto.tv/v2/channels`) e o pipeline usa a sessão com token
  (`boot.pluto.tv`). As duas respostas viram o mesmo `Channel`. O pipeline não
  passou para o catálogo porque o servidor do fluxo e o logo vêm de campos
  diferentes, e não foi possível provar contra o serviço real que os valores
  são iguais. `tvg-id`, nome, grupo, logo e endereço são a identidade do canal.
- **Transporte de quem chama:** o Hub usa a busca segura de `addon_fetch`. O
  pipeline usa `http_text`, que segue `ALL_PROXY` para escolher a região; o
  cliente confere os servidores que o boot indica (só `https` e sem
  credencial, ou host liberado em `STREAMWORKS_ADDON_ALLOWED_HOSTS`) antes de
  mandar o token.
- **Identidade:** `tests/test_fast_pluto.py` compara, byte a byte, o M3U de
  agora com o gravado pelo código anterior sobre a mesma resposta sintética.
- **Mudou no pipeline:** região sem canal, JSON inválido ou resposta acima de
  64 MB agora são erro e deixam o arquivo do dia como estava. Antes, a região
  vazia gravava um M3U só com o cabeçalho.

#### Levantamento das outras origens

Feito em 2026-12-28. A regra: API pública da própria origem, sem login, sem
contornar proteção e sem se passar por outro aplicativo. **Nenhuma das quatro
passou**, então nenhum provedor novo entrou.

**Limite do levantamento:** a rede da máquina usada recusa os endereços das
quatro origens. Nenhuma API foi chamada e nenhum termo foi lido na página
oficial. O que está abaixo vem de trechos devolvidos por busca e da
documentação de projetos de terceiros. "Não confirmado" quer dizer que não
apareceu fonte.

| Origem | API pública documentada | O que os projetos de terceiros usam | Validade do endereço | Decisão |
| --- | --- | --- | --- | --- |
| Samsung TV Plus | Não encontrada | Espelho de terceiro para canais, logos e guia, e um encurtador para o fluxo; nenhum projeto visto fala com a Samsung [1][2] | Muda a cada abertura; prazo não confirmado [2] | Reprovada |
| Plex | Não encontrada; um projeto chama o endereço de "API interna" [3] | Canais, grade e fluxo com `X-Plex-Token`, anônimo ou de conta [2][3][4] | Token anônimo de cerca de 6 horas, segundo a busca [4]; fluxo assinado a cada abertura [2] | Reprovada |
| Tubi | Não encontrada | Canais tirados da página `/live`; guia e fluxo num endereço interno do site [2] | Fluxo assinado e curto, pedido a cada abertura; prazo não confirmado [2] | Reprovada |
| Roku Channel | Não encontrada | Canais no endereço interno do site; o fluxo exige sessão anônima com estado e um pedido por abertura [2] | Assinado por abertura; prazo não confirmado [2] | Reprovada |

| Origem | Países | Termos de uso |
| --- | --- | --- |
| Samsung TV Plus | 24 em 2022 [5]; lista atual não confirmada | Os termos dos EUA e do Reino Unido proíbem acesso automatizado (scripts, rastreadores) e fora da interface da Samsung, e limitam a região [6][7] |
| Plex | Varia por país; lista não confirmada | Não confirmado: a busca não devolveu o texto oficial |
| Tubi | EUA, Canadá, Reino Unido, Austrália e México, segundo um guia [8] | Robôs e rastreadores proibidos, segundo o resumo da ToS;DR [9] |
| Roku Channel | EUA, Canadá e Reino Unido, segundo um guia [8] | Os termos do site proíbem robôs sem autorização [10]; os do canal limitam a aparelhos e players autorizados pela Roku [11] |

Motivos da reprovação:

- **Samsung TV Plus:** o que existe é lista e encurtador de terceiros, a
  dependência que esta tarefa quer tirar. Falar direto com o serviço esbarra
  nos termos.
- **Plex:** depende de token do aplicativo num endereço interno, sem
  documentação para uso externo. Há relatos de HTTP 403 no uso anônimo [12].
- **Tubi:** seria extrair a página e usar o endereço interno do site, contra
  os termos. Um projeto informa que o fluxo passou a pedir usuário e senha em
  setembro de 2026 [13].
- **Roku Channel:** exige reproduzir a sessão do player da Roku, e parte dos
  canais tem DRM [14].

**O Pluto TV e a mesma regra:** a versão europeia dos termos também exige
autorização prévia para acesso por robô ou script [15]. Um projeto afirma que os
fluxos pedem token desde 2026-01-26 [16], o que a medição de 2026-12-29 confirma.
O provedor fica, porque se recupera sozinho se a origem mudar; tirá-lo do
formulário é decisão do dono.

Uma origem volta à mesa se publicar API para terceiros ou der autorização por
escrito.

Fontes, consultadas em 2026-12-28 (as marcadas com "busca" só foram vistas em
trecho): [1] <https://github.com/matthuisman/samsung-tvplus-for-channels>
(busca); [2] <https://github.com/TheBinaryNinja/masqueradarr>;
[3] <https://github.com/dpopham/plex-iptv-channels> (busca);
[4] <https://github.com/BuddyChewChew/plex-alt-fast-channels> (busca);
[5] <https://en.wikipedia.org/wiki/Samsung_TV_Plus> (busca);
[6] <https://terms-us.samsungtvpm.com/US/TV_Plus_US_tos_202105_eng.html>
(busca, versão de 2021);
[7] <https://terms.samsungconsent.com/qr44tugzbt/TC/1.1/GBR/GBR_eng.html>
(busca); [8] <https://livenettv.mn/guides/free-live-tv-apps-alternatives> e
outros guias sem vínculo com as origens (busca);
[9] <https://edit.tosdr.org/documents/7991> (busca);
[10] <https://docs.roku.com/api/v1/published/tos/en/IE/text> (busca);
[11] <https://docs.roku.com/published/therokuchannel-userstermsandconditions/en/us>
(busca, cópia antiga); [12] <https://github.com/BuddyChewChew/plex> (busca);
[13] <https://github.com/BuddyChewChew/tubi-scraper> (busca);
[14] <https://github.com/kineticman/FastChannels/issues/95> (busca);
[15] <https://legal.paramount.com/uk/en/plutotv/terms-of-use> (busca);
[16] <https://github.com/4v3ngR/pluto_tv_scraper>.

### Portal Stalker

`src/addon_stalker.py` (ADD-09, experimental) fala com o portal; `ListStore`
guarda, relê e serve os canais como os das outras listas. Tipo `stalker` em
`POST /api/addons/lists` (`{kind: "stalker", name, portal, mac}`).

- **Desligado por padrão:** o addon entra com `enabled: false`. Fora da carga
  que o usuário pede (adicionar e atualizar), nada chama o portal até ele
  habilitar: o agregador já ignora addon desabilitado, e o guia das listas
  consulta o registro antes de pedir a programação.
- **Endereço da API:** o usuário cola o endereço da tela (`…/c/`). O handshake
  tenta `portal.php` e `server/load.php` ao lado dela, e o que responder fica
  em memória.
- **Token:** um por portal, só em memória. O handshake pede o token e o perfil
  o ativa. HTTP 401 ou 403, "Authorization failed" ou resposta fora do formato
  renovam o token uma vez e repetem o pedido. Só há um handshake por vez,
  porque em muitos portais o token novo derruba o anterior.
- **Canais:** `get_genres` e `get_ordered_list` página a página, até o total,
  uma página vazia ou uma repetida, com prazo de 5 minutos para a lista
  inteira. Os tetos de itens e de bytes das listas valem durante a leitura:
  passar deles, ou de 3 mil páginas, aborta a carga. Gênero ou canal `censored` vai para um grupo adulto, escondido como
  os outros. Falha no meio mantém os canais anteriores.
- **Link:** `create_link` a cada `GET /api/addons/streams`, sem cache. O stream
  leva `expires: true`, campo novo e aditivo: o player do Hub pede outro link a
  cada abertura e a cada reconexão, até seis vezes sem o canal firmar. Depois
  do ar, o caminho de reserva (proxy, conversão) também recebe o link novo. Canal sem link responde uma lista vazia e não conta como falha.
- **Guia:** `get_epg_info` vira XMLTV na hora e entra no índice das listas,
  pelo `xmltv_id` do canal ou por um id próprio.
- **Credencial:** portal e MAC ficam em `data/addon_lists.db`. O MAC vai no
  cookie e o token no cabeçalho; os dois só seguem um redirecionamento no
  mesmo servidor. Nome, grupo, logo e guia passam por um filtro que tira o
  MAC, em qualquer escrita aceita no cadastro, o host e os últimos tokens,
  também no meio de palavras e codificados. Portal que usa token com menos de 8
  caracteres é recusado, porque filtrá-lo apagaria pedaço de nome. O link do fluxo é repassado como o portal o fez.

### Servidores remotos

Jellyfin, Emby, Plex e uma pasta WebDAV também são addons internos (ADD-10),
com base `internal://servidor/<chave>`. Desenho, segurança, rotas e a análise
de SMB em [remote-servers.md](remote-servers.md). O Android e a TV declaram
`remote=1`, renovam o bilhete ao abrir a fonte e enviam a posição ao
gateway. As legendas passam pelo proxy de WebVTT do servidor.

### Outros formatos de playlist

Além do M3U em texto, a lista (por URL ou por arquivo) pode vir em
(`src/addon_list_formats.py`, ADD-19):

| Formato | Como é reconhecido | O que é lido |
| --- | --- | --- |
| gzip (`.m3u.gz`) | bytes `1f 8b` no começo | aberto para um temporário e reconhecido de novo |
| XSPF | `<?xml`/`<playlist` | `<track>`: `location`, `title` (ou `creator`), `album` (grupo), `image` |
| PLS | `[playlist]` | `FileN`, `TitleN` |
| JSON | `[` seguido de `{` | lista de objetos com `name`/`title`/`channel`, `url`/`stream_url`, `logo`, `group`, `tvg_id`, `referrer`, `user_agent` |

O formato sai do começo do arquivo, nunca da extensão nem do `Content-Type`.
Canal, filme ou episódio é decidido como no M3U (caminho da URL e
"S01E02" no nome).

Limites que valem como defesa: o gzip é aberto em streaming e recusado se o
conteúdo aberto passa do teto da lista (256 MB) ou se vem compactado duas
vezes; o XSPF com `DOCTYPE` ou entidade é recusado antes de chegar ao leitor
XML; o JSON é decodificado objeto a objeto, com 256 KB por objeto. Lista de
um formato reconhecido e sem nada aproveitável diz qual foi: "a lista XSPF
não tem entradas com nome e URL http(s)".

### Lista do Saimo

O Saimo TV publica dois endereços estáticos que não são M3U, e
`src/addon_saimo.py` converte os dois para os mesmos itens (tipo `saimo`):

- **Canais** (`canais.txt`): blocos `chave: valor`. `canal:` abre o canal e
  cada `fonte:` acrescenta uma fonte; `qualidade`, `nome`, `referer` e
  `agente` valem para a fonte logo acima. `radios.txt` (`nome|endereço|logo`)
  entra no grupo "Rádios".
- **Acervo** (`indice.txt`): filmes e séries fatiados por letra. O índice
  lista as bases (`base: N endereço`); cada fonte é `N:resto` ou um endereço
  inteiro. `filmes-<letra>.txt`, `series-<letra>.txt` e
  `series-<letra>-<n>.txt` trazem os títulos; `categorias.txt` vira o grupo
  (Anime, Dorama, Novela, Infantil).

O endereço informado é a pasta (a raiz ou um arquivo dela); o que não existe
ali é pulado, então o mesmo tipo serve aos dois endereços. A pasta colada como
lista M3U também entra: quando a lista falha e a URL não aponta para um
arquivo, o servidor a lê como Saimo (o celular e a TV só têm os modos lista
e conta). Um `canais.txt`
colado como lista M3U ou enviado como arquivo é reconhecido pela primeira
linha útil.

**Várias fontes por título.** O canal, o filme e cada versão de episódio são
um item só: a primeira fonte fica nas colunas de sempre e até 7 alternativas
em `items.alts` (JSON com `url`, `label` e `headers`); `items.label` guarda o
que diferencia a principal (qualidade, "Dublado", "Legendado" ou o nome dado
pela lista). `stream` devolve todas, na ordem da lista, e o seletor de
streams mostra o rótulo. Listas M3U seguem com `alts` vazio.

**Carga.** São perto de 190 arquivos. Os itens vão antes para um arquivo
temporário, uma linha JSON cada, e a transação do banco só abre com a rede
terminada. Arquivo ausente (404) é pulado; qualquer outra falha desfaz a
releitura e mantém o conteúdo anterior.

**Fica de fora:** base desligada pelo próprio Saimo (host `.invalid`), fonte
com chave malformada, o guia `epg.json` (não é XMLTV) e as capas do acervo
(o Saimo busca no TMDB pelo título).

O teto de itens por lista é de 600 mil (`MAX_ITEMS`): o acervo do Saimo tem
perto de 495 mil e uma conta Xtream real passou de 320 mil.

## O catálogo como addon (exportador)

O caminho inverso: `src/addon_export.py` responde o protocolo com o catálogo
publicado, em `GET /addon/<token>/…` (pelo gateway, `/catalog/addon/<token>/…`).

| Recurso | Origem |
| --- | --- |
| `manifest.json` | catálogos conforme o que existe: `streamworks-movies`, `streamworks-series` (VOD) e `streamworks-live` (canais), com `search`, `genre` e `skip` |
| `catalog` | `VodCatalog.movies`/`series` e `ChannelStore.get_channel_groups`, 100 por página |
| `meta` | filme e série com a ficha do cache TMDB; série com um vídeo por episódio; canal com o grupo |
| `stream` | a URL do catálogo, com `proxyHeaders` e `notWebReady`; canal entrega uma por variante; episódio repetido no catálogo vira vários streams |

Ids próprios têm o prefixo `streamworks:` (`movie:`, `series:`, `episode:`,
`tv:`). O recurso `stream` também declara `tt`: quando a ficha de um título
do VOD tem o id do IMDb, o addon responde nos títulos catalogados por outro
addon (`tt…` para filme, `tt…:temporada:episódio` para série). A ponte acha a
chave do título no cache de fichas (`keys_for_imdb`, pelo índice `meta_imdb`)
e os títulos por ela
(`VodCatalog.titles_matching`). A chave não tem o ano, então a ponte
descarta o título cujo ano difere do da ficha em mais de um (homônimos).

Autorização: clientes do protocolo não mandam cabeçalho, então o token do
aparelho vai no caminho e precisa do escopo `catalog`, porque as respostas
trazem as mesmas URLs de stream de `/api/vod/*`. Fora do gateway vale a regra
das leituras locais (sem token). O token do caminho nunca entra no log de
pedidos, a resposta leva `Access-Control-Allow-Origin: *` (a credencial é o
caminho, não cookie) e gênero adulto não é servido.

A mesma ponte serve ao agregador: `GET /api/addons/streams/{type}/{id}` põe
na frente da lista as fontes do VOD para o id pedido (ou um dos `alt`), com
`addon: "streamworks"`. Assim um título que veio de um addon de catálogo toca
pelo catálogo da casa quando ele tem o título. Essas fontes não passam pela
guarda de rede interna, que existe para URL de terceiro.

### De onde o título toca

Um addon de catálogo (Cinemeta, por exemplo) lista títulos sem saber quais
tocam. Nas fileiras e na busca, o servidor põe `source` em cada filme e série:

| `source` | Significado | No cartão (Hub e Android) |
|---|---|---|
| `own` | o catálogo da casa tem o título (mesma ponte: ficha, chave e ano) | "No catálogo" |
| `none` | não tem, e nenhum addon ligado declara `stream` para esse id | "Sem fonte", com a capa apagada |
| ausente | um addon de streams pode ter; só a ficha pergunta a ele | nada |

Sem servidor, o app Android decide sozinho pelos manifestos dos addons ligados:
marca `none` quando nenhum deles declara `stream` para o id. Não há `own` nesse
modo, porque o catálogo da casa é do servidor, e nenhum título é sondado.

As chaves do catálogo ficam num mapa em memória, montado uma vez por geração
do VOD (`VodCatalog.title_years`). Sem ele cada fileira faria uma varredura
por título. Em 27/12/2026, com o catálogo real e os 50 primeiros de cada
fileira do Cinemeta, a casa tinha 45 filmes e 48 séries; a marca custou de 10
a 25 ms por fileira, depois de 1,3 s na primeira.

## Segurança

- **SSRF:** o Control Room busca URLs que o usuário digitou. Só `https` (ou
  `http` para hosts explicitamente permitidos pelo dono, em
  `STREAMWORKS_ADDON_ALLOWED_HOSTS`), redirecionamento seguido no máximo
  três vezes e com cada salto conferido como o primeiro (os catálogos do
  Cinemeta redirecionam para um CDN), resolução de DNS conferida contra faixas privadas,
  loopback, link-local e o tailnet, a menos que o host esteja na lista de
  permitidos. A conexão usa o endereço já conferido, então uma segunda
  resposta de DNS não desvia o pedido. O aparelho em modo standalone aplica a
  mesma regra.
- **Stream para a rede interna:** o player pede ao servidor para sondar e, às
  vezes, retransmitir o stream. Um stream `url` cujo host não é público nem
  liberado volta como indisponível e não entra na lista da sonda e do proxy.
- **Limites:** prazo por addon (8 s catálogo, 12 s streams), tamanho por
  resposta (256 KiB manifesto, 2 MiB demais), no máximo 32 addons, 500 itens por
  página, 200 streams por título.
- **Sem execução:** nada de `eval`, WebView com a página do addon ou HTML do
  addon renderizado. A configuração (`/configure`) abre no navegador do sistema
  e volta por URL/QR.
- **Texto de addon é dado:** nomes e descrições são texto puro, com limite e
  sem marcação.
- **Cabeçalhos:** só os permitidos por `StreamHeaders`; `Authorization`,
  `Host` e `Cookie` de outra origem nunca são repassados.
- **Privacidade:** o app avisa que o addon vê o IP de quem consulta (o do
  servidor no modo com servidor) e o id do título pedido. Com `p2p`, avisa que
  o IP do servidor entra no enxame.
- **Adulto:** addon com `behaviorHints.adult` fica oculto até o dono liberar.
  Stream com cara de conteúdo adulto (addons de torrent devolvem arquivos
  falsos com nome de filme recente) é descartado, e a resposta diz quantos
  foram, salvo em addon adulto liberado.
- **Legenda:** o player desenha as falas como texto puro, sem a marcação do
  arquivo; o navegador só carrega e cronometra.

## Limites legais e de produto

O sistema é neutro quanto ao conteúdo, como um navegador ou um cliente de
torrent. O projeto não publica, recomenda nem embute addons de terceiros, e a
documentação e os testes usam só addons sintéticos. Fontes que a operadora ou
a lei bloqueiam não ganham contorno no app.

## Componentes a construir

| # | Componente | Onde | Tarefa |
| --- | --- | --- | --- |
| 1 | Contrato, validador de manifesto e vetores de teste | `src/addons/`, `apps/android/.../addons/` | ADD-01 |
| 2 | Registro, instalação, saúde e cache no servidor | Control Room, `data/addons.db` | ADD-02 |
| 3 | Agregador de catálogo, ficha, streams e legendas | Control Room, gateway | ADD-03 |
| 4 | Tela de Addons e fileiras no Hub/PWA | `apps/hub` | ADD-04 |
| 5 | Addons no Android e na TV (com servidor e standalone), instalação por QR/código | `apps/android` | ADD-05 |
| 6 | Seletor de streams e legendas externas no player | Hub e Android | ADD-06 |
| 7 | Resolvedores debrid | Control Room | ADD-07 |
| 8 | Motor de torrent no servidor (HTTP com `Range`) | contêiner próprio | ADD-08 |
| 9 | Provedores embutidos: lista M3U, conta Xtream Codes, portal Stalker, guia XMLTV | Android standalone e Control Room | ADD-09 |
| 10 | Servidores remotos: Jellyfin/Emby, Plex, WebDAV e SMB (NAS) | Control Room e Android | ADD-10 |
| 11 | [Progresso e listas](library-sync.md): Trakt/SIMKL e sincronização entre aparelhos | Control Room, Hub, Android | ADD-11 |
| 12 | SDK, addon de exemplo, verificador e o catálogo do StreamWorks como addon | `tools/addon_sdk/`, `src/addon_check.py`, `src/addon_export.py`, docs | ADD-12 |
| 13 | Ponte com o Kodi: addon de vídeo que consome o StreamWorks | `integrations/kodi/`, `tools/build_kodi_addon.py` | ADD-13 |
| 14 | Testes de contrato, fuzzing, E2E e documentação de uso | tudo | ADD-14 |

Ordem: 1 → 2 → 3 → 5 e 4 → 6 → 9 → 7 → 8 → 10 → 11 → 12 → 13, com a 14
acompanhando cada uma. O caminho mínimo útil é 1, 2, 3, 5 e 6: instalar um
addon por URL e tocar um stream `url` dele na TV.

## Motor de torrent no servidor (ADD-08)

Com o motor ligado, um stream `infoHash` toca como qualquer outro: o aparelho
pede `GET /api/addons/torrent/<bilhete>/<nome>` ao Control Room, que busca os
bytes no motor e os repassa, com `Range` (a busca no filme funciona). O
aparelho não fala com o motor nem com o enxame. O código é
`src/addon_torrent.py`.

- **Motor:** TorrServer (binário Go estático), no serviço `torrent` do compose,
  com a imagem fixada por digest. A API usada foi conferida na versão
  MatriX.152: `/echo`, `/torrents` (`add`, `get`, `drop`), `/settings` e
  `/stream`. libtorrent com um servidor HTTP próprio foi descartado: exigiria
  compilar a biblioteca na imagem e manter o servidor de `Range` aqui.
- **Desligado por padrão.** O serviço só sobe com `--profile torrent`, e o
  Control Room só o usa com `STREAMWORKS_TORRENT_URL` definida. Sem isso, o
  stream continua desabilitado com o motivo.
- **Sem disco.** O cache é em memória (`STREAMWORKS_TORRENT_CACHE_MB`, 128 por
  padrão): nada do filme é gravado. O teto de memória é o `mem_limit` do
  serviço (`STREAMWORKS_TORRENT_MEM_LIMIT`, 768 MB). Banda e conexões têm teto em `STREAMWORKS_TORRENT_DOWN_KBPS`,
  `STREAMWORKS_TORRENT_UP_KBPS` (128 por padrão) e
  `STREAMWORKS_TORRENT_CONNECTIONS`; o Control Room aplica esses valores no
  motor na primeira sonda.
- **Bilhete no caminho.** `<video>` e ExoPlayer não mandam cabeçalho de
  autenticação. O caminho leva um bilhete HMAC com validade de 6 h, emitido só
  por `/api/addons/streams` (que exige a credencial). O segredo é do processo:
  reiniciar o Control Room invalida os bilhetes, e o app pede os streams de novo.
- **Limpeza.** Um torrent por aparelho: abrir outro título tira o anterior do
  motor, se ninguém mais o lê. Torrent parado por 15 min sai do motor. O motor
  larga o enxame 30 s depois do último leitor.
- **Arquivo certo.** O `fileIdx` do protocolo é a posição do arquivo no
  torrent, a partir de 0. O motor numera a partir de 1 e na ordem do nome, não
  na do torrent, e a API dele não devolve a ordem original: num torrent com
  `www.YTS.AM.jpg` antes do `.mp4`, o `fileIdx: 1` do addon é o vídeo e o id 2
  do motor é a imagem. Por isso a escolha vai do sinal mais seguro ao menos:
  o arquivo com o nome que o addon mandou (`behaviorHints.filename`, que
  viaja no fim do caminho do stream); depois o arquivo do índice, se for um
  vídeo; por fim o maior arquivo de vídeo. Limite conhecido: num pacote com
  vários vídeos, sem nome e com a ordem do torrent diferente da do nome, o
  índice pode apontar o episódio errado.
- **Trackers.** Os `tracker:` de `sources` entram no magnet.
- **Ordem.** Stream HTTP direto vem antes do torrent pelo motor, que demora a
  começar e usa a banda de casa.

Riscos que ficam com quem liga o motor:

- **O IP de saída do servidor entra no enxame.** O Hub mostra esse aviso em cada
  stream P2P. `STREAMWORKS_TORRENT_PROXY` passa um proxy ao motor
  (`TS_PROXYURL`, com o modo em `STREAMWORKS_TORRENT_PROXY_MODE`, `TS_PROXYMODE`); o efeito sobre o tráfego com os pares não foi medido.
- **Formato.** O motor entrega o arquivo como está. MP4 com H.264 e AAC toca no
  Hub; MKV, HEVC ou AC-3 dependem do aparelho, e o Hub não converte esse
  stream.
- **Android standalone** não tem motor: sem servidor, torrent segue
  desabilitado.

## Resolvedores debrid (ADD-07)

Com uma conta debrid do usuário, um `infoHash` vira um link HTTPS comum, sem
P2P no servidor nem no aparelho. O código é `src/addon_debrid.py`; as chaves
ficam em `src/secret_store.py`.

### Decisão: ordem entre debrid e motor

1. Stream HTTP direto.
2. Torrent **em cache no debrid** (o serviço confirmou).
3. Motor de torrent local, **se o usuário o ligou**, no mesmo nível do torrent
   em que o serviço não informa o cache (Real-Debrid e AllDebrid).
4. O que abre fora do app e, por fim, o torrent que ninguém entrega.

Quando um stream tem os dois caminhos, o player tenta o debrid e só depois o
motor, com aviso na tela. **Nunca há queda do debrid para P2P com o motor
desligado:** o item só tem `url` quando o motor existe e responde; sem ela, a
falha do debrid é mostrada como falha.

### Contrato

`Resolver` tem dois métodos: `available(hashes)` devolve `True`, `False` ou
`None` (desconhecido) por hash; `resolve(hash, file_idx)` devolve o link ou um
erro estável. Desconhecido nunca vira "sim" nem "não": o item aparece sem o
selo "em cache", e só o pedido diz se toca.

Em `/api/addons/streams`, o item que uma conta pode entregar ganha
`debrid: {service, name, cached}`, com `cached` valendo `true` ou `null`.
`playable` continua querendo dizer "tem `url`", então um cliente que não
conhece o campo mostra o item como indisponível, com o motivo, em vez de abrir
um endereço vazio.

`POST /api/addons/resolve` recebe `info_hash`, `file_idx` (ou `null`) e
`filename` (`behaviorHints.filename`, opcional) e responde `url`, `filename`,
`size`, `service` e `name`. A URL entra na lista que a sonda e o proxy
aceitam, como a de qualquer stream de addon. A rota aceita o token de controle
ou o bearer do aparelho com o escopo `catalog`, o mesmo que lê os streams.

| `code` | HTTP | Quando |
| --- | --- | --- |
| `not_configured` | 409 | nenhuma conta definida |
| `invalid_key` | 409 | o serviço recusou a chave |
| `expired` | 402 | conta sem assinatura ativa |
| `refused` | 409 | o serviço bloqueou a conta ou o IP do servidor |
| `rate_limited` | 429 | limite de pedidos ou de uso; `retry_after` em segundos quando se sabe |
| `not_cached` | 404 | o título não está pronto, ou o serviço o recusa |
| `no_video` | 422 | o torrent não tem vídeo, ou o índice não existe |
| `unavailable` | 502 | serviço fora do ar, lento ou com resposta inválida |
| `no_usenet` | 409 | NZB numa conta que não aceita Usenet |
| `cancelled` | 408 | quem pediu fechou a conexão |
| `bad_request` | 400 | hash, índice ou nome inválido |

Nenhum erro é 401: para o aparelho, 401 significa que a credencial **dele**
não vale. Com mais de uma conta, o servidor tenta primeiro a que confirmou o
cache; se todas falham, responde o erro que o usuário pode corrigir.

### Regras

- **Só o que está em cache.** Um título que o serviço teria de baixar não vira
  download na conta: a resposta é `not_cached`.
- **Conta limpa.** A conta é listada antes de acrescentar. Se a chamada falha
  ou é cancelada, o que ela criou é removido, e o que já estava lá nunca é.
  Quando a resposta do acréscimo se perde, a conta é listada de novo para
  achar o torrent. Remoção que falha é repetida no próximo pedido (só na
  memória: reiniciar o servidor esquece). O torrent que tocou fica na conta,
  porque o link depende dele, e o próximo pedido o reaproveita.
- **Arquivo certo.** O nome que o addon mandou decide primeiro, depois o
  `file_idx`, depois o maior vídeo, como no motor. O nome vem antes porque a
  AllDebrid e a Premiumize não documentam a ordem em que listam os arquivos.
  Sem nome, num pacote com vários vídeos, o índice pode apontar outro episódio.
- **Prazos.** 10 s por pedido, 25 s por serviço e 40 s no total. A consulta de
  disponibilidade tem 4 s e fica 5 min em cache (até 4096 títulos por conta).
- **Limite de taxa próprio**, abaixo do publicado, e pausa pelo `Retry-After`
  sem nova tentativa.
- **Cancelamento.** O player aborta o pedido; o servidor percebe a conexão
  fechada entre um passo e outro e limpa a conta.
- **Segredo.** A chave só vai ao serviço, por HTTPS, sem seguir
  redirecionamento. Mensagens de erro são fixas: o texto do serviço é
  descartado. Link que contenha a chave é recusado. O Hub não grava o link:
  o "continuar assistindo" guarda o `infoHash` e pede outro.

### O que cada serviço oferece

| Serviço | Consulta de cache | Limite publicado → usado | Fluxo |
| --- | --- | --- | --- |
| [Real-Debrid](https://api.real-debrid.com/) | não: `/torrents/instantAvailability` saiu e responde o erro 37 | 250/min → 200/min | `addMagnet`, `info`, `selectFiles` (só o arquivo), `info`, `unrestrict/link`; remove com `torrents/delete` |
| [AllDebrid](https://docs.alldebrid.com/) | não: `/magnet/instant` saiu; o `ready` do envio só existe depois de acrescentar | 12/s e 600/min → 8/s e 400/min | `/v4/magnet/upload`, `/v4/magnet/files`, `/v4/link/unlock` (e `/link/delayed`); lista em `/v4.1/magnet/status` |
| [Premiumize](https://www.premiumize.me/api) | sim: `/cache/check` | não publicado → 60/min | `/transfer/directdl`, que não guarda nada na conta |
| [TorBox](https://api-docs.torbox.app/) | sim: `/torrents/checkcached` | 300/min → 200/min | `/torrents/createtorrent` com `add_only_if_cached`, `/torrents/mylist`, `/torrents/requestdl` |

### Não provado contra o serviço real

O desenvolvimento não teve conta nem acesso de rede às quatro APIs. O formato
veio de trechos das páginas oficiais acima, do SDK oficial da TorBox
(`@torbox/torbox-api`) e do código de um cliente aberto em uso
([StremThru](https://github.com/MunifTanjim/stremthru)); os testes usam um
servidor sintético (`tests/support/debrid_server.py`). Confira com uma conta
de verdade, em especial:

- a retirada das consultas da Real-Debrid e da AllDebrid, relatada por
  clientes abertos, e não por um aviso oficial encontrado;
- os textos de erro da Premiumize, que não tem código de erro;
- quanto a Real-Debrid demora para marcar como `downloaded` um torrent em
  cache (o servidor espera 5 s);
- se a ordem dos `files` da Real-Debrid e da TorBox é a do torrent;
- se o link vale para outro IP. No navegador e na TV pelo proxy, quem baixa é
  o servidor que pediu; no Hub desktop e no Android com reprodução direta, é o
  aparelho.

### Android e TV com servidor

O app mostra “Em cache” apenas com `cached: true`. Ao abrir a fonte, pede o
link por `POST /catalog/api/addons/resolve` com o bearer do aparelho.
Cancelar ou sair interrompe a chamada HTTP. Só há reserva pelo motor de
torrent quando o próprio item oferece o caminho. O player guarda a posição
pelo título e pede outro link ao tentar de novo. Histórico e favoritos
recebem uma referência local, sem a URL assinada. O modo sem servidor não
usa a conta debrid.

O link vence com o filme pausado ou o app em segundo plano. Ao voltar, o que já
estava no buffer toca, e o primeiro pedido recusado faz o app buscar outro link
no mesmo ponto. Renovar a cada volta à tela custaria uma pausa e um pedido à
conta sem necessidade. A renovação automática se repete só depois de o vídeo
andar e de um minuto da anterior. AceStream não renova sozinho: pede nova
confirmação.

A sessão usa até o fim a credencial com que abriu. O token fica gravado junto
do servidor dono dele, então trocar de servidor com um vídeo aberto não manda o
token novo ao servidor anterior.
Os dois ocupam uma só entrada cifrada, para uma gravação no meio da leitura não
juntar o dono antigo ao token novo. Todo cliente do app pede o token para o
endereço do próprio pedido, inclusive o catálogo, o índice, os favoritos e o
relato de reprodução.

`STREAMWORKS_DEBRID_TEST_ORIGIN` troca a origem das quatro APIs por
`<origem>/<serviço>` e existe só para os testes; o host também precisa estar
em `STREAMWORKS_ADDON_ALLOWED_HOSTS`.

## AceStream e NZB (ADD-21)

Dois tipos que addons da comunidade devolvem e que só tocam por algo que o
usuário configurou: um motor AceStream ou uma conta debrid com Usenet. O
código é `src/addon_acestream.py` (motor e sessões), `src/addon_debrid.py`
(NZB nas contas) e `src/addon_resolvers.py` (ofertas e rota de resolução).

### Como os addons os descrevem

| Tipo | Campo | Fonte | O que é aceito |
| --- | --- | --- | --- |
| NZB | `nzbUrl` | [Stream Object do SDK](https://github.com/Stremio/stremio-addon-sdk/blob/master/docs/api/responses/stream.md) | `http` ou `https`, com a mesma validação e a mesma guarda de rede interna das outras URLs. `ftp`, que o protocolo admite, não. `servers` traz usuário e senha de Usenet: é ignorado e nunca repassado |
| AceStream | `url` com `acestream://<id>` | sem campo no protocolo; é o que [um addon publicado](https://github.com/benedyktdryl/live-tv) faz | id de exatamente 40 hexadecimais. `externalUrl` com o mesmo esquema também vale, por ser o campo do que abre fora do app |

URL HTTP no mesmo item vence os dois. Formato fora disso é descartado, como
antes.

### Contrato

Em `/api/addons/streams`, `kind` pode ser `acestream` (com `ace_id`) ou `nzb`
(com `nzb_id`). Os dois vêm **sempre com `playable: false` e sem `url`**: um
aplicativo que não os conhece mostra o item indisponível, com o motivo. Quando
há quem entregue, o item traz `resolver: {service, name, cached}`, com `cached`
valendo `true` ou `null`, como em `debrid`. AceStream traz ainda `p2p` e
`notice`, o aviso do IP.

`POST /api/addons/resolve` aceita `{kind, id, filename}`, com o `ace_id` ou o
`nzb_id`, e responde como no torrent. Sem `kind`, a rota continua a da ADD-07.
No AceStream, `url` é um caminho do servidor. O `nzb_id` é um resumo do
endereço, que costuma levar a chave do indexador; o endereço fica na memória
do servidor, e um id desconhecido (servidor reiniciado, por exemplo) responde
410 `unknown_source`: é só abrir o título de novo.

Ordem na lista: NZB em cache junto do torrent em cache; NZB sem resposta de
cache junto do torrent nessa situação; AceStream depois, com o que abre fora do
app; por último, o que ninguém entrega. Cada tipo só usa o próprio caminho: um
NZB que falha não vira torrent nem AceStream. O player do Hub nunca passa
sozinho para um AceStream: ele só abre quando o usuário o escolhe. O mesmo vale
para "continuar assistindo" e para o próximo episódio: sem outra fonte, abre a
ficha.

### Motor AceStream

O motor é do usuário, em `ACESTREAM_ENGINE_URL` (tela de Addons ou `.env`).
API: [Start Playback](https://docs.acestream.net/developers/start-playback/) e
[API Reference](https://docs.acestream.net/developers/api-reference/).

| Passo | Pedido ao motor |
| --- | --- |
| Teste e saúde (30 s em memória) | `GET /webui/api/service?method=get_version`: não abre transmissão |
| Abrir | `GET /ace/manifest.m3u8?content_id=<id>&format=json&pid=<sessão>`, que devolve `playback_url`, `stat_url` e `command_url` |
| Esperar | lê `playback_url` até haver segmento, por até 45 s; no fim do prazo, `stat_url` diz se faltaram participantes |
| Tocar | lista e segmentos por `/api/addons/acestream/<bilhete>/…` |
| Encerrar | `command_url?method=stop` |

- **Rede local só com permissão.** O host precisa estar em
  `STREAMWORKS_ADDON_ALLOWED_HOSTS`, a mesma lista dos addons da rede. Sem
  isso, o motivo na tela diz o que fazer.
- **O motor não escolhe o destino.** Todo endereço que ele devolve, no JSON ou
  na lista, precisa ter o esquema, o host e a porta do próprio motor e ficar em
  `/ace/`, fora das rotas de controle. Um que não cumpra derruba a resposta
  inteira. Redirecionamento não é seguido.
- **O aparelho não vê o motor.** A lista sai com nomes da sessão no lugar dos
  endereços. O bilhete é HMAC, vale 12 h e some do log de acesso. Tipo de
  conteúdo que não seja áudio ou vídeo vira `application/octet-stream`.
- **Sessões.** No máximo 2 ao mesmo tempo (`STREAMWORKS_ACESTREAM_SESSIONS`, de
  1 a 8). O player encerra ao fechar, trocar de fonte ou sair da página; a
  esquecida é encerrada depois de 120 s sem pedido, por uma varredura que não
  depende de outro acesso. Trocar ou remover o motor encerra as abertas. Quem
  abre uma transmissão pede a parada uma vez em todo caminho de saída, desde que
  o motor tenha informado o endereço de parada; sem ele, resta o prazo do motor.
- **mpv.** A transmissão entregue ao mpv dura até ele fechar, não até o painel do
  Hub fechar. No desktop o processo principal avisa; na web, o Hub lê o estado do
  mpv do servidor a cada 10 s, só com a página aberta.
- **Memória.** Cada segmento passa inteiro pela memória, com teto de 64 MiB.

Erros: `not_configured`, `bad_address` e `blocked` (409), `busy` (429),
`no_peers` (404), `slow` (504), `offline`, `invalid`, `foreign` e `refused`
(502), `cancelled` (408), `ended` (410), `ticket` (403) e `missing` (404).

### NZB pelas contas

| Serviço | Usenet | Fluxo |
| --- | --- | --- |
| [TorBox](https://api-docs.torbox.app/docs/usenet) | sim | `usenet/checkcached` (MD5 do endereço), `usenet/createusenetdownload` com `add_only_if_cached`, `usenet/mylist`, `usenet/requestdl`; remove com `usenet/controlusenetdownload` |
| [Premiumize](https://www.premiumize.me/api) | sim | `transfer/create`, `transfer/list` por até 5 s, `item/details` ou `folder/list`; remove com `transfer/delete` e `item/delete` |
| Real-Debrid, AllDebrid | não | respondem "não aceita Usenet", sem pedido ao serviço |

- **O serviço recebe o endereço do NZB**, com a chave do indexador que houver
  nele, e é ele quem o baixa. O endereço não pode ser um redirecionamento.
- **TorBox:** ausência em `checkcached` conta como "não sei", porque o serviço
  não diz se normaliza o endereço antes do MD5. O envio tem limite publicado de
  60 por hora; o servidor para em 50.
- **Premiumize não tem consulta de cache nem envio "só se em cache" para NZB.**
  O servidor cria a transferência e a remove se ela não terminar em 5 s, então
  um NZB fora do cache começa a baixar e é interrompido. A pasta de uma
  transferência com vários arquivos só é lida se tiver o nome dela, e nunca é
  apagada: pode ser do usuário. Se a resposta da criação se perder, a
  transferência fica na conta, porque a lista não diz de que endereço veio.

### Não provado contra o serviço real

Não houve motor AceStream, conta nem acesso de rede às páginas oficiais: o
formato veio de trechos delas num buscador, do SDK do Stremio e do SDK oficial
da TorBox no npm. Os testes usam `tests/support/acestream_server.py` e
`tests/support/debrid_server.py`. Confira, em especial:

- se o motor monta os endereços com o host do pedido. Se responder com outro
  (`127.0.0.1` atrás de um proxy, por exemplo), o servidor recusa;
- se todo segmento fica em `/ace/`, e se motor antigo aceita `content_id` (a
  documentação antiga usa `id`);
- o formato de erro do motor e os codecs: não há conversão, então HEVC, AC-3 ou
  MP2 dependem do aparelho;
- na Premiumize, se `src` aceita o endereço de um NZB, o `id` na resposta de
  `transfer/create` e os campos `file_id` e `folder_id`. A API oficial cita NZB
  de passagem, sem dizer isso com todas as letras;
- na TorBox, a resposta a um NZB fora do cache.

### Android e TV com servidor

O app envia `kind`, `id` e `filename` à mesma rota do debrid. A troca
automática pula AceStream. Para abrir o motor, inclusive depois de uma
retomada, é preciso confirmar o aviso de P2P. O foco começa em “Cancelar”.
Ao trocar, fechar ou destruir a tela, o app envia o caminho original em
`POST /catalog/api/addons/acestream/stop`. O pedido é assíncrono e depende
da conexão. Sem servidor, o app continua descartando os dois tipos.

## Dependências e pré-requisitos

- **CFG-03** (segredos fora de texto cru) antes de ADD-07, que guarda chaves debrid.
- **UX-06** (página de detalhes) e **UX-08** (player) definem onde o seletor de
  streams e as legendas aparecem; ADD-06 usa esses componentes.
- **ATV-11** (texto com o D-pad) antes da instalação por URL na TV; o
  pareamento por QR/código dispensa digitar a URL no controle.
- Motor de torrent: o homelab é x86-64-v1 (Phenom II, sem SSSE3/SSE4.1) com
  pouca memória; o binário precisa ser testado lá, com `mem_limit`, ou rodar na
  máquina de cálculo. Disco de cache no SSD, não nos HDDs SMR do NAS.
- Media3: legendas externas entram por `MediaItem.SubtitleConfiguration`;
  conferir WebVTT e SRT no Android 7.
