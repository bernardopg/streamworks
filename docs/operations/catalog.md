# Operação do catálogo e snapshots

O catálogo é um banco SQLite local (`data/catalog.db`) que registra a origem,
identidade canônica, classificação, validação e observações de logo de cada
stream. Ele não é uma fonte pública de URLs nem substitui M3U/XMLTV enquanto o
modo estiver em `shadow`.

## Operação diária e consistência

`streamworks daily` cria um `run_id` UUID e executa descoberta, coleta, merge,
normalização, validação, perfis e dashboard no diretório temporário daquela
execução. Ao terminar com sucesso, ele:

1. grava um snapshot imutável em `playlists/snapshots/<run_id>/`;
2. calcula SHA-256 de cada artefato e grava `manifest.json`;
3. troca atomica e duravelmente `playlists/current.json`;
4. atualiza os arquivos legados em `playlists/current/` para clientes que
   ainda não entendem o ponteiro.

Consumidores que leem mais de um artefato devem resolver `current.json` e
conferir `manifest.json`; não devem combinar arquivos individuais de
`playlists/current/`. Uma falha antes da publicação preserva o snapshot e o
ponteiro anteriores.

O Control Room usa esse mesmo ponteiro e anexa ao payload de canais o `run_id`
e metadados opcionais do catálogo (classificação, confiança, validação e estado
da logo). A associação é feita no processo local por fingerprint HMAC; a API
não recebe nem retorna uma URL adicional ou referência secreta. Clientes que
não conhecem os campos continuam consumindo M3U normalmente.

Na máquina de cálculo, o timer `daily` chama `streamworks cli daily` (não
estágios isolados) por `tools/ci/laptop_job.sh`, para que coleta, validação,
catálogo e publicação pertençam ao mesmo `run_id`. Na imagem Docker, o
launcher localizado em `/opt/streamworks/streamworks` detecta e reexecuta
automaticamente `/opt/streamworks/.venv/bin/python`; portanto os comandos
abaixo funcionam tanto com a virtualenv ativada quanto por chamada direta.
Uma instalação sem `data/catalog.db` ou `current.json` começa em modo seguro:
o primeiro `daily` cria o estado; exportação/cutover permanecem bloqueados até
que exista evidência suficiente.

## Comandos de diagnóstico

Todos os comandos retornam JSON e ocultam URLs, credenciais e tokens.

```bash
# estado, tamanho e contagem das tabelas locais
streamworks catalog-stats

# PRAGMA integrity_check do SQLite e integridade do ponteiro do snapshot
streamworks catalog-verify

# execuções recentes e o respectivo run_id
streamworks runs --limit 20

# simula a compactação; só VACUUM com confirmação explícita
streamworks catalog-compact
streamworks catalog-compact --apply

# cobertura e acessibilidade de logos declaradas (não altera elegibilidade)
streamworks logos

# acessibilidade e assinatura XMLTV de todas as fontes EPG
streamworks epgs
```

`epgs` grava `data/reports/<data>/epg_report.json` sem persistir URLs,
credenciais ou erros brutos do downloader. O probe baixa somente o prefixo
necessário para reconhecer a raiz XMLTV, inclusive em guias gzip; a etapa faz
parte de cada `daily` e da validação exaustiva.

`logos` grava `data/reports/<data>/logo_report.json`. O relatório separa logo
declarada, acessível, inacessível e não testada, e agrega por fonte, grupo,
país, categoria, origem, MIME, extensão e faixa de tamanho. A etapa faz parte
do `daily` por padrão e trabalha sobre `functional.m3u`, evitando baixar logos
de streams já rejeitados. Ela reutiliza observações frescas, copia o estado
cacheado para o `run_id` atual, usa ETag/Last-Modified ao revalidar itens
expirados e só aceita payload cuja assinatura corresponda a uma imagem real.
A execução manual aceita `--input` quando for necessário auditar outro recorte.

## Cobertura de fontes, discovery, EPG e logos

A configuração versionada mantém fontes diretas e seeds separadas. Índices
amplos (`iptv-org`, Free-TV e IPTV Nexus) aumentam cobertura; recortes menores
(TDTChannels, M3UPT e iptv-ungeoblocked) preservam proveniência e variantes de
origens independentes. Discovery só promove candidatos que ainda passam pelo
fetch, normalize e probe local. Falha temporária ou resultado vazio conserva o
último inventário descoberto utilizável.

EPGs não tornam streams elegíveis: são metadados de saída. M3UPT e TDTChannels
complementam os guias brasileiro, português e global existentes. Logos seguem
a mesma separação: a URL declarada tem prioridade; entradas funcionais sem logo
podem usar somente caminhos realmente presentes na árvore versionada de
`tv-logo/tv-logos`, fixados pelo SHA observado e validados pela assinatura da
imagem antes da adoção.

## Privacidade, cache e retenção

`data/`, `playlists/`, `logs/` e snapshots são estado local e não entram no
Git. URLs com autenticação inline são sanitizadas em logs e relatórios; a chave
canônica não inclui a credencial e usa fingerprint local quando necessário.
Queries não são removidas genericamente, pois podem conter tokens de acesso.

O cache de validação (`data/validation_cache.db`) e as observações de logo têm
TTL configurável. A full-validation semanal recria o cache, desativa backoff de
fontes e heurísticas que pulam streams, testa todos os endpoints HTTP e encaminha
os vivos ao ffmpeg. Cada decoder roda com memória, alocação, buffers e threads
limitados, evitando que mídia malformada acione o OOM killer. Antes de considerar
a publicação concluída, um gate cruza fontes, EPGs, merge, normalização, streams,
perfis, logos e todos os hashes do snapshot; inconsistência causa rollback
atômico para a geração anterior.

