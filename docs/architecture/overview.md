# Arquitetura

## Visão geral

StreamWorks possui um núcleo Python, duas aplicações distribuíveis e um único
entrypoint. O Hub Electron e a PWA compartilham integralmente o renderer React;
o Android é nativo e mantém cache próprio para funcionar sem um servidor.

```text
streamworks
  ├─ desktop ──> apps/hub ──> src/control_room_server.py
  ├─ web ──────> apps/hub/out/renderer + servidor Python
  └─ comando ──> src/iptv_ops.py ──> src/iptv_pipeline.py

apps/tizen ────> gateway ──> Control Room, catálogo e mídia
apps/android ──> fontes/config embarcadas ──> catálogo/cache no dispositivo
```

## Componentes

### Hub (`apps/hub`)

Electron inicia o backend local, registra o protocolo seguro `iptv://`, expõe
somente IPCs selecionados pelo preload e apresenta o launcher central. O
renderer React contém catálogo, player, busca, favoritos, histórico,
estatísticas, configuração e diagnóstico.

O build do renderer também é servido em `/app/` pelo backend local, portanto
não existe uma segunda implementação web. Esse caminho não é publicado no
host de publicação — veja [Topologia de frontend](#topologia-de-frontend).

### Núcleo (`src`)

- `streamworks_hub.py`: orquestra desktop, PWA, instalação e CLI.
- `iptv_ops.py`: comandos de operação e integrações.
- `iptv_pipeline.py`: descoberta, fetch, merge, normalização e validação.
- `iptv_catalog.py`: catálogo SQLite/WAL, migrações, identidade canônica,
  proveniência, cache e publicação atômica de snapshots.
- `iptv_http.py`: preflight HTTP assíncrono, retries com orçamento e controle
  adaptativo por host.
- `iptv_logo.py`: coleta opcional, limitada e segura de logos.
- `control_room_server.py`: API, catálogo, proxy de mídia e automação local.
- `control_room_overview.py`: visão geral da aba Operações
  (`/api/operations/overview`) e catálogo de presets com benchmark. Só lê
  arquivos: o cron do Docker, `data/run-state/latest-*.json` (VPN e egress do
  último run), `data/performance_history.json` e a presença das variáveis do
  `.env`, nunca os valores.
- `reporting/dashboard/`: template de relatório HTML gerado; não é um app.

### Android (`apps/android`)

Porta a normalização e categorização essenciais para Kotlin. O catálogo é
gravado atomicamente no dispositivo, favoritos e histórico são locais, e o
Media3 seleciona HLS, MPEG-TS, DASH claro ou mídia progressiva.

### Samsung TV (`apps/tizen`)

O [cliente Tizen](../platforms/samsung-tizen.md) carrega a mesma interface
local no widget e no módulo TizenBrew. A navegação funciona com as teclas
do controle. O cliente lê o catálogo do servidor, mantém os favoritos no
dispositivo e pode reproduzir por AVPlay ou HTML5 com hls.js. O build copia
a dependência do lockfile do Hub. O app da TV não depende do Electron.

### Site público (`site`)

Site estático em Astro, publicado em
<https://streamworks.bebitterbebetter.com.br> pelo workflow `site.yml`. A
página inicial lê a versão e os destaques do `CHANGELOG.md`, e as páginas de
documentação são os próprios Markdown do repositório (lista em
`site/src/lib/navigation.ts`), com links relativos reescritos para o site ou
para o GitHub. Não é outra interface do produto: só apresenta o projeto.

## Fluxo de dados

```text
config/sources.txt
  → ingestão com run_id e proveniência
  → parsing M3U
  → normalização, deduplicação auditável e taxonomia
  ├─ canais → validação linear → functional.m3u → Ao vivo
  └─ VOD → validação independente → vod.m3u + vod.db → Cinema
  → snapshots imutáveis e ponteiros atômicos separados
  → API / Hub / PWA / Kodi
```

O catálogo linear e o VOD possuem domínios de publicação distintos. O daily
não espera o VOD, e uma falha em filmes/séries não altera quarentena, cache de
histerese, snapshot ou playlist de canais. O Hub expõe as rotas hash `#/live/*`
e `#/cinema`; Cinema consulta `/api/vod/*` no banco SQLite da geração VOD.

### Ficha dos títulos do VOD

A ficha dos títulos (pôster/backdrop HD, sinopse, elenco, duração, classificação
indicativa, notas e temporadas) vem do TMDB, com OMDb opcional para IMDb, RT e
Metacritic. Ela fica em `data/cache/vod_metadata.db`, fora do snapshot: `vod.db`
não muda de schema nem de hash, e `/api/vod/*` anexa `meta` e `audio` por página
com leitura somente leitura. `streamworks vod-enrich` e o hook pós-publicação do
VOD preenchem o cache só quando `TMDB_API_TOKEN` existe. Uma falha de rede vira
aviso e nunca derruba a geração. O áudio (`legendado`/`dublado`/`dual`) sai das
marcas do título, porque nenhuma API sabe o que *este* stream carrega.

Antes da busca, o título é limpo: entidade HTML (`&#039;`), texto com a
codificação trocada, ano repetido e marcas da fonte (`latino`, `eng sub`) saem.
Karaokê, clipe, cinejornal, conteúdo adulto e minissérie vertical ficam fora da
busca e mantêm a capa da fonte, porque o TMDB só tem deles a ficha de um filme
homônimo. A regra lê a estante (`cinema_sections.uncataloged`), e não o título.

O casamento do título com a obra segue esta ordem, e para na primeira resposta:

1. **Dicionário revisado** (`src/vod_title_aliases.json`): o id do TMDB que
   alguém conferiu, pela chave `título|ano`. Ele não expira e troca a ficha em
   cache que aponta para outra obra. Correção nova entra ali, não no cache.
2. **Capa de uma obra já conhecida** com o mesmo nome. Ela separa homônimos sem
   ano ("Peter Pan"). O ano escrito vence a capa.
3. **Id do IMDb** no `tvg-id`, se o título e o ano não o desmentem.
4. **Busca por título** em pt-BR e en-US, com numeral romano, conectivo,
   títulos alternativos e título de duas ou três línguas colado. A capa da fonte
   desempata homônimos antes da popularidade.
5. **Duas provas juntas:** capa do TMDB com título compatível, ou título
   cortado num separador com o ano exato. Duas obras possíveis ficam sem ficha.
6. **Coleção do TMDB**, para a sequência numerada que ele chama pelo subtítulo
   ("Shrek 4").

A capa nunca decide sozinha, porque as fontes repetem a capa de outra obra.
Duas regras a contêm: o número da sequência no nome vence a capa ("Farol 1" não
recebe a ficha de "Farol XI"), e a capa de uma obra antiga e quase sem votos não
vence um homônimo famoso e mais novo. Um título sem correspondência é consultado de novo em 7 dias ou
quando `MATCHER_VERSION` muda; suba essa versão ao mudar as regras.

A geração do `vod.db` separa o que não é filme nem série. Partidas e comerciais
viram `recording`; curta cadastrado como série de um episódio vira filme no
gênero "Curtas e especiais". Um filme que a fonte cortou na vírgula recupera o
título inteiro pelo dicionário ou pela ficha em cache.

No Telegram, `/enrich` enfileira o `vod-enrich` na mesma fila durável do daily e
do full (`data/pipeline-queue`), então o runner nunca o roda em paralelo com a
validação. O estado vai para `data/run-state/latest-vod-enrich.json`, e é dele
que o bot tira três coisas:
- o progresso;
- a cobertura mostrada no `/vodstatus`;
- o aviso único de conclusão, enviado pela outbox.

M3U e XMLTV são contratos de saída. O catálogo é estado local e, enquanto
`IPTV_CATALOG_MODE=shadow`, não altera a exportação. `playlists/current.json`
é o ponteiro atômico para o snapshot consistente; detalhes operacionais e
recuperação estão em [Catálogo e snapshots](../operations/catalog.md).

## Onde roda

Desde 2026-12-05 a operação tem dois papéis (detalhes em
[Stack Docker](../operations/docker-local.md)):

- **Máquina de cálculo:** roda fetch, validação, VOD, guia e relatórios em
  contêineres disparados por timers do systemd do usuário. O `catalog.db` fica
  aqui.
- **Host de publicação:** roda só o control-room, o gateway (Caddy) e o
  unbound. Recebe cada snapshot por `tools/ci/publish_to_host.sh`, que troca o
  `current.json` por último. Tokens de aparelho e preferências do Hub são dele.

O daily só troca o ponteiro se o novo catálogo não cair mais que
`IPTV_PUBLISH_MAX_DROP_PCT` (30%) em relação ao publicado; acima disso o run
fica segurado até `streamworks publish-held` (ver
[Catálogo e snapshots](../operations/catalog.md)).

## Topologia de frontend

Há um único renderer React, mas ele não é publicado no servidor remoto:

| Superfície                        | Quem serve                        | Onde                                   |
| --------------------------------- | --------------------------------- | -------------------------------------- |
| Renderer React (Hub desktop)      | Electron, a partir do bundle local | `streamworks` / `streamworks desktop`  |
| Mesmo renderer como PWA           | backend Python na LAN             | `streamworks web` → `http://HOST:8472/app/` |
| Playlists, dashboard e API do Hub | gateway no host de publicação     | `https://<host>/p/<token>/…`           |
| Contrato dos aparelhos            | gateway → control-room            | `https://<host>/catalog/…`             |

O gateway (`deploy/docker/Caddyfile`, atrás do Tailscale Funnel) expõe
**somente** estas rotas; qualquer outro caminho responde 404:

- `/p/<token>/playlists/` e `/p/<token>/dashboard/`: arquivos estáticos;
  `/p/<token>/api/vod/*` e `/p/<token>/api/guide`, para o Hub desktop ler o
  Cinema e o guia pela mesma URL privada.
- `/catalog/api/catalog-snapshot` e `/catalog/api/catalog-v2/*`: leitura do
  catálogo pelos aparelhos.
- Rotas com o bearer de cada aparelho: preferências, addons, eventos de
  reprodução e leitura de VOD, guia, estatísticas e categorias.
- `/catalog/addon/*`: o catálogo publicado como addon, com o token no caminho.

Nenhuma rota devolve cookie, e o token de controle não passa pelo gateway.
Não existe `/app` em produção: `/app/` é servido pelo backend local quando
você roda `streamworks web`, e o cliente Android fala direto com o contrato,
sem passar por HTML.

Consequência operacional: publicar o Hub não implica publicar UI no host, e
mudanças de renderer chegam ao usuário por release do Hub — não por deploy do
servidor.

## Estado versionado e local

Versionado: código, configuração pública, testes, documentação, assets e
packaging. Local: playlists, dados gerados, logs, caches, builds, bancos,
credenciais e artefatos de análise.

## Princípios

1. Uma implementação por capacidade e um entrypoint público.
2. Desktop e web compartilham renderer, tipos e testes.
3. O backend é local-first e rejeita mutações sem token.
4. Android não depende da estação desktop para abrir o catálogo salvo.
5. Assets derivam dos mestres versionados por script determinístico. O
   pipeline completo está em [Ícones e identidade visual](../reference/icons.md).