A manutenção remove entradas expiradas no fluxo de validação;
`catalog-compact --apply` é a compactação manual do catálogo. Antes de copiar
o banco para suporte, remova o arquivo ou faça uma exportação explicitamente
sanitizada: ele pode conter referências locais a URLs privadas.

Para remover dados antigos, escolha uma política local de retenção para
`playlists/snapshots/`, `data/reports/`, `data/raw/` e `data/validated/`,
mantendo pelo menos o snapshot atualmente apontado. A remoção é deliberadamente
manual: a operação automática não apaga evidência nem o último estado bom.

## Modo sombra, candidato, active e rollback

Os únicos modos aceitos são `off`, `shadow`, `candidate` e `active`; um valor
inválido falha fechado. `shadow` é o padrão e `candidate` mantém a mesma coleta
de evidência, permitindo gerar uma saída isolada. `off` desliga somente a
coleta. Em todos eles, `playlists/current/` continua a saída legada de rollback
durante a release de compatibilidade.

O catálogo opera no schema v5. A migração v4→v5 deduplica os cinco campos
textuais de origem em `origin_payloads` e mantém o contrato anterior pela view
`stream_origins_full`; o exportador direto continua consultando proveniência,
variantes e validações no SQLite e reaplicando a escolha determinística do merge.
O snapshot normalizado é lido exclusivamente para reidratar cada URL por
fingerprint HMAC opaco; se uma referência não for encontrada, o comando falha
sem escrever uma playlist parcial. Títulos, atributos e extras M3U relevantes
vêm do catálogo.

Em produção, faça a migração somente com o pipeline parado e sob o lock
exclusivo, na janela operacional de 18:00–20:00. Confira espaço livre, preserve
uma cópia do `catalog.db`, execute `catalog-verify` após a migração e remova a
cópia somente depois da verificação bem-sucedida, antes de liberar o pipeline.

Runs históricos criados antes dos campos estruturais do schema v3 podem ser recuperados uma única vez
com `catalog-backfill-legacy-structure --run-id RUN_ID`. O comando persiste no
catálogo somente estrutura M3U saneada e referências internas; URLs continuam
efêmeras e são resolvidas no export. Quando os arquivos raw originais ainda
existem e pertencem ao run, `catalog-backfill-structure --run-id RUN_ID` é a
alternativa preferida.

```bash
streamworks catalog-export --run-id RUN_ID
streamworks catalog-compare --run-id RUN_ID
streamworks catalog-promote --run-id RUN_ID --required-runs 7
```

```bash
streamworks catalog-cutover-status --required-runs 7
```

A promoção só pode ser considerada quando o comando retornar `ready: true`
para sete execuções reais completas, cada uma com proveniência e resultados de
validação para o mesmo `run_id`. `catalog-compare` exige igualdade semântica de
fingerprints, títulos, atributos e extras M3U, sem incluir URLs no relatório.
Diferenças fora dessa regra bloqueiam a promoção.

`active` é uma troca explícita de ponteiro para consumidores opt-in. Ela exige:
gate 7/7, `catalog-verify` válido, candidato direto existente, comparação
aceita e `playlists/catalog-promotion.json` coerente com o SHA do candidato.

```bash
streamworks catalog-activate --run-id RUN_ID --required-runs 7
streamworks catalog-active-status
```

Depois de ativado, o modo passa a ser herdado do próprio ponteiro: sem
`IPTV_CATALOG_MODE` no ambiente, `catalog-active.json` com `mode: active`
faz o `daily` operar em active e, ao publicar um novo snapshot, avançar o
ponteiro automaticamente (`catalog-advance`: export direto, comparação,
promoção e ativação para o novo `run_id`). Uma recusa em qualquer gate
mantém o ponteiro anterior, degrada a coleta para shadow com aviso e nunca
desfaz a publicação legada; o watchdog alerta quando a evidência do modo
active está inválida. `IPTV_CATALOG_MODE` explícito continua vencendo para
rollback (`off`/`shadow`).

O ponteiro active guarda o anterior, portanto o rollback é atômico e não
apaga candidato, catálogo, snapshot ou saída legada:

```bash
streamworks catalog-rollback
```

O rollback de coleta durante a migração continua disponível:

```bash
IPTV_CATALOG_MODE=off streamworks daily
```

Isso desliga apenas a coleta do catálogo. Não apaga `catalog.db`, snapshots,
cache nem a playlist publicada. Se `catalog-verify` falhar, mantenha o
ponteiro atual, preserve os arquivos para diagnóstico e execute uma nova rotina
somente após corrigir a causa; não copie manualmente arquivos parciais para
`playlists/current/`.

## Catálogo móvel com orçamento fixo

O catálogo que o app Android baixa (`/api/catalog-snapshot` e
`/api/catalog-v2/*`) é um recorte do catálogo publicado, com tamanho garantido
na montagem pelo control-room:

- **prateleiras nomeadas** (Esportes, Notícias, Filmes e Séries etc.):
  entram completas;
- **fontes por canal:** uma por edição e qualidade (duas na que abre, para a
  queda automática), completadas até `IPTV_MOBILE_CATALOG_MAX_VARIANTS`
  (padrão 4) e nunca mais que 16, mais a principal. Canais FAST chegavam a
  504 variantes, de cerca de 1 KB cada;
- **prateleira "todos"** (os canais sem categoria): entra em ordem de
  qualidade até fechar `IPTV_MOBILE_CATALOG_BUDGET_MIB` (padrão 40). A ordem
  vem primeiro do número de fontes, saturado em 2 (ter reserva conta), depois
  da qualidade, depois de ter logo, e a chave desempata.

O catálogo integral continua em `/api/channel-groups`, que o Hub usa. O
resumo do corte vai em `mobile_budget` na resposta v1, e `channelCount`
passa a contar os canais que o app recebe.

Motivo: em 2026-12-05 o daily publicou 134 mil canais e o snapshot móvel foi
a 144 MiB, sendo 134 MiB só em "todos". O app recusou o catálogo inteiro
(teto de 64 MiB), e a caixa de TV de 1 GB já caía por falta de memória com
60 MB. Com o orçamento, o mesmo run vira 41 MiB: as prateleiras nomeadas
completas e 17,6 mil de 78 mil grupos em "todos", todos com duas fontes ou
mais e logo.

Passo seguinte, se o catálogo seguir crescendo: o app baixar "todos" sob
demanda, por página (os chunks v2 já são paginados), e buscar no servidor.

## Um card por canal em cada país

O card é o canal num país. "ESPN 2" do Brasil e "ESPN 2" dos Estados Unidos
são cards separados, com a mesma logo oficial, e cada um só tem as fontes da
sua edição.

**Decisão de 2026-12-22 (CAT-07).** Entre 2026-12-08 e 2026-12-22 o card
juntava todos os países, com um seletor de edição. O dono desfez: as edições
têm programação diferente, e o fallback do player, que percorre as fontes do
card, trocava uma transmissão pela outra.

A chave do card leva a edição:

| Edição | Chave | Observação |
|---|---|---|
| Brasil | `ESPN2` | sem sufixo, a mesma que os favoritos antigos gravaram |
| Outro país | `ESPN2@US` | |
| Sem país, com homônimo brasileiro | `ESPN2@ZZ` | não vira a edição brasileira |
| Sem país, sem homônimo brasileiro | `ESPN2` | mantém os favoritos antigos |

O país é o que o título declara e, sem isso, o do catálogo. Família que só
existe no Brasil (Premiere, SporTV, Combate) põe no Brasil a fonte sem país.

No índice do run de 27/12/2026, 52 de 6.874 nomes de canal têm card em mais de
uma edição. Entre as famílias do registro, as que têm programação diferente
por país são ESPN (Brasil, Estados Unidos e Argentina), Fox Sports (Estados
Unidos e Brasil) e TNT Sports (Brasil e Chile). As outras famílias só têm
cards brasileiros.

O mesmo agrupamento tira do nome o que o provedor pendura: código no fim
(`3 ESPN 2._a0u 2`), a posição na lista que vem junto com ele, o carimbo
`-IXP` e a qualidade colada no número (`ESPN 5HD`). As famílias padronizadas
(ESPN, SporTV, Premiere…) usam a logo oficial em todas as edições; nas
outras, a família adota o provedor de logo que cobre mais cards dela, sem
inventar logo para quem não tem.

## Famílias de canais e prateleiras temáticas

Desde 2026-12-09 o registro `src/channel_families.json` decide a classificação
das famílias de canais: Premiere, SporTV, ESPN, BandSports, Combate, CazéTV,
ge TV, DAZN, X Sports, SportyNet, Canal GOAT, NSports, Desimpedidos, Fox
Sports, TNT Sports e Sport TV. Ele fica em `src/` porque o `config/` do
contêiner é bind mount mutável. O Android lê uma cópia idêntica
(`apps/android/app/src/main/resources/`); `tests/test_channel_families.py`
reprova a divergência.

Cada família declara:

- **marca**: o filtro Emissora junta a família ("ESPN Premium", "ESPN Extra" e
  "ESPNU" caem em ESPN), e a marca de família sempre aparece na lista
  "Emissoras";
- **prateleira**: o card entra nela fora do teto de cards e sai de outra
  prateleira temática em que a curadoria por fonte o tenha posto;
- **modalidades**: Premiere carrega Futebol mesmo sem a palavra no título;
- **palavras-chave próprias**: `premiere`, `pfc`, `espn` e `sportv` nos
  `include` dos perfis só valem para a própria família.

### Lista "Emissoras" (CAT-05)

A lista "Emissoras" da barra lateral e do filtro de cada categoria só traz
emissoras de verdade (`channel_index.network_brands`, o mesmo critério no
índice e no caminho antigo sem índice). Entra a marca que:

- é família do registro; ou
- não tem nome de evento, campeonato ou pacote (`campeonato`, `championship`,
  `copa`, `league`, `serie`, `pass`, `jogo`, horário, "x" entre times) nem é
  palavra genérica sozinha (`SPORT`, `NEWS`, `CHANNEL`) e tem cards em mais
  de uma edição, ou logo próprio, ou algum canal que casou com a base de
  referência (o builder grava essas marcas em `meta.reference_brands`).

Os eventos das listas brasileiras chegam sem logo e sem país; os pacotes FAST
com logo (NBA League Pass, NHRA Championship) caem pelo nome. Esses cards
continuam na busca, na modalidade e no filtro `brand=` de links salvos. No
índice de 2026-12-10, as 12 primeiras emissoras de Esportes passaram a ser
ESPN, Premiere, Motorvision, Fox Sports, Sportynet, beIN Sports, CazéTV,
DAZN, Digi Sport, Max Sport, Prima Sport e Setanta Sports.

As palavras-chave dos perfis passaram a casar no começo de palavra, não como
substring: `sport` não casa no meio de "Esportes", e palavras de até duas letras
(`rt`, `dw`) exigem palavra inteira. O `exclude` continua por substring.

Começo de palavra aceita sufixo: `vida` casa "VIDAA" e `cultura` casa "TV
Cultura". Por isso palavra de perfil tem de descrever só a prateleira dela.
Use o nome inteiro do canal quando a palavra sozinha é genérica (`rede vida`,
`bbc news`, `bbc world`), e deixe palavra de marca para a família dona dela
(`premiere`, `espn`, `sportv`). Em 2026-12-10 os perfis de exemplo perderam
`cultura` e `culture` (notícias e documentários), `bbc` (notícias da América
Latina) e `vida` (religiosos).

A auditoria de classificação roda em todo run publicado
(`tools/audit_channel_classification.py --index`, passo do `post_publish.sh`) e
grava `data/reports/classification-audit.json`, que a aba Operações resume no
card "Classificação":

- `index_family_outside_genre`: card de família com gênero diferente da
  prateleira da família;
- `keyword_cross_category`: palavra-chave que casa mais de 5 cards de outra
  categoria (`--keyword-threshold`). O índice já não muda o card de prateleira
  por ela, porque o gênero do pipeline e o grupo da fonte vencem; o achado diz
  qual palavra tirar do perfil de produção.

O relatório também traz `pipeline_agreement` (CAT-04): a matriz de confusão
entre o gênero que o pipeline grava no `group-title` da playlist (e que o
Android offline herda) e a categoria do índice, por categoria e por
prateleira temática do Hub. O builder grava a matriz no metadado
`genre_agreement` do `channel_index.db`, e a saída da auditoria mostra a
concordância por prateleira.

### Gênero do pipeline (CAT-04)

`classify_genre` (`src/iptv_catalog.py`) decide o gênero da evidência mais
forte para a mais fraca:

1. rádio, pelo mesmo critério do índice (`channel_families.is_radio`: grupo
   de rádio, frequência AM/FM, bitrate em kbit/s, "Rádio" no começo do
   título);
2. grupo da fonte que declara filme ou série ("Filmes - Ação", "Canais |
   Séries"); num grupo "Filmes e Séries" o título decide entre os dois;
3. palavra do título e do `tvg-name`;
4. palavra do grupo da fonte;
5. nome da fonte.

Em VOD (atributo de VOD ou URL de arquivo de vídeo: `.mp4`, `.mkv`, `.avi`
e afins), palavra de luta ou automobilismo sozinha não faz esporte: "American
Thunder: Da NASCAR a Le Mans" não é esporte, um jogo gravado de futebol é.
`mtv` só conta como música sozinho ou com sufixo de edição ("MTV Hits", "MTV
80s"): "MTV Jersey Shore" é canal de um programa só.

Antes, as regras corriam sobre título, grupo e fonte concatenados, e a
primeira regra da lista vencia em qualquer parte do texto. Medido no run
publicado `48dc5477` (199.597 URLs do índice, 2026-12-10), a concordância
com o índice subiu de 49% para 92% em Música, de 51% para 95% em Infantil,
de 88% para 95% em Notícias, de 88% para 94% em Esportes e de 86% para 97% em
Religiosos; Filmes e Séries ficou em 99%. As 27 mil rádios do grupo
"BrightWall Technology (FM Radio)" saíam como Ciência, e 150 entradas de
grupo "Filmes" saíam como Esportes ("Barbie e os Golfinhos Mágicos" casava
`golf`); agora são 0.

Rádio é reconhecida pelo grupo da fonte ("Radio · United States"), pela
frequência AM/FM ou por "Rádio" no começo do título. Ela nunca entra em
família nem nas prateleiras Esportes, Notícias, Filmes e Séries e Infantil, e
ganha card próprio (chave `RADIO…`, marca `RADIO`): a rádio ESPN americana, a
Latina francesa e a KiKA alemã caíam dentro do card de TV homônimo.

Na repescagem, as edições brasileiras disputam o teto primeiro. Fora do
registro, a marca sai sem emoji, carimbo nem pontuação solta ("SPORTV 3 🇧🇷"
virou "SPORTV"), e o carimbo "Canais |" sai do nome.

Motivo, medido no snapshot `f8495fdb` (75.807 cards): a prateleira Esportes
enchia o teto de 600 cards com canais FAST estrangeiros (255 do grupo
"Sports") e deixava de fora SporTV, SporTV 2, SporTV 4, Premiere 2 a 8 e ESPN
Extra. A substring `premiere` punha Golden Premiere, Universal Premiere O,
Film1 Premiere e Paris Premiere em Esportes. O canal russo de filmes
"Premiere" (Viju) ganhava a tag Futebol.

Para auditar um snapshot:

```bash
.venv/bin/python tools/audit_channel_classification.py \
  --playlist /mnt/devcache/streamworks/playlists/current/functional.m3u \
  --profiles /mnt/devcache/streamworks/config/profiles.json \
  --json /tmp/auditoria.json
```

A auditoria lista famílias fora da prateleira, cards em Esportes sem sinal de
esporte, marcas sujas, cards de esporte que só aparecem em "Todos" e rádios
em prateleiras que as recusam. `--fail-on <achado>` sai com 1 se o achado
não estiver vazio.

Família nova ou grafia nova: edite `src/channel_families.json`, copie para
`apps/android/app/src/main/resources/channel_families.json` e rode
`.venv/bin/python tools/gen_grouping_parity_fixture.py`.

## Índice único de canais

`streamworks channel-index` (`src/channel_index_build.py`) monta
`data/channel_index.db` com TODAS as URLs do run, não só as do
`functional.m3u`: no run `2057cb55`, 246.257 URLs em 132.578 canais, contra
133.937 URLs que o Hub mostrava. Os jobs `daily` e `full` o montam depois do
pipeline e a publicação o leva ao host. Cada URL guarda:

| Filtro | Valores |
|---|---|
| Categoria (`genre`) | TV Aberta, Esportes, Notícias, Filmes, Séries, Infantil, Documentários, Ciência, Música, Religiosos, Entretenimento, Educação, Compras, Rádios, Outros |
| País (`country`) | edição da fonte (ISO) |
| Qualidade (`quality`) | 4K, FHD, HD, SD (título; sem ele, a resolução do catálogo) |
| Formato (`format`) | HLS, TS, DASH, MP4, RTMP, RTSP, Outro |
| Saúde (`health`) | funcionando, instável, não testado, descansando no cofre, falhou (com o motivo) |
| Classificação (`adult`) | livre ou +18 |
| Modalidade, emissora, fonte | as de sempre; a fonte do cofre é a lista de origem |

A categoria segue a evidência mais forte: rádio, família do registro, rede
aberta brasileira, jogo com horário, catálogo de referência, grupo da fonte,
palavra-chave dos perfis, modalidade no nome e, por último, o gênero do
pipeline.

- **Grupo da fonte** (`iptv-group-raw`, sem o prefixo "Canais | "): "Filmes
  - Ação" é filme, "Séries" é série, "ANIMAÇÕES … INFANTIL", "Kids" e
  "Desenhos" são infantil, "TV NOTICIAS" é notícia. Vale mais que a palavra
  do título: "Alita Anjo de Combate" e "American Thunder: Da NASCAR a Le Mans"
  são filmes, não Lutas nem Automobilismo.
- **A palavra-chave não olha o `group-title` publicado.** Ele já é o gênero
  do pipeline ("Esportes"), e casar "esporte" nele só confirmava o rótulo
  ruidoso: telejornal e rádio esportiva entravam na aba Esportes.
- **Rádio** também pelo bitrate no título ("128 kbit/s") e pelo grupo de
  diretório colado com sublinhado (`AFRICA_Radio`, `*TÜRK_RADYOLAR`).
- **Outdoor** da base de referência (agro, pesca, cães: AgroBrasil, AKC TV) é
  Entretenimento, não Esportes.
- **Gênero específico do pipeline vence palavra-chave genérica.** Quando o
  pipeline diz documentário, infantil, música, religioso, notícia, série,
  educação ou compras e a palavra-chave de um perfil aponta outra prateleira,
  vale o gênero: "cultura" (perfil de notícias e documentários), "bbc" e
  "vida" (que casava com o grupo "VIDAA") levavam Animal Planet e BBC History
  para Notícias. Os gêneros ruidosos ("movies", "science", "sports",
  "entertainment") continuam por último.
- **Estadual só com contexto:** "Catarinense", "Paranaense" e "Paraibano"
  só marcam Futebol com "Campeonato"/"Estadual" antes ou ano, série ou dois
  pontos depois; "TV Aliança Catarinense" é canal aberto.
- **`tvg-id` só vale se o nome bate.** Listas copiam o id de outro canal (um
  Cartoonito vinha com o id de um telejornal); sem prefixo comum entre o
  título e o nome da referência, vale a busca pelo nome. Título em outro
  alfabeto não dá para conferir e mantém o id.

Dentro do card, as fontes vêm por saúde, depois edição (Brasil, sem país,
América Latina, o resto) e só então qualidade: o player abre na edição
brasileira e o card entra na seção do Brasil mesmo quando uma fonte 4K sem
país existe. Cópias do mesmo stream que só diferem em parâmetro de anúncio ou
sessão (`ads.did`, `ads.sid`, `cb`, `device_id`) viram uma fonte só, com a
contagem em `copies`: o Goal TV tinha 494 URLs do mesmo stream no seletor. A
ordem por país (`sort=country`) põe o Brasil primeiro, os outros países por
código e "sem país" no fim, e o Hub segue essa ordem ao paginar.

O nome do card sai sem enfeite nas pontas ("☆ Drive Channel 🇧🇷" vira "Drive
Channel"), sem a plataforma FAST ou o link depois de uma barra ("XFC TV |
Distro TV | link 2" vira "XFC TV", e as duas grafias são um card só) e sem o
número FAST de Stingray e FIFA; "Fifa Plus" e "FIFA+" são o mesmo card. O
player mostra o nome do card, não o título de cada fonte.

Quando o índice existe para o run publicado, ele responde por
`/api/categories`, `/api/channel-groups` e `/api/category-brands`. As abas
viram filtros pré-aplicados (`category=esportes` é `genre=esportes`), e a
resposta traz `facets` com a contagem de cards por valor de cada filtro. Sem
parâmetro, a tela mostra só o que funciona e é livre; `health=all` e
`adult=all` mostram tudo. Um card entra quando ao menos uma fonte passa nos
filtros, e só essas fontes vão para o player; o rótulo da fonte que não
passou no teste diz isso ("FHD · lista · Falhou"). O proxy de stream libera
as URLs do índice, e o proxy de logo, os logos dos cards. `GET
/api/catalog.m3u?<filtros>` exporta qualquer combinação como playlist.

Jogo encerrado sai de todas essas rotas (`sports_events.py`). O nome do canal
de Esportes diz a data e a hora ("Time A x Time B 27/12 às 21h30"); seis horas
depois, a fonte deixa de aparecer e de contar. Sem data confiável o canal fica,
e na dúvida entre dia/mês e mês/dia, ou sobre o fuso, vale a leitura que termina
mais tarde. O ETag muda quando um jogo termina. A busca por chave
(`/api/channel-groups/lookup`) mantém os encerrados, para o favorito não sumir.

`/api/categories` conta o mesmo conjunto que `/api/channel-groups` lista. Quem
lista com `country=XX` pede as categorias com o mesmo `country=XX`; sem ele, a
contagem é de todos os países.

Sem índice (ou com índice de outro run), vale o `ChannelStore` de antes. O
Android segue no catálogo móvel; consumir esta API é o passo seguinte.

## Catálogo de referência de canais

O pipeline baixa todo dia, na etapa de logos, a base pública de canais do
iptv-org (`channels.json` e `blocklist.json`) para
`data/cache/iptv_org_channels.json`; o Hub só lê esse cache
(`src/channel_reference.py`). Cada entrada é ligada a um canal da base pelo
`tvg-id` e, sem ele, pelo nome e pelos nomes alternativos. Daí saem:

- **país**: o `tvg-id` da base vence o país inferido do catálogo; o nome só
  preenche país vazio e vale como pista fraca. Quando o nome existe em vários
  países (HBO, AXN, Cinemax), desempatam o país do título, o do catálogo e as
  pistas de lista brasileira ("Dublado", "Legendado", "(Opção N)");
- **prateleira**: a categoria da base (filmes, infantil, notícias...) decide
  quando nenhuma palavra-chave dos perfis casou;
- **logo**: a oficial da base entra logo depois da que a playlist trouxe;
- **adulto**: canal com `is_nsfw` e categoria `xxx`, ou bloqueado com motivo
  `nsfw`, fica fora de toda prateleira e da playlist por país. `is_nsfw`
  sozinho não basta (o Canal Brasil vem marcado pela madrugada), e bloqueio
  por direito autoral (`dmca`, caso da CazéTV) não conta. O registro de
  famílias soma marcadores locais (`adult` em `src/channel_families.json`)
  para o que a base não conhece.

Motivo, medido no snapshot `2057cb55` (2026-12-09): dos 800 canais
brasileiros ativos da base, 562 apareciam nas listas e 341 passavam na
validação; 220 entradas de canais só brasileiros (Telecine, HBO Family,
Multishow, Gloob, Megapix, GloboNews) chegavam sem país e ficavam fora da
playlist brasileira e do filtro de país.

O Android não baixa a base: lá vale só o registro de famílias.

## Playlist por país

`streamworks playlist-pais --pais XX` grava a playlist completa de um país;
`streamworks playlist-brasil` é o atalho para o Brasil e grava
`playlists/current/brasil-completa.m3u` (os demais países gravam
`pais-xx.m3u`). Os jobs `daily` e `full` da máquina de cálculo geram a do
Brasil depois do pipeline (`tools/ci/laptop_job.sh`, com
`--refresh-reference`), e a publicação a leva ao host com o resto de
`playlists/current/`.

Entra:

- canal com país XX, com o mesmo país do Hub (catálogo SQLite, curadoria,
  título, catálogo de referência, `tvg-id`);
- canal de família do registro que só existe em XX, de qualquer lista;
- canal sem país de lista do país: prefixo `xx-` ou lista em que ao menos
  60% dos canais com país são de XX. País vindo só do nome na base não conta
  para essa proporção nem tira o canal da lista do país. No cofre, vale a
  lista de origem (`iptv-vault-origin`);
- canal estrangeiro de lista do país, na seção "Internacional" e com a
  edição no nome ("ESPN 2 (AR)").

Conteúdo adulto não entra.

As seções (`group-title`) seguem esta ordem: Abertos (só Brasil), Esportes,
Eventos ao Vivo, Notícias, Filmes e Séries, 24 Horas, Infantil,
Documentários, Variedades, Música, Religiosos, Rádios e Internacional. Cada
card do Hub vira um bloco com o mesmo nome, logo e `tvg-id`, da melhor
qualidade para a pior ("Premiere 4 [FHD]", "Premiere 4 [HD] #2"). Na seção,
as famílias do registro vêm primeiro, depois a ordem alfabética natural. O
cabeçalho traz os guias `country/xx` de `epgs.txt` que não têm credencial na
URL.

### Funil do país

Junto da playlist sai `data/reports/<data>/country-funnel-xx.json`: canais da
base de referência do país, quantos aparecem nas listas (`normalized.m3u`),
quantos passam na validação, quantos entram na playlist, e para cada canal
perdido na validação o motivo por URL (cofre, HTTP, URL inválida, host fora
do ar, autenticação, timeout, DRM), lido de `validation_results` do catálogo.

No snapshot `2057cb55`, com o catálogo de referência: 9.112 entradas em
5.177 cards, de 82 fontes (antes: 9.011 em 5.272, de 73). Funil do Brasil:
801 canais na base, 559 nas listas, 340 validados, 329 na playlist; das 610
URLs dos 219 canais perdidos na validação, 588 estavam descansando no cofre.

## Liberação parcial do cofre

A cada run, uma fatia dos streams em descanso no cofre volta a ser testada:
`IPTV_STREAM_VAULT_PROBATION_PCT` (padrão 5%) dos demais e
`IPTV_STREAM_VAULT_PROBATION_KNOWN_PCT` (padrão 25%) dos canais de família do
registro. O sorteio é por dia e URL, reprodutível no mesmo dia. Um ok devolve
o stream a `ouro`; o relatório da validação conta os liberados em
`stream_vault.probation`.

Motivo: em 2026-12-09, 81% das 6.514 entradas brasileiras fora do
`functional` estavam descansando (6 a 12 falhas, volta só em 7 a 56 dias), e
61 de uma amostra de 200 delas responderam na hora. A conta é de primeiros
bytes, não de reprodução; o ganho real aparece em `stream_vault.transitions`
(`recuperado`) e no funil.

## Rollback da geração servida aos clientes

`catalog-rollback` desfaz a troca de modo do catálogo. Ele **não** muda o que
Web, Electron e Android baixam: essa geração vem do snapshot apontado por
`playlists/current.json`, e o servidor deriva dela tanto `/api/catalog-snapshot`
(v1) quanto o manifesto e os chunks de `/api/catalog-v2/*`. Para voltar os
clientes a uma geração anterior sem reexecutar o pipeline:

```bash
streamworks snapshot-rollback                       # dry-run: mostra o alvo
streamworks snapshot-rollback --apply               # anterior íntegro mais recente
streamworks snapshot-rollback --run-id RUN_ID --apply
```

O comando recalcula o SHA-256 de cada arquivo listado no `manifest.json` do
snapshot alvo e só então escreve o ponteiro, de forma atômica. Um snapshot
truncado, editado ou sem manifesto é recusado com o ponteiro público intacto;
sem `--run-id`, snapshots corrompidos são pulados em vez de escolhidos. O novo
ponteiro registra `previous_run_id`, que `snapshots-prune` já trata como
protegido — a geração de onde você saiu continua disponível para roll forward.

Roll forward é o mesmo comando com o `run_id` anterior. Quem decide é quem
opera a release; a evidência a anexar é o JSON de saída dos dois comandos e o
`run_id` do manifesto v2 antes e depois.

Limites conhecidos:

- O `daily` seguinte publica um snapshot novo e reassume o ponteiro. Um
  rollback só sobrevive à próxima execução se a causa for corrigida ou o cron
  for pausado.
- As gerações v2 são derivadas em memória, com no máximo duas por processo.
  Depois do rollback, um cliente que estava baixando chunks da geração antiga
  refaz o download a partir do manifesto novo; reinício do serviço tem o mesmo
  efeito. O cache anterior do Android só é substituído após validar contrato,
  `run_id`, tamanho e hash, então nenhuma dessas transições destrói catálogo
  válido no aparelho.
- Clientes com `If-None-Match` recebem `200` com o manifesto revertido em vez
  de `304`, porque o ETag acompanha o `run_id`.
- `catalog-active.json` e `catalog-promotion.json` continuam apontando para o
  run mais novo: o rollback da geração servida é independente do modo do
  catálogo. `catalog-verify` permanece válido porque o ponteiro reescrito
  carrega o manifesto do snapshot alvo, e `catalog-active-status` avalia o run
  do próprio ponteiro active, não o de `current.json`.

### Publicação segurada pela trava de queda (AUD-52)

O daily compara o `functional.m3u` que vai publicar com o do snapshot apontado
por `current.json`. Uma queda acima de `IPTV_PUBLISH_MAX_DROP_PCT` (30%) grava
o snapshot novo em `playlists/snapshots/<run_id>`, mas não troca o ponteiro nem
a árvore legada `current/`, não roda o `post_publish.sh` e não avança o
`catalog-active.json`. O host segue servindo o run anterior. O run termina com
`status: held` no log, `failed` com motivo `publication_held` no run-state e um
aviso no Telegram ("Publicação segurada: queda grande do catálogo") com as
contagens e as fontes que mais perderam entradas. O mesmo texto fica em
`data/reports/<dia>/held-<run_id>.json`.

O canal que estava no ar e reprovou ganha um segundo teste no mesmo run. Só a
morte provada (dois testes definitivos, ou a carência de falhas esgotada) sai da
conta da trava, até `IPTV_PUBLISH_MAX_DEAD_PCT` (10%) do publicado; a prova fica
em `confirmed_dead.txt`, por hash, no staging do run. O que sumiu sem prova conta
como perda. Um run segurado não altera a carência de falhas dos canais no ar.

O canal que responde com uma **placa de aviso** ("OFFLINE", "Stream Not on Air",
serviço encerrado) também sai. O vídeo abre e decodifica, então quem o reconhece
é o preflight, pelas placas listadas em `src/notice_slates.py`. Quem está no ar
ganha uma segunda leitura no mesmo run, com uma conexão por host, porque um
painel cheio mostra a placa por alguns minutos. Quem continua com ela sai da
conta da trava com prova (`notice_slates.txt`) e teto próprios, também de
`IPTV_PUBLISH_MAX_DEAD_PCT`. A classe é `notice_slate`, e o canal volta a ser
testado em até 3 dias. Para incluir uma placa, veja-a na tela e passe os
primeiros bytes do vídeo por `keyframe_digest`.

O inventário de VOD do mesmo merge (`vod-merged.m3u`) é a exceção: ele vai para
`current/` mesmo com o daily segurado, porque o job semanal tem trava própria e
leria a lista da véspera. Nesse job, os títulos publicados de uma origem que
sumiu das listas continuam por até `IPTV_VOD_CARRY_DAYS` (28) dias, enquanto
passarem no teste. Para tirar uma origem na hora, bloqueie o host em
`blocked_hosts.txt`.

Se a queda for esperada (uma fonte removida de propósito, uma mudança de
escopo), libere o run sem refazer o daily, na máquina de cálculo:

```bash
docker compose --project-name streamworks \
  -f deploy/docker/compose.yml -f deploy/docker/compose.laptop.yml \
  run --rm --no-deps -T --user streamworks scheduler \
  /opt/streamworks/streamworks cli publish-held --run-id RUN_ID
```

O comando reaponta `current.json` e `current/` pelo mesmo caminho verificado do
`snapshot-rollback` (cada hash do manifesto é reconferido), avança o
`catalog-active.json` quando ele está em modo `active`, roda o
`post_publish.sh` (índice de canais, playlist do Brasil, funil) e marca o
`held-<run_id>.json` como `released`. O publish seguinte, em até 5 minutos,
leva o run ao host. Um run liberado não é liberado de novo. Para que um daily
inteiro publique acima da trava, rode-o com `IPTV_PUBLISH_ALLOW_DROP=1`.

### Ensaio de 2026-08-03

Primeiro ensaio contra os 11 snapshots reais do droplet, com o ponteiro público
isolado em `/tmp/drill` (o daily estava em execução, então a geração servida não
foi tocada):

| Passo | Resultado |
| --- | --- |
| Dry-run | escolheu o snapshot anterior íntegro, 38 arquivos verificados, 1,96 s |
| Rollback | ponteiro trocado com `previous_run_id` gravado, 1,17 s |
| Roll forward | geração original restaurada por `--run-id`, 1,35 s |
| `--run-id` inexistente | recusado com `FileNotFoundError`, ponteiro intacto |

Verificar 38 artefatos de um snapshot real custa cerca de 2 s, então o tempo de
recuperação é dominado por quem decide, não pelo comando.

Depois, com o daily encerrado (2h32m, run `a5d40add`), o ensaio foi repetido
sobre a geração realmente servida:

| Passo | Resultado |
| --- | --- |
| Baseline | manifesto v2 servia `a5d40add` com 59 chunks |
| Rollback | `snapshot-rollback --apply` voltou para `e68e48e3`; manifesto público refletiu a troca em 28 s |
| Roll forward | `--run-id a5d40add --apply` restaurou a geração corrente em 26 s |
| Depois | manifesto em `200` com 0,52–0,56 s, serviços ativos, `previous_run_id` preservado |

Tempo máximo de recuperação observado: **menos de um minuto**, decisão à parte.

Durante a janela de troca, algumas requisições ao manifesto não responderam em
20 s. A causa é conhecida: mudar o ponteiro invalida o cache do servidor, e a
próxima requisição reprocessa a playlist inteira segurando o lock do store
antes de rederivar os chunks v2. Trate a troca como uma indisponibilidade curta
do catálogo remoto, não como uma operação transparente — o cliente Android
mantém o cache anterior enquanto isso.

## Canário observado da geração publicada

Web, Electron e Android não têm rollout por porcentagem: cada cliente
sincroniza quando abre, então a exposição cresce com o tempo. `release-canary`
escalona esse tempo e decide com os mesmos SLOs do `diagnostics-report`:

```bash
streamworks release-canary                              # 5, 15 e 30 minutos
streamworks release-canary --stages 10,30 --min-events 50
streamworks release-canary --auto-rollback --save canario.json
```

A cada parada o diagnóstico é remontado desde o início do canário. SLO violado
pausa a promoção na hora e o comando sai com código 2; com `--auto-rollback` o
ponteiro volta para o snapshot anterior íntegro antes de sair, pelo mesmo
caminho verificado do `snapshot-rollback`.

Amostra abaixo de `--min-events` também pausa: SLO sem amostra nunca reprova, e
um canário sem tráfego só provaria que ninguém sincronizou. Aperte um limite
específico da janela com `IPTV_SLO_<NOME>` — por exemplo
`IPTV_SLO_API_LATENCY_MS_P95=800 streamworks release-canary`.

### Downgrade dos clientes (ensaio de 2026-08-04)

| Cliente | Procedimento | Resultado |
| --- | --- | --- |
| Hub Linux | executar o AppImage da versão anterior (`tools/smoke_linux_package.sh`) | 1.2.0 subiu o backend portátil e respondeu `/api/state` |
| Android | `adb install -r -d` do APK anterior sobre o atual | 1.2.1 → 1.2.0 aceito sem desinstalar; `MainActivity` retomada em 1,3 s, sem `AndroidRuntime` no logcat |

O AppImage é autocontido, então voltar de versão é trocar o arquivo executado;
nenhuma migração de perfil é necessária. No Android o `-d` foi aceito e os
dados do app sobreviveram ao downgrade — se uma versão futura recusar,
desinstalar e reinstalar refaz o pareamento, e o catálogo é rebaixado sozinho
no primeiro sync, porque o cliente só substitui o cache após validar contrato,
`run_id`, tamanho e hash.

## Procedimento de recuperação

1. Execute `catalog-verify` e guarde o JSON de saída.
2. Se o snapshot atual for válido, mantenha `current.json` inalterado e rode a
   rotina seguinte normalmente.
3. Se houver corrupção do banco, pare a coleta com `IPTV_CATALOG_MODE=off`,
   preserve `data/catalog.db` para análise e restaure somente um backup local
   conhecido. As playlists e snapshots continuam independentes do banco.
4. Se uma execução falhar, use o último snapshot íntegro; uma nova execução
   publica apenas depois de validar todos os hashes.
