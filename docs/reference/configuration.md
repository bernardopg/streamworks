# Guia De Configuração

## Visão geral

```
config/
  sources.txt           → fontes diretas de M3U
  sources-vod.txt       → fontes de filmes e séries, baixadas só no job semanal
  discovery_seeds.txt   → seeds para descoberta automática
  source_allowlist.txt  → domínios autorizados no crawler
  blocked_hosts.txt     → hosts bloqueados no normalize
  filters.txt           → regex de rejeição
  epgs.txt              → guias XMLTV/EPG
  logo_aliases.txt      → logo exato por país e canal
  profiles.json         → perfis temáticos
  gui_settings.json     → parâmetros persistidos pela GUI
  runtime_settings.json → ajustes validados, versão e data da gravação
  runtime_run.json      → versão da última exportação para um job
```

Altere pela GUI (`streamworks desktop → Configurações`) ou diretamente no editor. Após mudança manual, rode o comando correspondente (ver tabela ao final).

---

## Ajustes e credenciais em execução

`GET /api/runtime-settings` lista os ajustes editáveis. Cada entrada inclui tipo,
limites, escolhas, grupo, ajuda, padrão (`default`), sugestão de preenchimento
(`placeholder`), consumidores e momento de aplicação. Um padrão vazio depende
do preset ou do tipo do job. `base` mostra as chaves do catálogo presentes no
ambiente da Control Room. `values` contém apenas as substituições da interface.
`POST /api/runtime-settings` substitui o conjunto `env` inteiro. Omitir a chave
ou enviar um valor vazio restaura a base.

Cada gravação gera uma `version` e uma data UTC em `updated_at`. Compare a versão
com `run_version`, registrada quando um job prepara o ambiente. Essa marca
indica a última exportação, sem garantir que a execução terminou. Arquivos
antigos sem metadados continuam válidos e recebem versão ao salvar.

- `immediate` vale no próximo uso, como o registro HTTP na Control Room ou a
  próxima chamada do bot ao Telegram.
- `next_run` mantém os valores de um job em curso. O bot já consulta o preset
  diário e os workers ao preparar o próximo comando. As cadências entram na
  próxima leitura pelo reconciliador de timers.
- `restart` depende do serviço indicado na ajuda da chave.

O teste `tests/test_runtime_inventory.py` percorre a AST de `src/`. Uma leitura
literal nova precisa de uma entrada em `src/runtime_settings.py` ou de uma
exceção nominal agrupada por motivo no teste. Caminhos, parâmetros internos
e credenciais ficam fora do formulário de ajustes.

### Trocar e revogar segredos

`GET /api/secrets` informa presença, origem (`ui`, `env` ou vazia), última
alteração local e possibilidade de revogação. Para trocar, envie `action=set`,
`key` e `value` por JSON em `POST /api/secrets`. Para revogar, envie
`action=revoke` e `key`. As escritas exigem a mesma origem e autenticação de
controle das demais alterações. A resposta contém apenas metadados.

O arquivo local `data/runtime_secrets.json` contém valores em claro com modo
`0600` e substituição atômica. Restrinja também o acesso aos backups. Revogar
remove a substituição local. Se o ambiente ainda contém a chave, a origem volta
a `env`. A API só permite trocar o token de controle. A troca invalida o token
antigo e o navegador recebe um novo cookie de sessão. Para o catálogo, separe
os tokens por vírgulas. A rotação não altera o modo de autenticação.

No Hub desktop o token de controle não é trocável: o Electron sorteia um a
cada início e o entrega ao backend embutido.

`/api/playlists` é a exceção à regra dos metadados: "Copiar link" precisa do
endereço completo do gateway, com o `PLAYLIST_TOKEN` do ambiente. Esse
endpoint só existe na Control Room e não sai pelo gateway. Gravar a credencial
de playlist pela interface não altera o gateway nem esses links: atualize o
ambiente por canal privado e recrie o serviço.

### Endereços com credencial

A API mostra toda URL na mesma forma: `***` no lugar de `usuário:senha@`, de cada
valor da consulta (separada por `&` ou `;`), do fragmento e das opções de player
(`|User-Agent=...`). Parâmetro sem valor (`?token`) ou de nome incomum some por
inteiro. Notas e campos de texto passam pela mesma regra, e endereço sem esquema
(`usuário:senha@host:porta`) também. Na dúvida, o valor é escondido: uma porta ou
um e-mail pode aparecer como `***`.

Vale para `/api/config-items`, `/api/config/sources`, `/api/config/epgs` e
`/api/config/gui_settings`, que esconde também o token de `/p/<token>/`. O caminho
continua visível: credencial no caminho (`/usuario/senha/lista.m3u`) não dá para
reconhecer.

- Salvar o endereço como foi mostrado mantém a credencial gravada.
- Mudar outra parte dele com `***` presente é recusado: escreva-o completo.
- No editor de texto, duas linhas com o mesmo nome e o mesmo endereço público só
  voltam juntas e na ordem em que estavam. Trocá-las, apagar uma ou mudar o texto
  delas é recusado, porque a credencial de uma iria para a outra.
- Numa lista do JSON, reordenar ou remover itens com `***` também é recusado.
- **Desfazer** manda o `id` e a operação (`action=restore`, com o `op` que a escrita
  devolveu). O servidor recria o item, ou reverte a edição, pelo registro de
  auditoria. Só vale para a última alteração do item: se ele foi apagado e recriado,
  ou editado de novo, não há o que desfazer.

O histórico (`audit=1`) mostra `••••` no lugar de toda URL. Os relatórios do run e
a tabela de fontes do `catalog.db` gravam a forma pública. O que identifica a fonte
é o fingerprint da URL original, então duas fontes que só diferem na consulta
continuam separadas. O `catalog.db` guarda à parte os endereços de stream, que já
estão nas playlists; neles só os parâmetros de nome conhecido são mascarados.

### Quem pode gravar em `config/`, e com que permissão

Control Room, bot, jobs e as ferramentas de `tools/ci` gravam sob a mesma trava, o
arquivo `config/.config.lock`. Ela vale entre processos e contêineres que montam a
mesma pasta. Quem espera mais de 30 segundos por outro processo desiste sem gravar. Não apague nem
copie esse arquivo: a publicação já o deixa de fora. Um editor de texto não usa a
trava, então evite editar à mão durante um run.

A troca de um arquivo mantém permissão, dono e grupo, quando o sistema permite. As
cópias `.bak` e o `data/config_audit.jsonl` guardam a URL completa e são sempre
`0600`. A Control Room corrige os antigos ao iniciar.

O token do bot gravado pela interface também vale para os avisos dos jobs
(`tools/ci/notify_telegram.sh`) e para o alarme de frescor. O do TMDB vale no
próximo run, daily ou VOD, e na próxima ficha de um título de lista.

O teste `tests/test_secret_sweep.py` grava um valor sentinela em cada lugar que
guarda credencial e o procura em todas as rotas GET, nos erros das rotas de
escrita, no log, no diagnóstico e nos relatórios. Rota nova com parâmetro precisa,
em `cases()`, de um exemplo que responda 200.

Consulte `/api/config-items?kind=runtime-settings&audit=1` ou
`/api/config-items?kind=secrets&audit=1`. A auditoria de credenciais registra
somente “definido” ou “ausente” antes e depois de cada operação.

## Edição pela interface

O passo a passo está em [Configuração ao vivo](../operations/live-configuration.md).

Em **Operações → Configurações** do Hub, as abas Fontes, Filtros, Hosts
bloqueados, Aliases de logo, EPGs e Descoberta mostram cada linha como um item, com estado, motivo, data e, nas
fontes, a taxa de sucesso e o download do último run. Dá para buscar, filtrar
por estado, ordenar, adicionar, editar num card, ligar ou desligar, pôr em
quarentena e apagar (com confirmação e desfazer). O texto cru continua
disponível em "Editar como texto (avançado)" para Fontes, Filtros e Hosts
bloqueados.

Os arquivos continuam sendo a fonte: a interface reescreve só a linha do item,
preserva cabeçalhos e comentários, guarda um `.bak` e registra cada mudança em
`data/config_audit.jsonl`. O pipeline, o scheduler e o bot do Telegram leem
esses arquivos a cada uso, então a mudança vale no próximo run e no próximo
comando, sem recriar contêiner.

| Lista | Estados | Como fica no arquivo |
| --- | --- | --- |
| Fontes | ativa, quarentena, desligada | linha normal; `# linha (quarentena: motivo data)`; `# linha` |
| Hosts bloqueados | bloqueado, liberado | `host  # motivo`; `# host  # motivo` |
| Filtros | ativo, desligado | `regex`; `#off regex` |
| Aliases de logo | ativo, desligado | `país\|slug\|url`; `# país\|slug\|url` |
| EPGs e Descoberta | ativo, quarentena, desligado | mesmo formato das Fontes; seeds aceitam modo (`fetch` ou `crawl`) e espelho no fim |

API: `GET /api/config-items?kind=<lista>` com `sources`, `vod_sources`, `blocked_hosts`,
`filters`, `logo_aliases`, `epgs` ou `discovery_seeds` (com `audit=1` devolve o
histórico) e `POST /api/config-items` com `action` (`add`, `update`, `state`, `restore`
ou `delete`), atrás do token de controle. A leitura devolve `revision`, o
SHA-256 do arquivo; envie o valor na escrita para que ela seja recusada se o
arquivo mudou nesse intervalo.

## `config/sources.txt`

Fontes diretas baixadas pelo fetch.

### Formato

```
name|url|group|notes|mode
```

| Campo   | Obrigatório | Descrição                            |
| ------- | ----------- | ------------------------------------ |
| `name`  | sim         | Identificador único da fonte         |
| `url`   | sim         | URL da playlist (M3U, M3U8)          |
| `group` | não         | Grupo lógico (aparece em relatórios) |
| `notes` | não         | Descrição livre                      |
| `mode`  | não         | `fetch` (padrão) ou `crawl`          |

### Curadoria versionada

O catálogo padrão combina índices oficiais (`iptv-org`, TDTChannels e M3UPT),
listas FTA com política legal explícita (Free-TV e iptv-ungeoblocked) e uma
origem secundária com health checks próprios (IPTV Nexus/dearbulut). Para
ampliar cobertura, a configuração inclui `online.m3u` e o `index.m3u` canônico
do projeto; não repete as 177 projeções por país, idioma e categoria, pois elas
contêm as mesmas URLs. Os atributos `tvg-country`, `tvg-language`, `group-title`
e `nexus-score` preservam esses critérios no catálogo. Todos continuam passando
pela validação ativa local; o status declarado pelo upstream nunca é usado como
veredito.

Na stack Docker, `tools/docker/setup_local.sh` (com
`tools/ci/merge_mutable_config.py`) acrescenta defaults ainda ausentes por
nome ou URL. Uma linha já existente, mesmo comentada, é preservada para que uma
implantação não reative quarentenas nem apague fontes adicionadas pela operação.

### Entradas do Pluto TV que ainda vêm de terceiros

O Pluto TV é a única origem FAST com cliente próprio (`src/fast_pluto.py`;
levantamento em [`architecture/addons.md`](../architecture/addons.md)). Em
2026-12-28 estas entradas ativas do repositório ainda dependem de quem publica
a lista:

| Arquivo | Entrada | Publicada por |
| --- | --- | --- |
| `sources.txt` | `br-pluto`, `mx-pluto`, `us-pluto`, `fr-pluto`, `it-pluto`, `de-pluto`, `uk-pluto` | iptv-org |
| `sources.txt` | `br-iprtl-pluto` | iprtl |
| `sources.txt` | `br-llorchico-pluto` | Llorchico |
| `sources.txt`, só em parte Pluto | `br-newclews`, `global-freetv-zz-movies`, `global-prendly-nzm`, `br-rogerioronin-canais` | os donos das listas |
| `epgs.txt` | `mjh-pluto-all`, `mjh-pluto-br` | i.mjh.nz |

As listas mistas saíram do comentário de cada entrada; outra lista comunitária
pode ter canal do Pluto sem dizer.

Elas ficam, porque a origem direta não as substitui. Em 2026-12-29 o fluxo
direto entregava só um clipe de aviso, em todos os canais que responderam
([medição](../architecture/addons.md#o-pluto-tv-hoje-só-entrega-um-aviso)). Os
endereços de `br-pluto`, `br-llorchico-pluto` e `us-pluto` passam pelo
redirecionador `jmp2.uk`, que devolve um endereço do Pluto já assinado: 35 de
36 sorteados deram outro conteúdo, e 1 não respondeu. As demais entradas não
foram medidas.

- **Não bloqueie `pluto.tv` inteiro nem `jmp2.uk`.** O aviso vem dos endereços
  diretos, em `service-stitcher.clusters.pluto.tv` e `stitcher-ipv4.pluto.tv`,
  que já estão em `blocked_hosts.txt`. A cópia em uso precisa dos dois: sem
  eles, 29 canais publicados em 2026-12-28 mostravam só o aviso.
- O redirecionador é de terceiros e pode parar. Pedidos em paralelo recebem
  HTTP 429.
- `discover-fast` fica fora dos jobs: hoje ele termina com erro. Se a origem
  voltar a servir os canais, compare os ids do caminho do fluxo com os das
  listas antes de trocar; o `tvg-id` não serve de chave.

### Quarentena, revive e arquivamento pelo operador

Uma linha comentada com URL tem dois significados, e o pipeline os separa pela
etiqueta no começo do corpo comentado:

| Estado | Como fica no arquivo | Quem reativa |
| --- | --- | --- |
| Quarentena automática | `# linha (quarentena: motivo data)` | revive automático (`streamworks cli quarantine-check --revive` e `source_health_remote.sh`) quando a amostra volta a passar |
| Arquivada pelo operador | `# [motivo AAAA-MM-DD] <linha original>` | só a decisão manual `streamworks cli vault unretire --source <nome>` |

A etiqueta `[motivo AAAA-MM-DD]` registra uma decisão humana (por exemplo,
`# [br-only 2026-12-10] nome|url|...`). O revive automático nunca sonda nem
reativa essa linha, mesmo com streams vivos. Antes dessa regra (AUD-43), o
source-health de 2026-12-11 reativou 92 fontes arquivadas no dia anterior
tirando só o `#`. A etiqueta ficou dentro do nome da fonte, e a decisão do
operador foi desfeita sem aviso.

O `vault unretire` acha a fonte pelo nome real, sem a etiqueta, e grava a
linha sem ela, com a nota `(reativado AAAA-MM-DD: manual)`. Uma linha ativa
cujo nome começa com `[` é tratada como etiqueta de arquivamento sem o `#`:
o carregamento das fontes a ignora com `[warn]`, e o vigia
`tools/ci/check_sources.py` reprova com exit 1 antes de sondar qualquer fonte.

### Autenticação

Credenciais embutidas na URL (a senha **não** aparece em logs):

```
minha-fonte|http://usuario:senha@servidor.tv/lista.m3u|brasil|fonte privada
```

Bearer token via variável de ambiente (o hostname é convertido para `MAIUSCULAS_COM_UNDERLINE`):

```bash
export IPTV_BEARER_SERVIDOR_TV="meu-token-secreto"
```

Então no sources.txt:

```
minha-fonte|https://servidor.tv/lista.m3u|brasil|autenticada via env
```

### Addons

Os addons instalados ficam em `data/addons.db`, não em `config/`.

`STREAMWORKS_HUB_URL` é o endereço em que o celular abre a PWA deste servidor
(por exemplo `https://hub.exemplo.ts.net`). Ela entra no QR que a TV mostra em
[Instalar por código](../architecture/addons.md#instalar-por-código). Sem ela,
o QR usa o endereço da LAN quando a TV fala direto com o servidor; pelo gateway
a TV mostra só o código.

`STREAMWORKS_ADDON_ALLOWED_HOSTS` lista os hosts (nome ou IP, separados
por vírgula ou espaço) que o servidor aceita em `http` e em rede interna,
para um addon próprio na LAN. Sem ela, só addons `https` em endereço público.
Guia em [Addons](../integrations/addons.md).

### Exemplos

```
# Fonte pública simples
globo-ao-vivo|https://host.tv/globo.m3u|brasil|canais Globo

# Fonte com autenticação Basic Auth
servidor-privado|http://user:pass@iptv.example.com/lista.m3u|pago|plano premium

# Fonte em modo crawl (descobre links M3U dentro da página)
agregador|https://agregador.tv/lists|discovery|crawl automático|crawl

# Linha comentada (ignorada)
# fonte-desativada|https://antigo.tv/lista.m3u|brasil
```

---

## `config/discovery_seeds.txt`

Seeds para descoberta automática de novas fontes. O crawler visita cada seed e extrai URLs de M3U encontrados no HTML ou links.

### Formato

Mesmo formato de `sources.txt`. Campo `mode` deve ser `crawl`.

```
nome|url|grupo|notas|crawl
```

### Quando editar

- Expandir a superfície de descoberta (novos repositórios, agregadores)
- Restringir fontes de descoberta ruidosas
- Adicionar seeds específicos por categoria (esportes, filmes, etc.)

---

## `config/source_allowlist.txt`

Domínios ou sufixos de domínio autorizados durante o crawl. Um por linha. Comentários com `#`.

```
github.com
gitlab.com
iptv-org.github.io
```

Se o arquivo estiver vazio, **todos** os domínios são permitidos. Adicione domínios para endurecer a descoberta e evitar crawl indesejado.

---

## `config/filters.txt`

Regex aplicados durante `normalize`. Entradas que casem com qualquer padrão são descartadas.

```
# Placeholders e tokens inválidos
token=\*\*\*
example\.com

# Streams de teste
test\s*stream
sample\s*stream
```

### Quando adicionar filtros

- Entradas poluídas aparecem em `playlists/current/normalized.m3u`
- Determinado domínio ou padrão de título está contaminando a biblioteca
- Fontes com muitos streams quebrados com padrão identificável

### Atenção

Regex inválido faz fallback silencioso para string literal. Valide com Python antes de adicionar:

```bash
python3 -c "import re; re.compile('seu-regex')"
```

## `config/blocked_hosts.txt`

Lista de hostnames bloqueados diretamente na etapa `normalize`.

- Um host por linha
- Comentários com `#`
- Match por sufixo (bloqueia host exato e subdomínios)

Exemplo:

```
aguasdecoco.cdnxjp.space
update.miicrosoft.es
```

O container enxerga só a cópia viva (`STREAMWORKS_CONFIG_DIR`); o repo é a
fonte versionada e o bot/host-block mutam o vivo. Sincronizar com:

```bash
python3 tools/ci/sync_config.py          # dry-run
python3 tools/ci/sync_config.py --apply  # une blocked_hosts nos dois lados
python3 tools/ci/sync_config.py --apply --pull-sources  # traz sources do vivo (backup .bak)
```

`sources.txt` nunca é escrito sem `--pull-sources` (o vivo vence, pois
quarentenas/revives do bot são mais novos).

### Auditoria de autenticação/headers (2026-09-12)

- `IPTV-Nexus` publica os requisitos úteis dentro da própria playlist como
  `#EXTVLCOPT:http-user-agent` e `#EXTVLCOPT:http-referrer`; o pipeline os
  preserva e aplica. O README só acrescenta o aviso de geoblocking.
- `ParaTV` não documenta cookies, credenciais, tokens nem headers adicionais.
- `Zaman-Topu/Ip-tv-Collection` marca streams `GEO` como dependentes de VPN,
  mas não oferece autenticação reutilizável.
- `tenorioabsgit/IPTV` não possui instrução de autenticação/configuração.
- `jmp2.uk` não exige configuração do cliente: ele emite um redirect com token
  Pluto de curta duração. Após 699 respostas 403 no full anterior, voltou a
  responder 200 e passou no ffmpeg em 2026-09-12; portanto não deve ser
  bloqueado nem ter seu 403 reutilizado do cache.

Hosts sem sucesso em três full runs ficam em `blocked_hosts.txt`; falhas apenas
geográficas ou temporárias não justificam bloquear uma fonte inteira.

---

## `config/epgs.txt`

Guias de programação XMLTV adicionados ao cabeçalho `url-tvg` das playlists geradas.

### Formato

```
name|url|group|notes
```

### Comportamento

- Todas as playlists escritas pelo pipeline saem com `#EXTM3U url-tvg="..."`
- O comando `streamworks kodi-addon` usa o **primeiro** EPG ativo como `epgPath`
- Linhas comentadas com `#` ficam documentadas mas não entram nas playlists
- Os defaults incluem guias dedicados do Brasil e Portugal, o guia comunitário
  global do iptv-org, Pluto Brasil, M3UPT e o EPG oficial do TDTChannels.
- A ordem do arquivo é a preferência do guia "agora / a seguir" do Hub e do
  app: o primeiro guia que cobre um canal vence.

### Guias com credencial

Guia que leva usuário, senha ou token na URL (o `xmltv.php?username=...` de
um painel Xtream, por exemplo) não vai em `epgs.txt`, que é versionado. Há
dois lugares para ele:

- `config/epgs.local.txt`, no mesmo formato, ignorado pelo Git;
- a variável `STREAMWORKS_EPG_URLS` no `.env` do host, com as URLs separadas
  por espaço numa linha só. Esses guias entram no grupo `env`.

Esses guias alimentam o `/api/guide`, que é baixado pelo servidor, mas **não
entram no cabeçalho `url-tvg` nem nas linhas `# EPG:` das playlists**: a
playlist sai da máquina e levaria a conta junto. Na lista de erros do guia
eles aparecem como "guia privado", sem o host.

### Exemplos

```
epg-br|https://iptv-epg.org/files/epg-br.xml.gz|brasil|EPG brasileiro
epg-global|https://github.com/iptv-org/epg/releases/latest/download/guide.xml.gz|global|guia global
# epg-desativado|https://antigo.tv/guide.xml|antigo|desativado temporariamente
```

---

## `config/profiles.json`

Define os perfis temáticos gerados em `playlists/current/profiles/`.

### Campos por perfil

| Campo              | Tipo   | Descrição                                                       |
| ------------------ | ------ | --------------------------------------------------------------- |
| `slug`             | string | Nome do arquivo de saída (`slug.m3u`)                           |
| `title`            | string | Título da playlist                                              |
| `description`      | string | Descrição livre                                                 |
| `sources`          | lista  | Filtrar por nome de fonte (exato, case-insensitive)             |
| `groups`           | lista  | Filtrar pelo grupo de origem da fonte (exato, case-insensitive) |
| `hosts`            | lista  | Filtrar pelo hostname da URL do stream                          |
| `include`          | lista  | Tokens que devem estar presentes no nome do canal               |
| `exclude`          | lista  | Tokens que descartam a entrada                                  |
| `languages`        | lista  | Filtrar por `tvg-language` (parcial, case-insensitive)          |
| `regions`          | lista  | Filtrar por `tvg-country` (parcial, case-insensitive)           |
| `epg_groups`       | lista  | Grupos exatos de `epgs.txt` incluídos no cabeçalho; ausente inclui todos |
| `prefer_validated` | bool   | Preferir `functional.m3u` como entrada                          |
| `max_entries`      | int    | Limite de entradas no perfil                                    |
| `section`          | string | Seção na página Playlists do Hub (`Brasil`, `Países`, `Regiões`, `Idiomas`, `Conteúdo`, `Serviços`, `Players`) |
| `classified`       | objeto | Recorte pela classificação do catálogo; ver abaixo             |
| `group_by`         | string | `country` troca o `group-title` pelo nome do país               |

### Recorte classificado (`classified`)

Só 27% das entradas publicadas trazem `tvg-country`, então `regions` sozinho
deixava os recortes por país quase vazios. `classified` usa a mesma
`classify_category` da normalização, que reconstrói país e gênero a partir da
curadoria de `channel_countries.txt`, do título, do sufixo do `tvg-id`, do grupo e
da fonte. Sem nenhum desses sinais, o nome de uma emissora brasileira conhecida
(TV Senado, TV Câmara, RedeTV!) dá `br`:

| Chave            | Valores                                                        |
| ---------------- | -------------------------------------------------------------- |
| `countries`      | códigos ISO de 2 letras (`br`, `mx`, `gb`...)                  |
| `genres`         | `sports`, `news`, `movies`, `series`, `kids`, `music`, `religious`, `documentary`, `science`, `travel`... |
| `languages`      | idioma inferido pela classificação                             |
| `exclude_genres` | gêneros descartados                                            |

Cada chave presente precisa casar; sem nenhuma, o recorte é vazio. A entrada
entra no perfil se casar com o recorte classificado **ou** com os critérios
antigos (`sources`, `include`...), então a curadoria por fonte continua valendo e
só ganha o que a classificação acrescenta. `exclude` vale para os dois caminhos.
Toda entrada de um perfil classificado sai com `tvg-country` preenchido quando o
país é conhecido. O Hub lê os mesmos perfis para montar as prateleiras e ignora
`classified`. No Hub, cada palavra de `include` casa no começo de palavra, e
`premiere`, `pfc`, `espn` e `sportv` só valem para a própria família de canais
(`src/channel_families.json`, ver `docs/operations/catalog.md`). O recorte dos
perfis do pipeline continua por substring.

Os slugs são a URL das playlists em players externos e a chave das prateleiras
do Hub: renomeie o `title`, nunca o `slug`.

### Exemplo de perfil

```json
[
  {
    "slug": "brasil-esportes",
    "title": "Brasil — Esportes",
    "description": "Canais esportivos brasileiros",
    "groups": ["sports", "esportes", "sport"],
    "include": ["sport", "esporte", "futebol", "globo esporte", "sbt sports"],
    "exclude": ["adult", "+18"],
    "languages": ["portuguese"],
    "regions": ["br"],
    "epg_groups": ["country/br", "category/sports"],
    "prefer_validated": true,
    "max_entries": 500
  }
]
```

`sources`, `groups` e `hosts` exigem correspondência exata após normalização para minúsculas. `include`, `exclude`, `languages` e `regions` aceitam correspondência parcial. `epg_groups` também é exato e limita apenas o cabeçalho do perfil; uma lista vazia desativa EPG nesse perfil, enquanto a ausência do campo preserva todos os EPGs para perfis globais.

---

## `config/gui_settings.json`

Parâmetros persistidos pela GUI. Atualizado automaticamente pela tela de Configurações.

### Estrutura

```json
{
  "theme": "dark",
  "update": { "workers": 16, "timeout": 45, "progress_every": 25, "limit": 0 },
  "validate": { "workers": 6, "timeout": 12, "progress_every": 50, "limit": 0 },
  "full_validation": {
    "workers": 8,
    "timeout": 12,
    "progress_every": 50,
    "input": ""
  },
  "control_room": { "host": "127.0.0.1", "port": 8472 },
  "proxy": {
    "http_proxy": "",
    "https_proxy": "",
    "all_proxy": "socks5h://127.0.0.1:9050",
    "no_proxy": "127.0.0.1,::1,localhost"
  }
}
```

`theme` aceita `dark` ou `light`; reinicie a GUI após alterar.

### Proxy / VPN / Tor

A seção `proxy` injeta as variáveis nos subprocessos `update`, `validate`,
`full-validation` e `daily`. Campos vazios herdam o ambiente do sistema.

| Campo        | Variável injetada | Uso                                                       |
| ------------ | ----------------- | --------------------------------------------------------- |
| `http_proxy` | `HTTP_PROXY`      | Proxy HTTP CONNECT                                        |
| `https_proxy`| `HTTPS_PROXY`     | Proxy HTTPS CONNECT                                       |
| `all_proxy`  | `ALL_PROXY`       | **SOCKS5/Tor** — ex.: `socks5h://127.0.0.1:9050`          |
| `no_proxy`   | `NO_PROXY`        | Hosts isentos (loopback é sempre incluído automaticamente)|

**Tor.** Com `all_proxy` apontando para a porta SOCKS do Tor, todo o egresso
HTTP do pipeline (download de fontes via `curl` e fetch de texto) passa pela
rede Tor. O fallback `urllib` também é roteado via SOCKS por um override de
`socket.create_connection`. `127.0.0.1`, `::1`, `localhost` e redes privadas
permanecem em conexão direta, então o control-room local (`127.0.0.1:8472`)
nunca é tunelado — mas o próprio processo do control-room **herda** o proxy
quando iniciado pela GUI, de modo que o HLS proxy reverso e o fetch de logo
também saem pela rede Tor.

**Proteção contra vazamento de IP (probe ffmpeg).** O `ffmpeg` **não** suporta
proxy SOCKS (não há protocolo `socks` em `ffmpeg -protocols`); sob Tor ele
conectaria direto ao stream e vazaria o IP real. Por isso o probe ativo com
ffmpeg é **desligado automaticamente** quando há proxy SOCKS configurado — a
validação passa a depender só do preflight HTTP via `curl`, que tunela
nativamente. O relatório expõe `active_probe: false` nesse modo.

- Forçar o probe ativo mesmo sob SOCKS (assumindo o vazamento): `IPTV_ACTIVE_PROBE=1`.
- Desligar o probe também sem proxy (validação só por reachability HTTP): `IPTV_ACTIVE_PROBE=0`.

**Proteção contra vazamento de DNS.** Esquemas `socks5://`/`socks4://` resolvem
o DNS **localmente** (o resolver do sistema vê os hostnames acessados mesmo com
o tráfego indo pela rede Tor). O pipeline reescreve automaticamente
`socks5://`→`socks5h://` e `socks4://`→`socks4a://` no ambiente, forçando
resolução remota em `curl` e no override de `urllib`. Prefira já configurar com
o sufixo `h`/`a`.

> Limitação conhecida: o guard SSRF do proxy de logo do control-room resolve o
> DNS localmente (`getaddrinfo`) apenas para bloquear alvos em redes privadas; a
> conexão de dados em si vai pela rede Tor.

**Validação via Tor.** A latência da rede Tor derruba o preflight padrão (4s).
Para contornar:

- O preflight HTTP é **auto-elevado para 20s** quando SOCKS está ativo (a menos
  que `IPTV_HTTP_PREFLIGHT_TIMEOUT` esteja definido). Visível em `streamworks stats`
  (`http_preflight_timeout` vs `http_preflight_timeout_base`, `socks_proxy`).
- Use o preset `tor` (workers=8, timeout=30s) para timeouts coerentes:

```bash
ALL_PROXY=socks5h://127.0.0.1:9050 streamworks validate --preset tor
```

Um aviso `[warn] proxy SOCKS/Tor ativo...` é emitido no início da validação.

Para iniciar o Tor no Arch:

```bash
sudo pacman -S --needed tor torsocks
sudo systemctl enable --now tor.service   # SOCKS5 em 127.0.0.1:9050
curl --socks5-hostname 127.0.0.1:9050 -s https://api.ipify.org   # confirma IP de saída
```

Edite pela GUI ou manualmente. A GUI recarrega ao abrir.

---

## Variáveis de ambiente

Todas sobrescrevem os padrões do código sem alterar arquivos de config.

### Fetch e download

| Variável             | Padrão     | Descrição                                       |
| -------------------- | ---------- | ----------------------------------------------- |
| `IPTV_FETCH_TIMEOUT` | `45`       | Timeout HTTP para download de fontes (segundos) |
| `IPTV_FETCH_WORKERS` | `32`       | Threads de download paralelo                    |
| `IPTV_FETCH_RETRIES` | `1`        | Tentativas em caso de falha                     |
| `IPTV_FETCH_LIMIT`   | `0`        | Baixar só N fontes (0 = todas)                  |
| `IPTV_FETCH_MIRROR_MAX_AGE_DAYS` | `7` | Idade máxima do raw reaproveitado quando a fonte falha ou responde só `#EXTM3U`, sem entradas. Conta a partir do download real: a cópia grava ao lado `<fonte>.m3u.origin` com o dia de origem, e copiar uma cópia mantém esse dia. Acima do limite a fonte sai do run |
| `IPTV_SOURCE_EMPTIED_MIN_LINES` | `2000` | Tamanho, em linhas no fetch anterior, a partir do qual uma fonte que esvaziou gera aviso no mesmo dia, mesmo quando o cache cobre a falta. O aviso diz quantos dias o cache ainda vale e fica crítico quando as fontes esvaziadas somam 20% do inventário. |
| `IPTV_FETCH_MAX_BYTES` | `0`      | Teto de bytes por fonte (Range HTTP; 0 = ilimitado). Trunca dumps gigantes em vez de abortar |
| `IPTV_SOURCE_MAX_ENTRIES` | `0`   | Teto de entradas por fonte no merge (0 = ilimitado)  |
| `IPTV_MERGE_SPLIT_VOD` | `1` | O merge grava o VOD em `playlists/current/vod-merged.m3u`, com dedup por hash, em vez de mantê-lo em memória; o normalize lê esse arquivo junto do `master.m3u`. Desligado quando `IPTV_CATALOG_PERSIST_VOD=1` |
| `IPTV_REVIVAL_PROBE_MAX_BYTES` | `5242880` | Teto de bytes ao sondar saúde de fonte no `--revive` |
| `IPTV_USER_AGENT`    | Chrome 124 | User-Agent enviado nas requisições              |
| `HTTP_PROXY`         | —          | Proxy HTTP para downloads                       |
| `HTTPS_PROXY`        | —          | Proxy HTTPS para downloads                      |
| `ALL_PROXY`          | —          | **SOCKS5/Tor** (ex.: `socks5h://127.0.0.1:9050`)|
| `NO_PROXY`           | —          | Hosts que devem ignorar proxy                   |

### Validação

| Variável                        | Padrão                           | Descrição                                              |
| ------------------------------- | -------------------------------- | ------------------------------------------------------ |
| `IPTV_TIMEOUT`                  | `20`                             | Timeout por stream durante validação (segundos)        |
| `IPTV_WORKERS`                  | `56`                             | Threads de validação paralela                          |
| `IPTV_EPG_BACKOFF_FAILURES`     | `2`                              | Falhas EPG consecutivas antes do backoff no daily     |
| `IPTV_EPG_BACKOFF_MAX_DAYS`     | `7`                              | Teto exponencial do backoff EPG; o full sempre retesta |
| `VALIDATION_LIMIT`              | `0`                              | Validar só N streams (0 = todos)                       |
| `IPTV_FULL_VALIDATION_LOCK_DIR` | `/tmp/iptv-full-validation.lock` | Diretório de lock usado pelo comando `full-validation` |

### Cache de validação

| Variável                 | Padrão   | Descrição                                                                        |
| ------------------------ | -------- | -------------------------------------------------------------------------------- |
| `IPTV_CACHE_TTL`         | `604800` | Compatibilidade: TTL-base em segundos. `0` desativa o cache quando os TTLs derivados também forem `0` |
| `IPTV_CACHE_TTL_VALID`   | `604800` | TTL-base para sucessos HTTP estáveis                                              |
| `IPTV_CACHE_TTL_INVALID` | `86400`  | TTL-base para falhas definitivas                                                  |
| `IPTV_CACHE_TTL_HTTP_VALID` | `IPTV_CACHE_TTL_VALID` | TTL de sucesso para HTTP progressivo                                      |
| `IPTV_CACHE_TTL_HLS_VALID` | `50400` | TTL de sucesso para HLS (`.m3u8`). Cobre de propósito mais que o intervalo entre as duas janelas diárias: com 6 h todo HLS válido era reprovado duas vezes por dia, e o probe ativo é ~87% do custo da validação |
| `IPTV_CACHE_TTL_TOKENIZED_VALID` | `3600` | TTL de sucesso para URL com parâmetro sensível (token/sig/session etc.)  |
| `IPTV_CACHE_TTL_TRANSIENT_INVALID` | `3600` | TTL para timeout, DNS, conexão, 429 e 5xx                                |
| `IPTV_CACHE_TTL_DEFINITIVE_INVALID` | `IPTV_CACHE_TTL_INVALID` | TTL para falhas não transitórias                              |
| `IPTV_CACHE_DECAY_MIN_SAMPLES` | `5` | Amostras revalidadas de um host para medir o decaimento dele (AUD-22). |
| `IPTV_CACHE_DECAY_FLOOR_PCT` | `20` | Decaimento (% de mortas na revalidação) que leva o válido do host ao piso. Entre 0% e este valor, o TTL cai linearmente do teto ao piso. |
| `IPTV_CACHE_HOST_TTL_MIN` | `86400` | Piso do TTL do válido por host. |
| `IPTV_CACHE_HOST_TTL_MAX` | `604800` | Teto do TTL do válido por host, limitado por `IPTV_CACHE_TTL_VALID`. |

O decaimento por host fica em `data/cache_host_decay.json` (média entre o run e a medição anterior). Hosts com decaimento acima da média têm a amostra de revalidação triplicada. Até 2026-12-11 o único ajuste era o host degradado (menos de 30% de confirmação), que nunca disparava, e 3,2% do válido em cache estava morto.

| `IPTV_CACHE_INCREMENTAL_VACUUM_PAGES` | `0` | Páginas de compactação incremental após expurgo; `0` evita compactar no caminho diário |
| `IPTV_CACHE_BATCHED` | `1` | Usa leitura/escrita SQLite em lote; `0` restaura temporariamente o caminho unitário para diagnóstico/rollback |
| `IPTV_CACHE_FLUSH_BATCH_SIZE` | `500` | Resultados acumulados antes de cada checkpoint SQLite durante a validação |
| `IPTV_VALIDATION_CACHE_PATH` | `data/validation_cache.db` | Caminho do cache; full-validation aponta para arquivo privado do run e promove somente após o gate |
| `IPTV_RESOURCE_SAMPLE_SECONDS` | `15` | Intervalo da telemetria agregada de RSS, FDs e processos ffmpeg |
| `IPTV_RESOURCE_MAX_SAMPLES` | `240` | Limite da série retida; máximos continuam sendo atualizados após o limite |
| `STREAMWORKS_FULL_COOLDOWN_SECONDS` | `21600` | Janela que evita repetir full-validation com fingerprint idêntico |
| `STREAMWORKS_FULL_FORCE` | `0` | `1` permite repetir uma full idêntica dentro do cooldown |
| `STREAMWORKS_INTERMEDIATE_MAX_AGE_DAYS` | `14` | Retenção de diretórios regeneráveis em `raw/merged/normalized` |
| `STREAMWORKS_RUN_CACHE_MAX_AGE_DAYS` | `2` | Retenção de caches privados órfãos/interrompidos |
| `STREAMWORKS_QUEUE_HISTORY_MAX_AGE_DAYS` | `30` | Retenção dos estados terminais da fila de pipelines |

O cache fica em `data/validation_cache.db` (SQLite, WAL mode, thread-safe).
As chaves normalizam apenas host/esquema, porta-padrão, fragmento e `?` vazio;
query strings permanecem distintas por segurança. A validação consulta e grava
em lote, remove entradas expiradas no início/fim da execução e registra a
manutenção em `validation.json`.

### Fichas do Cinema (TMDB/OMDb)

| Variável | Padrão | Descrição |
| --- | --- | --- |
| `TMDB_API_TOKEN` | — | Token de leitura (v4) do TMDB. Sem ele, `vod-enrich` e o hook pós-VOD não rodam. |
| `OMDB_API_KEY` | — | Opcional. Acrescenta notas IMDb, Rotten Tomatoes e Metacritic. |

As contas debrid usam `REALDEBRID_API_KEY`, `ALLDEBRID_API_KEY`,
`PREMIUMIZE_API_KEY` e `TORBOX_API_KEY`, todas opcionais. O caminho normal é
defini-las no Hub: [Conta debrid](../integrations/addons.md#conta-debrid).

`ACESTREAM_ENGINE_URL` aponta para o seu
[motor AceStream](../integrations/addons.md#motor-acestream) (sem ela, não há
motor), e `STREAMWORKS_ACESTREAM_SESSIONS` limita as transmissões ao mesmo
tempo (padrão 2, de 1 a 8). O host do motor precisa estar em
`STREAMWORKS_ADDON_ALLOWED_HOSTS`.

No Docker, as duas primeiras ficam em `deploy/docker/.env` (fora do git, permissão `600`).

### Trakt e SIMKL

Opcionais. Vazias, o recurso fica desligado. Também podem ser definidas em
Configurações → Ajustes → Segredos, que vence o ambiente.

| Variável | Padrão | Descrição |
| --- | --- | --- |
| `TRAKT_CLIENT_ID` | — | Client ID do aplicativo que você cria no Trakt. |
| `TRAKT_CLIENT_SECRET` | — | Client Secret do mesmo aplicativo, se o Trakt deu um. |
| `SIMKL_CLIENT_ID` | — | Client ID do aplicativo que você cria no SIMKL. |

### Execuções e snapshots

Cada estágio operacional recebe um `run_id` UUID, presente nos relatórios e no
cabeçalho das playlists geradas. `streamworks daily` publica, após sucesso, um
snapshot imutável em `playlists/snapshots/<run_id>/`, com hashes em
`manifest.json`, e troca atomicamente o ponteiro `playlists/current.json`.
Os arquivos em `playlists/current/` permanecem durante a fase de compatibilidade
para clientes antigos; consumidores que precisam consistência entre vários
artefatos devem usar o ponteiro do snapshot.

### Catálogo e deduplicação (modo sombra)

O pipeline também mantém `data/catalog.db` em SQLite/WAL para auditoria local.
Ele preserva URL de exportação, variante, origem, classificação e resultado de
validação; **não substitui** as playlists M3U/XMLTV nesta fase. O arquivo e o
diretório são criados com permissões locais restritas. Não envie o banco para
suporte sem sanitizar URLs privadas.

| Variável | Padrão | Descrição |
| --- | --- | --- |
| `IPTV_CATALOG_MODE` | `shadow` | `shadow` registra o catálogo sem mudar a exportação; `off` desativa temporariamente. |
| `IPTV_DEDUP_DRY_RUN` | `0` | Calcula e grava `dedup.json`, mas não publica `master.m3u`. |
| `IPTV_DEDUP_CANONICAL_ALLOWLIST` | — | Lista CSV de hosts nos quais a deduplicação canônica é permitida quando for necessário restringi-la. |
| `IPTV_DEDUP_CANONICAL_DENYLIST` | — | Lista CSV de hosts cujas variantes canônicas devem ser preservadas. |

`data/reports/<data>/dedup.json` separa URL literal, equivalência canônica
segura e variantes que diferem apenas por query. Queries nunca são removidas
automaticamente: aparecem apenas como revisão. Em `qos.json` e
`live_guide.json`, `ambiguous_tvg_ids` indica IDs que foram resolvidos por
título/categoria composta, evitando unir canais de regiões diferentes.

### Categorias canônicas publicadas

`group-title` no M3U publicado usa a taxonomia canônica de
`classify_category` (gênero e, na falta dele, país), em vez do grupo cru da
fonte — que misturava idioma, país, marca e gênero em centenas de rótulos
diferentes. O grupo original nunca é perdido: fica em `iptv-group-raw` na mesma
linha `#EXTINF`, e o gênero detectado em `iptv-genre`.

| Variável | Padrão | Descrição |
| --- | --- | --- |
| `IPTV_CANONICAL_GROUPS` | `1` | Publica o rótulo canônico em `group-title`. `0` mantém o grupo declarado pela fonte; a reversão não exige reprocessar nada, porque o valor cru está em `iptv-group-raw`. |

Sem gênero reconhecido, o rótulo cai para o país (`Brasil`, `Estados Unidos`,
sigla ISO em maiúsculas para os demais) e, na falta dos dois, para `Geral`.

### Escopo de país dos canais

O normalize pode manter só canais lineares de alguns países (AUD-41). O VOD
não passa por este filtro. O país de cada entrada vem do título, da
curadoria e do catálogo de referência, os mesmos sinais do índice do Hub; a
entrada sem nenhum sinal herda o país dominante da fonte.

| Variável | Padrão | Descrição |
| --- | --- | --- |
| `IPTV_COUNTRY_SCOPE` | vazio | Países aceitos, separados por vírgula, nos códigos de `classify_category` (`br`, `pt`...). Inclua `unknown` para manter entradas sem país. Vazio desliga o filtro. Lido a cada run, então o ajuste no `.env` vale sem reconstruir a imagem. |
| `IPTV_COUNTRY_SCOPE_SOURCE_SHARE` | `0.5` | Fração mínima das entradas com país de uma fonte para que esse país seja o dominante dela. |

Para manter o Brasil e acrescentar uma seleção dos Estados Unidos, use
`IPTV_COUNTRY_SCOPE=br,us-sports`. O país precisa ser identificado como EUA
e o título precisa corresponder a uma das redes selecionadas, como ESPN,
NFL, UFC, NBA, MLB, NHL, CBS Sports, Fox Sports, Paramount+ ou Prime Video.
As duas últimas podem incluir programação geral. O filtro reconhece a marca,
sem verificar a programação de cada horário ou a disponibilidade de um jogo.

Nesse modo, o normalizador grava a edição em `tvg-country`. Cada canal tem
um card por país, com as qualidades e alternativas daquela edição. A ESPN
brasileira e a americana ficam em cards distintos, inclusive quando têm o
mesmo nome e identificador de programação.

O filtro rejeita sinais conflitantes entre país declarado, título, grupo e
identificador, assim como edições LATAM, panregionais e ESPN Deportes.
O sufixo `.us@Brazil` identifica uma edição brasileira de uma rede americana.
Um canal ao vivo sem país não herda a maioria da lista. A exceção são os
blocos de filmes do acervo linear (`Filmes - <gênero>`) de fontes
predominantemente brasileiras. O VOD segue separado. A classificação depende
dos metadados, sem inspeção do conteúdo audiovisual.

Para manter também as emissoras internacionais de notícias (Al Jazeera, BBC
News, France 24, Euronews, DW...), acrescente `world-news`:
`IPTV_COUNTRY_SCOPE=br,us-sports,world-news`. Ele aceita só as linhas de
`config/channel_countries.txt` com a nota `world-news` no terceiro campo
(`qa|al-jazeera|world-news`), reconhecidas pelo título, e grava em `tvg-country`
o país da emissora, mesmo que a lista declare outro. Os demais canais desses
países continuam fora, e canais generalistas da curadoria, como a RAI Italia, não
têm a nota. Para incluir uma emissora, acrescente a linha com a nota. Sem
`world-news` no ajuste, essas emissoras ficam fora do recorte por serem
estrangeiras. O valor também funciona sem `us-sports`.

Para voltar ao recorte anterior, use `br`. Incluir `us` libera o país inteiro.

### Rate limiting por host

| Variável                | Padrão | Descrição                                      |
| ----------------------- | ------ | ---------------------------------------------- |
| `IPTV_HOST_CONCURRENCY` | `48`   | Máximo de conexões simultâneas por hostname    |
| `IPTV_HOST_DELAY_MS`    | `0`    | Delay mínimo entre requests ao mesmo host (ms) |

### Preflight e host-prefilter (aceleração)

| Variável                              | Padrão   | Descrição                                                     |
| ------------------------------------- | -------- | ------------------------------------------------------------- |
| `IPTV_HTTP_PREFLIGHT`                 | `1`      | Faz um probe HTTP rápido antes da validação pesada (`ffmpeg`) |
| `IPTV_HTTP_PREFLIGHT_TIMEOUT`         | `4`      | Timeout do probe HTTP rápido (segundos); auto-eleva p/ 20s sob SOCKS |
| `IPTV_ACTIVE_PROBE`                   | auto     | Probe ativo com `ffmpeg`. Auto: `0` sob proxy SOCKS (anti-vazamento de IP), `1` caso contrário. Force com `0`/`1` |
| `IPTV_ACTIVE_PROBE_TIMEOUT`           | `30`     | Orçamento máximo do `ffmpeg` por stream, também limitado por `IPTV_TIMEOUT`; `0` herda o timeout geral |
| `IPTV_HOST_PREFILTER`                 | `1`      | Amostra hosts de alto volume e pula os claramente “mortos”    |
| `IPTV_HOST_PREFILTER_MIN_URLS`        | `150`    | Só aplica host-prefilter acima desse volume por host          |
| `IPTV_HOST_PREFILTER_SAMPLE`          | `25`     | Quantidade de URLs usadas na amostra por host                 |
| `IPTV_HOST_PREFILTER_SAMPLE_LARGE`    | `100`    | Tamanho de amostra para hosts muito grandes                   |
| `IPTV_HOST_PREFILTER_LARGE_HOST_URLS` | `100000` | A partir desse volume, usa a amostra grande                   |
| `IPTV_HOST_PREFILTER_MIN_SUCCESS_PCT` | `2`      | Host só é pulado se nenhum estrato responder e a amostra ficar abaixo desse % |
| `IPTV_HOST_PREFILTER_TIMEOUT`         | `0`      | Timeout por URL na amostra; `0` usa o timeout da validação    |
| `IPTV_HOST_PREFILTER_STRATUM_MIN_SAMPLE` | `3`   | Amostras sem sucesso para cortar um estrato com o resto do host vivo |
| `IPTV_HOST_PREFILTER_RESCUE_UPTIME_PCT` | `50`   | Fonte acima desse uptime ganha uma segunda amostra antes do corte |
| `IPTV_HOST_PREFILTER_SEED`            | run_id   | Semente da amostra; o padrão é o `run_id`, o que deixa o corte reproduzível |

O limiar de `IPTV_HOST_PREFILTER_MIN_URLS` precisa caber no catálogo real: com
5000 o prefiltro nunca disparava, porque em 2026-08-03 o maior host tinha 442
URLs e só 8 passavam de 150.

A amostra é aleatória e estratificada por fonte e conta Xtream (AUD-01). Até
2026-12-11 ela era o começo da lista do host, quase sempre de uma fonte só, com
timeout de 5 s: se esse começo estava morto, o host inteiro saía sem teste, toda
semana. Agora o host só é cortado quando nenhum estrato responde. Um estrato
morto ao lado de outros vivos cai sozinho. O relatório do run traz, por host,
estratos, amostra, aprovadas, resgate e decisão, sem a credencial.

### Histerese do funcional

Um stream já publicado sobrevive a falhas inconclusivas por alguns runs antes de
sair do funcional. Falha definitiva (404, 403, 410, conteúdo inválido) remove na
hora, sem carência.

| Variável | Padrão | Descrição |
| --- | --- | --- |
| `IPTV_FUNCTIONAL_GRACE_RUNS` | `2` | Runs de carência para stream testado que falhou de forma inconclusiva. `0` desliga a histerese. |
| `IPTV_UNTESTED_GRACE_RUNS` | `6` | Runs de carência para stream que sequer foi testado (circuito do host aberto ou prefiltrado). O teto evita que host morto de vez fique publicado para sempre. |

### HTTP assíncrono (P2, preflight)

O preflight da validação e o download de fontes HTTP usam `aiohttp` e
compartilham uma única sessão, pool de conexões e cache DNS por lote. HLS exige
manifesto válido e, quando declarado, a primeira referência; respostas HTML com
HTTP 200 são rejeitadas. O probe ativo continua em `ffmpeg` para preservar a
verificação de reprodução.

| Variável | Padrão | Descrição |
| --- | --- | --- |
| `IPTV_ASYNC_HTTP` | `1` | Habilita o preflight assíncrono. `0` mantém temporariamente o caminho legado. |
| `IPTV_DISCOVER_FETCH_BACKOFF` | `1` | Aplica backoff exponencial somente às fontes descobertas; fontes versionadas em `sources.txt` nunca são puladas. |
| `IPTV_DISCOVER_FETCH_BACKOFF_MIN_FAILURES` | `3` | Falhas reais consecutivas antes de pular uma rodada. Sucesso ou recuperação após tentativa real zera o estado. |
| `IPTV_DISCOVER_FETCH_BACKOFF_MAX_RUNS` | `14` | Teto de rodadas puladas na sequência 1, 2, 4, 8 e 14. Em rodada pulada, só cache raw recente pode ser reutilizado; não há request nem tentativa de mirror. |
| `IPTV_FETCH_DEAD_MIN_DAYS` | `5` | Dias seguidos de falha permanente de fetch (HTTP 404, 410, 451 ou resposta sem playlist) até a fonte virar proposta de arquivamento no source-health e sair do aviso de fetch do run (AUD-51). Erro transitório (timeout, DNS, 5xx, 403) nunca conta. |
| `STREAMWORKS_SOURCE_FETCH_ARCHIVE` | `0` | Com `1`, o source-health comenta no `sources.txt` as fontes com fetch morto, com a etiqueta de operador `# [fetch <motivo> <data>]` (o revive não desfaz; a volta é por `vault unretire`). Com `0`, só propõe na mensagem. |
| `STREAMWORKS_LIST_TMDB_DAILY_BUDGET` | `300` | Consultas novas ao TMDB por dia para títulos de lista do usuário sem ficha em cache (ADD-17). Só ao abrir a ficha de um título; `0` deixa só a leitura do cache. Sem `TMDB_API_TOKEN` nada é consultado. |
| `IPTV_HTTP_MAX_CONNECTIONS` | `IPTV_WORKERS` | Máximo de conexões na fase ativa/downloads. |
| `IPTV_HTTP_PREFLIGHT_MAX_CONNECTIONS` | `64` | Teto de conexões HTTP do preflight. A janela deslizante reserva parte do orçamento para o ffmpeg. |
| `IPTV_HTTP_PREFLIGHT_STREAM` | `0` | Com `1`, encaminha respostas HTTP válidas ao probe ativo assim que chegam. Requer preflight assíncrono e probe ativo. Volte a `0` para aguardar todos os lotes. |
| `IPTV_HTTP_PREFLIGHT_BATCH_SIZE` | `10000` | Máximo de itens por lote, com distribuição por host. |
| `IPTV_HTTP_PREFLIGHT_BATCH_DEADLINE` | `600` | Prazo por lote em segundos; itens restantes seguem para a fase ativa, sem falso negativo. |
| `IPTV_HTTP_MAX_PER_HOST` | `8` | Orçamento inicial por host; 429 e falhas transitórias o reduzem. |
| `IPTV_VOD_HTTP_MAX_PER_HOST` | `24` | Concorrência por host exclusiva de `streamworks vod`; não altera o pipeline linear. |
| `IPTV_VOD_CACHE_TTL_VALID` | `691200` | Oito dias para positivos HTTP/HLS do VOD semanal. Tokens e hosts degradados mantêm prazos curtos. O histórico de decaimento fica separado do linear. |
| `IPTV_VOD_MAX_DROP_PCT` | `4` | Queda percentual máxima por categoria no Cinema publicado. Cada filme e cada série contam uma vez, independentemente de cópias e episódios. Se qualquer categoria ultrapassar o limite, o snapshot anterior fica no ar até recuperação ou liberação com `IPTV_VOD_FORCE_PUBLISH=1`. Uma queda só de URLs acima do limite gera aviso de perda de redundância no relatório. Para ponteiros antigos, a trava recupera os títulos do banco publicado ou, se indisponíveis, compara URLs. |
| `IPTV_VOD_CARRY_DAYS` | `28` | Dias que o VOD semanal mantém os títulos publicados de uma origem que sumiu do inventário novo. Eles passam pelo mesmo teste de duas mídias por grupo e saem se reprovarem. Origem presente no inventário responde por si: título que ela retirou não volta. `0` desliga. |
| `IPTV_TVG_TYPE_VOD` | `0` | Com `1`, o merge manda ao VOD o que a fonte declara como filme ou série no `tvg-type`, mesmo sem extensão de vídeo no endereço. Vale para o daily e para o job semanal, que precisam do mesmo valor. A trava do daily (`IPTV_PUBLISH_MAX_DROP_PCT`) deixa de contar como perda só o título que o VOD publicado já serve, com o mesmo endereço e nome. Roteiro em `tools/ci/VOD_MIGRATION.md`. |
| `IPTV_VOD_GATE_MIN_PREVIOUS` | `1000` | Mínimo de URLs no snapshot publicado para aplicar a trava do VOD. |
| `IPTV_VOD_FORCE_PUBLISH` | `0` | `1` publica a geração VOD mesmo com queda acima do limite. Use só numa execução manual. |
| `IPTV_HTTP_MAX_BYTES` | `32768` | Limite de bytes para preflight, manifesto HLS e Range progressivo. |
| `IPTV_HTTP_RETRIES` | `0` | Retries do preflight. Transitórios (timeout/DNS/5xx) são adiados ao probe ativo com timeout cheio, então retry só re-esperava 4s sem mudar vereditos. |
| `IPTV_ACTIVE_ADAPTIVE_TIMEOUT` | `1` | Timeout ativo menor para URLs com preflight lento (fail-fast em host congestionado). `0` volta ao timeout único. |
| `IPTV_ACTIVE_SLOW_HOST_MS` | `3000` | Latência de preflight a partir da qual o probe usa o teto reduzido. |
| `IPTV_ACTIVE_SLOW_HOST_TIMEOUT` | `12` | Teto reduzido (nível overpowered, que já entregava 21% de válidos). |
| `IPTV_HTTP_RETRY_BUDGET_PER_HOST` | `2` | Máximo total de retries HTTP por host a cada execução. |
| `IPTV_CACHE_REUSE_INVALID` | `1` | Reutiliza negativos dentro do TTL. O runner full define `0` para revalidar todo negativo, inclusive 000/DNS/timeouts e 401/403 temporários. |
| `IPTV_ACTIVE_TRANSIENT_RETRIES` | `1` | Número de retries transitórios. Com `IPTV_ACTIVE_DEFERRED_RETRIES=1`, são executados numa segunda passagem após a fila principal. |
| `IPTV_ACTIVE_DEFERRED_RETRIES` | `1` | Adia retries de timeout/conexão/5xx/429 para não bloquear candidatos rápidos. |
| `IPTV_ACTIVE_FIRST_PASS_TIMEOUT` | `8` | Timeout curto da primeira passagem ativa quando retries tardios estão ligados. |
| `IPTV_ACTIVE_DEFERRED_RETRY_LIMIT` | `0` | Teto de candidatos da segunda passagem, priorizando URLs anteriormente válidas e aprovadas no preflight. `0` = sem teto: desde 2026-12-11 (AUD-04) toda transitória da 1ª passagem chega à 2ª. Daily e full aceitam `STREAMWORKS_DAILY_DEFERRED_RETRY_LIMIT` e `STREAMWORKS_FULL_DEFERRED_RETRY_LIMIT` (eram `15000` desde 2026-09-17, quando o run real mediu 11.241 candidatos e 10.000 deixaram 8.005 sem veredito). |
| `IPTV_ACTIVE_DEFERRED_RETRY_MIN_GAP` | `0` | Segundos mínimos entre a última falha transitória da 1ª passagem e o início da 2ª. Daily, full e VOD usam `60`. |
| `IPTV_ACTIVE_ADAPTIVE_HOST_TIMEOUT_MAX` | `45` | Teto do timeout das retentativas por host: p95 de sucesso do host no run × 1,5 + 2 s, nunca abaixo do timeout da retentativa (AUD-21). |
| `IPTV_ACTIVE_THIRD_PASS` | `0` | 3ª tentativa para o que seguiu transitório depois da 2ª. Daily, full e VOD ligam (`1`). |
| `IPTV_ACTIVE_THIRD_PASS_MIN_GAP` | `0` | Segundos entre o fim da 2ª passagem e a 3ª. Daily, full e VOD usam `120`. |
| `IPTV_ACTIVE_THIRD_PASS_BUDGET` | `900` | Orçamento de segundos da 3ª passagem; o que não couber fica com o veredito da 2ª. `0` = sem orçamento. |
| `IPTV_HOST_CIRCUIT_BREAKER` | `1` | Abre budget por host após falhas consecutivas; itens pulados são `not_tested`, nunca inválidos. |
| `IPTV_HOST_CIRCUIT_PROBE_EVERY` | `50` | Intervalo de itens pulados entre sondas de meia-abertura. |
| `IPTV_HOST_CIRCUIT_HEALTHY_PCT` | `50` | Host acima dessa taxa de sucesso no run é saudável: o breaker exige `IPTV_HOST_CIRCUIT_HEALTHY_FACTOR` vezes o limiar de falhas seguidas (AUD-04). |
| `IPTV_HOST_CIRCUIT_HEALTHY_MIN_SEEN` | `20` | Testes no host antes de a taxa contar como prova de saúde. |
| `IPTV_HOST_CIRCUIT_HEALTHY_FACTOR` | `4` | Multiplicador do limiar para host saudável (12 vira 48). |
| `IPTV_HOST_CIRCUIT_HEALTHY_PROBE_EVERY` | `5` | Sonda de meia-abertura a cada N pulos quando o host aberto era saudável. |
| `IPTV_STREAM_VAULT` | `1` | Cofre de streams (`src/iptv_vault.py`). Stream com falhas frescas seguidas vira `rejeito` e descansa fora da validação até o reteste agendado; o pulo conta como `not_tested` com motivo `vault_rejected`. Desde 2026-12-11 (AUD-02) a full não pula o cofre e o gate dela reprova esse pulo. `0` testa tudo a cada run. |
| `IPTV_STREAM_VAULT_PATH` | `data/stream_vault.db` | Estado por stream (chave HMAC, sem URL). Compartilhado por daily, full e disparos manuais. |
| `IPTV_STREAM_VAULT_PLAYLIST` | `data/vault/vault.m3u` | Jazida própria: streams funcionais resgatados de fontes em quarentena. Entra no merge como fonte `streamworks-vault`. |
| `IPTV_STREAM_VAULT_DEFINITIVE_STREAK` | `3` | Falhas seguidas (404/410, TLS, DNS, conteúdo inválido, decoder) para virar `rejeito`. |
| `IPTV_STREAM_VAULT_SOFT_STREAK` | `6` | Falhas seguidas de timeout, 401, 403 ou geo para virar `rejeito`: dependem de token, egress e horário. |
| `IPTV_STREAM_VAULT_DEFINITIVE_DAYS` | `7` | Descanso inicial de um rejeito definitivo; dobra a cada reteste que falha. |
| `IPTV_STREAM_VAULT_SOFT_DAYS` | `3` | Descanso inicial de um rejeito por falha branda. |
| `IPTV_STREAM_VAULT_MAX_DAYS` | `56` | Teto do descanso. Um único ok devolve o stream a `ouro` e zera o histórico. |
| `IPTV_STREAM_VAULT_SOFT_MAX_DAYS` | `3` | Teto do descanso das classes soft (timeout, 401, 403, geo). Até 2026-12-11 elas dobravam até 56 dias como um 404. |
| `IPTV_STREAM_VAULT_IGNORE` | `0` | Testa o cofre inteiro, sem descanso. Ligado pelo `run_full_validation_remote.sh`: a full mede quanto de cada classe voltou e grava em `vault_recovery`. |
| `IPTV_STREAM_VAULT_RECOVERY_FULL_PCT` | `50` | Recuperação medida na full em que o teto da classe cai para o descanso inicial. Com 0% o teto é `IPTV_STREAM_VAULT_MAX_DAYS`; entre um e outro, linear. |
| `IPTV_STREAM_VAULT_OK_MEMORY_DAYS` | `30` | Stream que funcionou nesse período nunca vira `rejeito`, só `suspeito`. No replay de 14 runs, reduziu os streams atrasados de 945 para 438 com quase a mesma economia. |
| `IPTV_STREAM_VAULT_PROBATION_PCT` | `5` | Porcentagem dos streams em descanso que voltam à validação a cada run, sorteada por dia e URL. `0` desliga. |
| `IPTV_STREAM_VAULT_PROBATION_KNOWN_PCT` | `25` | A mesma fatia para canais de família do registro (`src/channel_families.json`): Premiere, SporTV, ESPN... |
| `IPTV_PUBLISH_MAX_DROP_PCT` | `10` | Trava do daily (AUD-52): queda de publicados acima desta porcentagem, contra o snapshot de `current.json`, grava o snapshot sem trocar o ponteiro e termina o run como segurado (exit 3). `0` desliga. Medido em 30 pares de dailies: a pior queda normal foi 5,4%. |
| `IPTV_PUBLISH_MAX_DEAD_PCT` | `10` | Teto de mortes provadas que a trava do daily desconta. O canal no ar que reprova ganha um segundo teste no mesmo run; se os dois forem definitivos, ou se ele esgotar a carência de falhas, sai do publicado sem contar como perda. Acima do teto nada é descontado, porque morte em massa costuma ser defeito nosso ou queda de rede. As placas de aviso têm conta separada, com o mesmo teto. `0` desliga o desconto. |
| `IPTV_LINEAR_CARRY_DAYS` | `7` | Dias que um canal no ar continua no pool depois que a fonte dele sumiu. A validação testa cada um todo dia. Vale também para o canal cujo host foi bloqueado automaticamente: ele passa pelo teste e só sai com a morte provada. |
| `IPTV_PUBLISH_ALLOW_DROP` | `0` | Com `1`, o daily publica mesmo acima da trava. Para liberar um run já segurado sem refazer o daily, use `streamworks cli publish-held --run-id RUN_ID`. |
| `IPTV_FULL_GATE_MODE` | `enforcing` | `enforcing` grava `quality-*.json` e bloqueia promoção quando o gate falha; `audit` apenas avisa. |
| `IPTV_FULL_MAX_TRANSIENT_PCT` | `20.0` | Teto de `transient_unresolved` do full gate; valores acima bloqueiam a promoção do snapshot. |
| `IPTV_AUTO_QUARANTINE_TRANSIENT_HOSTS` | `0` | Com `1`, anexa hosts com circuito aberto a `blocked_hosts.txt` com TTL 14d. `0` só expõe `transient_host_suggestions` no relatório. |
| `IPTV_ACTIVE_DEFERRED_RETRY_TIMEOUT` | `0` | Piso de timeout (s) só da segunda passagem tardia: `max(timeout, piso)`. `0` reusa o timeout da 1ª passagem. O runner full exporta `24` — hosts que só respondem devagar precisam de mais tempo na retentativa, não de uma tentativa igual (recuperação de 31,8–34% indica cauda sensível a timeout). |
| `IPTV_ACTIVE_DEFERRED_RETRY_WORKERS` | `56` | Concorrência da segunda passagem e das lanes tardias: `min(workers×2, cap)`. O padrão acompanha `IPTV_WORKERS`; 48 passou sem OOM/EAGAIN e 56 é o próximo patamar observado. |
| `IPTV_PRESET_WORKERS` | — | Sobrescreve os workers do preset de validação sem criar preset novo. Definido automaticamente pelo runner full quando a VPN está ativa (ver abaixo). |
| `IPTV_SLOW_LANE` | `1` | Slow lane: hosts cronicamente lentos (≥15s por falha, sucesso <15%, amostra ≥5, nas últimas 3 fulls) saem da fila principal e são re-testados ao final com timeout longo. `0` desliga. |
| `IPTV_SLOW_LANE_RUNS` | `3` | Fulls consecutivas em que o host precisa qualificar. |
| `IPTV_SLOW_LANE_MIN_FAILS` | `5` | Amostra mínima de falhas por run para o host qualificar. |
| `IPTV_SLOW_LANE_MIN_AVG_SECONDS` | `15` | Custo médio mínimo por falha (s) para qualificar. |
| `IPTV_SLOW_LANE_MAX_SUCCESS_PCT` | `15` | Taxa de sucesso máxima para qualificar (%). |
| `IPTV_SLOW_START_LANE` | `1` | Lane de início lento: hosts **válidos** cujo primeiro frame passa do timeout do 1º passe (FAST com SSAI: wurl, amagi, cloudfront) pulam o 1º passe e vão direto ao passe tardio de timeout longo. Decide pelo full mais recente em que o host teve amostra suficiente, dentro das últimas `IPTV_SLOW_LANE_RUNS` fulls. Só atua com `IPTV_ACTIVE_DEFERRED_RETRIES=1`. `0` desliga. |
| `IPTV_SLOW_START_MIN_VALID` | `3` | Válidos frescos mínimos do host no full para decidir. |
| `IPTV_SLOW_START_MIN_AVG_SECONDS` | `IPTV_ACTIVE_FIRST_PASS_TIMEOUT` | Latência média dos válidos (s) a partir da qual o host entra na lane. |

Com a janela ligada, até `P = min(workers, 32)` sondas rodam durante o HTTP.
O HTTP usa até `min(64 − P, IPTV_HTTP_PREFLIGHT_MAX_CONNECTIONS, workers × IPTV_VALIDATION_INFLIGHT_FACTOR)`
produtores. Cada um espera vaga com no máximo uma resposta pronta. O limite por
host das sondas é o menor entre `IPTV_HTTP_MAX_PER_HOST` e `IPTV_HOST_CONCURRENCY`.
O AIMD desconta essa reserva de seu teto, mantendo pelo menos uma conexão HTTP.
Após o HTTP, o restante volta ao limite normal de workers. A duração do lote
inclui espera por vaga. Um prazo vencido preserva sondas já admitidas.

Com 48 a 64 workers e valores padrão, são até 32 sockets HTTP em uso e 32
sondas simultâneas. O cliente fecha sockets ociosos nessa modalidade. Para
estimar FDs do pai, some aos descritores de base os 32 sockets HTTP e dois
pipes por ffmpeg (stdout e stderr), cerca de 96 FDs adicionais em regime
estável. Criação dos processos, DNS, TLS, arquivos e sockets dos filhos precisam
de margem. O teto de 64 operações não limita o total de FDs do sistema.
O cliente respeita `Retry-After` de 429 e 503 antes de repetir o GET ou sondar
o host. Se a espera restante exceder o prazo de um lote na fase ativa, a URL
fica sem teste e sem cache negativo. Confira `async_http.stream_probes`,
`stream_http_limit` e `stream_probe_limit` em `validation.json` antes de ampliar o uso.

`ranking.csv` e `validation.json.source_ranking` expõem contribuição válida única,
estabilidade e churn aproximado de status em 30 dias, tempo desperdiçado e custo
de probe por válido fresco. O ranking usa contribuição/estabilidade primeiro e
custo como desempate; taxa bruta isolada não remove uma fonte.

Quando existe proxy SOCKS/Tor, o preflight assíncrono retorna ao caminho
`curl`, que preserva DNS remoto (`socks5h`) sem exigir uma segunda biblioteca
de SOCKS. `validation.json` expõe `async_http`, `validation_stages`,
`adaptive_hosts` e `circuit_skipped`; `not_tested` separa hosts pulados de
streams efetivamente inválidos.

### Scanner de logos (P3)

`streamworks logos` prioriza a logo declarada, depois o índice oficial do
`iptv-org` por `tvg-id`, aliases exatos e o índice curado `tv-logo/tv-logos`.
Correspondência fuzzy permanece desativada. O scanner usa um User-Agent
identificável — exigido pela Wikimedia —, valida conteúdo e redirects, bloqueia
redes privadas e não herda proxies do ambiente.

HTTP 429 é transitório: tem TTL curto, ativa cooldown para o host e não entra na
compactação de hosts mortos. Hosts sensíveis, por padrão `i.imgur.com`, são
serializados, espaçados e limitados por run. URLs excedentes ficam `deferred` e
voltam nos dailies seguintes; uma logo adiada ainda pode ser substituída no mesmo
run por um fallback verificado.

Corpos já validados são armazenados em `data/cache/logo_proxy`, por chave SHA-256
opaca e com orçamento LRU. O control-room serve esse conteúdo no proxy sem novo
hotlink. Falha de cache nunca afeta a playlist funcional.

Logo cujo host saiu do DNS recebe 502 (`upstream_dns_error`), e o proxy lembra
do host por dez minutos em memória, sem nova consulta por card. O 403 fica para
logo fora do catálogo e para host de rede privada.

A herança entre canais equivalentes tenta primeiro `tvg-id` exato + país e depois
título saneado + país. O relatório `logo_unmatched.json` usa o mesmo saneamento
de ruído de fonte/contêiner do lookup e não expõe URLs, queries ou credenciais.
`streams_with_accessible_logo` e os cortes por fonte/país incluem heranças; o
campo `*_before_reuse` preserva a medição anterior para comparação.

| Variável | Padrão | Descrição |
| --- | --- | --- |
| `IPTV_LOGO_SCAN` | `1` | Inclui o scanner no daily; `0` desativa a etapa. |
| `IPTV_LOGO_TIMEOUT` | `8` | Timeout por tentativa, em segundos. |
| `IPTV_LOGO_MAX_BYTES` | `2097152` | Máximo lido por imagem. |
| `IPTV_LOGO_CONCURRENCY` | `8` | Downloads globais simultâneos. |
| `IPTV_LOGO_MAX_PER_HOST` | `4` | Conexões simultâneas por host comum. |
| `IPTV_LOGO_TTL` | `86400` | TTL de uma observação normal. |
| `IPTV_LOGO_NEGATIVE_TTL` | `604800` | TTL de falha definitiva, como 404/410 ou imagem inválida. |
| `IPTV_LOGO_TRANSIENT_TTL` | `900` | TTL curto de 429, cooldown ou orçamento esgotado. |
| `IPTV_LOGO_USER_AGENT` | `StreamWorks-logo-index/1 (...)` | Identidade HTTP enviada a CDNs e Wikimedia. |
| `IPTV_LOGO_RATE_LIMITED_HOSTS` | `i.imgur.com` | Hosts que recebem pacing e orçamento especial. |
| `IPTV_LOGO_RATE_LIMIT_HOST_BUDGET` | `300` | Requests máximos por host sensível e run. |
| `IPTV_LOGO_RATE_LIMIT_HOST_INTERVAL` | `0.2` | Intervalo mínimo entre requests ao host sensível. |
| `IPTV_LOGO_RATE_LIMIT_COOLDOWN` | `300` | Cooldown mínimo após 429; `Retry-After` maior prevalece. |
| `IPTV_LOGO_CANDIDATE_LIMIT` | `5` | Máximo de candidatos ordenados por entrada. |
| `IPTV_LOGO_CACHE_MAX_BYTES` | `536870912` | Orçamento LRU do cache compartilhado com o proxy. |
| `IPTV_LOGO_PROXY_CACHE_TTL` | `604800` | Retenção do corpo no proxy antes de buscar upstream. |
| `IPTV_LOGO_ADOPT` | `1` | Reescreve `tvg-logo` com fallback verificado. |
| `IPTV_LOGO_INDEX_TTL` | `604800` | TTL dos índices, revalidados por ETag. |
| `IPTV_LOGO_INDEX_TIMEOUT` | `10` | Timeout para atualizar os índices. |
| `IPTV_LOGO_DEAD_HOST_MIN_URLS` | `20` | Amostra mínima para compactar host definitivamente morto. |
| `IPTV_LOGO_UNMATCHED_REPORT_LIMIT` | `1000` | Limite do ranking sanitizado para curadoria. |
| `IPTV_LOGO_SIBLING_REUSE` | `1` | Herda primeiro por `tvg-id` exato + país e depois por título saneado + país. |

### Saúde comparativa, discovery e watchdog

Cada `run_id` entra no schema v2 de `data/performance_history.json` com
`run_kind`, `preset`, `slot`, `config_hash`, `image_digest`, `egress_id` opaco e
`cohort_key`. O gate usa a mediana das últimas sete execuções do escopo mais
estrito com pelo menos três runs: `exact` (mesma `cohort_key`),
`compatible_egress` (tipo, preset, configuração e egress), `compatible_config`
(tipo, preset e configuração) e `compatible_kind` (tipo e preset). Tipos de
run nunca se misturam. O escopo usado sai em `performance.baseline.scope`. Sem
histórico comparável, `vs_baseline` e `vs_previous` ficam `null` e o estado é
`warming_up`; sucesso técnico da publicação continua separado da saúde do
catálogo.

Configuração de fontes nova (AUD-44): quando a comparação cai para
`compatible_kind` porque o `config_hash` atual tem menos de três runs, a
mediana vem de dailies com outro conjunto de fontes. A quarentena e o revive
automáticos também reescrevem `sources.txt` e mudam o `config_hash` (em 51 de
99 dailies a configuração atual tinha até três runs), então a regra exige que o
número de fontes mude de verdade: o `fetch_total` do run contra a mediana do
`sources_total` do histórico, com variação de pelo menos
`IPTV_HEALTH_CONFIG_SOURCES_SHIFT_PCT`. Foi de 1.751 para 175 em 2026-12-11; as
trocas automáticas variaram até ~2%. Sem o campo no run ou no histórico, a
regra não dispara. Se, além disso, o pool (`checked_delta_pct`) mudou pelo
menos `IPTV_HEALTH_CONFIG_POOL_SHIFT_PCT` no mesmo sentido dos válidos e a taxa
não caiu além de `IPTV_HEALTH_RATE_WARN_PP`, a variação de válidos é efeito da
mudança: o alerta `functional_drop` dá lugar a um alerta `info`
`config_changed` ("configuração de fontes mudou: fontes 1.751 → 175, pool
-74,0% e válidos -59,1% vs mediana; baseline nova em formação (2/3 runs)"), e
`performance.baseline` ganha `reason: "config_changed"`, `current_config_runs`
(runs com o mesmo `config_hash`, incluindo o run atual: o 2º daily da
configuração nova diz "2/3 runs"), `config_min_runs` (runs exigidos para o
escopo próprio, hoje 3) e `sources_median`. O estado é
`warming_up`, a menos que outro alerta (taxa, piso, fetch) o deixe `degraded`
ou `critical`. Alertas `info` não contam para o estado nem para o
`quality_score`. Taxa pior ou pool estável continuam alarmando: é o caso do
egress do Mullvad de 2026-10, em que a taxa caiu de 47% para 37% na mesma
comparação. A decisão de só fontes brasileiras (AUD-41) fez os dois dailies de
2026-12-11 saírem como "degradação crítica" com válidos -59% e taxa +13,7 pp.

| Variável | Padrão | Descrição |
| --- | --- | --- |
| `STREAMWORKS_DISCOVERY_SCHEDULE` | `weekly` | No Docker, executa discovery apenas na rodada das 02:00 de sábado; aceita `daily`, `always` e `off`. As demais rodadas reutilizam o inventário e o backoff/ETag das fontes. |
| `STREAMWORKS_PIPELINE_TZ` | `America/Sao_Paulo` | Fuso único de cron, runners, watchdog, bot e backup; evita procurar o relatório do dia seguinte antes da meia-noite local. |
| `STREAMWORKS_RUN_ID` | UUID gerado | Correlação interna propagada por fila, runner, relatórios, estado e Telegram. Normalmente não deve ser definida manualmente. |
| `STREAMWORKS_RUN_SLOT` | `manual`/`queued` | Identifica a janela/coorte operacional do run; o runner da fila injeta o valor. |
| `STREAMWORKS_TELEGRAM_EVENT_KEY` | vazio | Chave interna `run_id:event_type`; quando presente, o envio passa pela outbox e ledger idempotente. |
| `STREAMWORKS_TELEGRAM_MESSAGES_MAX_BYTES` | `5242880` (5 MiB) | Tamanho de `logs/telegram-messages.jsonl` (texto completo de cada mensagem aceita) a partir do qual ele vira `telegram-messages.jsonl.1` antes da próxima escrita; guarda um só antigo. Valor inválido ou não positivo usa o padrão. |
| `IPTV_HEALTH_VALID_WARN_PCT` | `8` | Queda percentual de streams funcionais contra a mediana que degrada a publicação. |
| `IPTV_HEALTH_VALID_CRITICAL_PCT` | `15` | Queda percentual que classifica degradação crítica. |
| `IPTV_HEALTH_RATE_WARN_PP` | `5` | Queda em pontos percentuais da taxa de sucesso para aviso. |
| `IPTV_HEALTH_RATE_CRITICAL_PP` | `10` | Queda em pontos percentuais da taxa para estado crítico. |
| `IPTV_HEALTH_CONFIG_SOURCES_SHIFT_PCT` | `10` | Variação mínima do número de fontes do run contra a mediana do histórico para a regra `config_changed`. Quarentena e revive automáticos mudam o `config_hash` com variação de até ~2% das fontes; sem essa trava, a queda de uma fonte ou host grande com taxa estável seria lida como mudança de configuração. |
| `IPTV_HEALTH_CONFIG_POOL_SHIFT_PCT` | `30` | Variação mínima do pool contra a mediana, no mesmo sentido dos válidos, para tratar a queda de uma configuração de fontes nova (menos de três runs, escopo `compatible_kind`) como baseline em formação (`config_changed`) em vez de degradação. |
| `IPTV_HEALTH_SUCCESS_MIN_PCT` | `20` | Piso absoluto (detector de colapso do validador). Regressões normais usam os gates relativos à mediana; 45% antigo disparava critical em todos os runs da série 21–40%. |
| `IPTV_WATCHDOG_DROP_PCT` | `15` | Queda entre playlists consecutivas; só alerta quando a saúde comparativa (mediana) está indisponível, ou acima de 30%. Com `baseline.reason = config_changed` no `latest.json`, a queda vira contexto (ℹ️). |
| `IPTV_SOURCE_FAILURE_STREAK` | `2` | Falhas consecutivas para declarar source ativa quebrada. |
| `IPTV_SOURCE_RECOVERY_STREAK` | `2` | Sucessos consecutivos para declarar recuperação de source ativa. |
| `IPTV_QUARANTINE_REVIVAL_STREAK` | `3` | Sucessos consecutivos antes de sugerir reativação. |
| `IPTV_QUARANTINE_LOSS_STREAK` | `2` | Falhas consecutivas para retirar uma candidatura de reativação. |

### Operação do catálogo (P4)

Os comandos `catalog-stats`, `catalog-verify`, `catalog-compact --apply`,
`runs`, `catalog-cutover-status`, `catalog-export`, `catalog-compare` e os
comandos explícitos de `catalog-activate`/`catalog-rollback` retornam JSON. Os
modos aceitos em `IPTV_CATALOG_MODE` são `off`, `shadow`, `candidate` e
`active`; valores inválidos falham fechados. `active` exige gate 7/7,
verificação, candidato comparado e ponteiro de promoção válido. Consulte
[Catálogo e snapshots](../operations/catalog.md) para retenção, privacidade,
recuperação e rollback.

### Autenticação Bearer

| Variável             | Padrão | Descrição                             |
| -------------------- | ------ | ------------------------------------- |
| `IPTV_BEARER_<HOST>` | —      | Bearer token para o host especificado |

O hostname é convertido para maiúsculas com underlines (`.` e `-` → `_`):

- `servidor.tv` → `IPTV_BEARER_SERVIDOR_TV`
- `my-iptv.host.com` → `IPTV_BEARER_MY_IPTV_HOST_COM`

```bash
export IPTV_BEARER_SERVIDOR_TV="eyJhbGciOiJIUzI1..."
```

### Notificações e journal

| Variável         | Padrão | Descrição                                                     |
| ---------------- | ------ | ------------------------------------------------------------- |
| `IPTV_NO_NOTIFY` | —      | `1` desativa notificações desktop via `notify-send`           |
| `JOURNAL_STREAM` | —      | Quando definido pelo systemd, logs recebem prioridade journal |

### Hub desktop (Electron)

| Variável                 | Padrão | Descrição                                                                       |
| ------------------------ | ------ | --------------------------------------------------------------------------------- |
| `STREAMWORKS_HW_DECODE`  | `1`    | `0` força decode de vídeo por software no Chromium (`--disable-accelerated-video-decode`) |
| `STREAMWORKS_VERBOSE_GPU_LOGS` | `0` | `1` desliga o filtro de ruído de stderr do Chromium (VA-API, Vulkan, SharedImage, Fontconfig) |

A VA-API fica ativa por padrão porque HEVC/H.265 depende dela em vários drivers
Linux. Em compositors wlroots (Hyprland, Sway), o `VaapiVideoDecoder` rejeita
frames MPEG-TS com PTS/NAL quebrados e repete `error decoding stream` no log; o
playback não quebra — cai no transcode fMP4 —, mas o ruído incomoda. Com
`STREAMWORKS_HW_DECODE=0` o decode passa a ser por software: funciona em todos
os codecs, inclusive HEVC, ao custo de mais CPU.

Por padrão, `streamworks desktop` filtra do stderr as linhas de ruído do
Chromium que não indicam falha real (`error decoding stream` da VA-API, aviso de
Vulkan no Wayland, `ProduceSkia`/mailbox inexistente e o aviso de cache do
Fontconfig), resumindo quantas foram omitidas ao sair.
`STREAMWORKS_VERBOSE_GPU_LOGS=1` mostra tudo de novo.

### Proxy e transcode do player web

Usados pelo `control_room_server.py` quando o player roda no navegador (PWA,
Safari/iPad/iPhone), que não tem o protocolo `iptv://` do Electron.

| Variável | Padrão | Descrição |
| -------- | ------ | --------- |
| `IPTV_HLS_PROXY_TIMEOUT` | `20` | Timeout (s) do `/hls-proxy` ao abrir a origem. |
| `IPTV_HLS_PROXY_CHUNK_SIZE` | `65536` | Bytes por leitura repassada pelo `/hls-proxy`. |
| `IPTV_TRANSCODE_TIMEOUT` | `20` | `-rw_timeout` (s) do ffmpeg do `/stream-transcode`. |
| `IPTV_TRANSCODE_HLS_DIR` | `/tmp/streamworks-transcode` | Diretório das sessões HLS geradas pelo ffmpeg. |
| `IPTV_TRANSCODE_HLS_SEG_DURATION` | `3` | Duração do segmento no ao vivo. O VOD usa 6 s fixos. |
| `IPTV_TRANSCODE_HLS_KEEP` | `10` | Segmentos mantidos na janela deslizante do ao vivo. |
| `IPTV_TRANSCODE_TTL` | `120` | Segundos sem acesso até encerrar uma sessão ao vivo. |
| `IPTV_TRANSCODE_VOD_TTL` | `1800` | Segundos sem acesso até encerrar uma sessão VOD (`?vod=1`). Com a playlist completa o Safari para de pedir o manifest, e uma pausa longa não pode apagar o filme já remuxado. |

No navegador, filme e episódio (progressivo) vão a `/stream-transcode?vod=1`:
o ffmpeg lê a origem por uma conexão sequencial e grava HLS EVENT completo. Só
um VOD fica ativo por vez, porque contas Xtream limitam conexões. Detalhes em
`docs/architecture/playback.md`.

### Alertas de queda de qualidade

| Variável                | Padrão | Descrição                                                                                         |
| ----------------------- | ------ | ------------------------------------------------------------------------------------------------- |
| `IPTV_ALERT_DROP_PCT`   | `30`   | Queda em pontos percentuais na taxa de sucesso que dispara alerta de falha em massa               |
| `IPTV_ALERT_MIN_ENTRIES` | `50`   | Volume mínimo de streams testados para que o alerta seja avaliado (evita falsos positivos em runs pequenos) |

O alerta é emitido via `feedback(level="error")` ao final de `validate_playlist()`,
comparando com a mediana das execuções válidas dos últimos 7 dias em
`data/reports/`. Relatórios ausentes, corrompidos ou mal tipados são ignorados;
eles nunca interrompem a validação atual.

### Descoberta de fontes

| Variável                   | Padrão  | Descrição                                                                              |
| -------------------------- | ------- | -------------------------------------------------------------------------------------- |
| `IPTV_DISCOVER_WORKERS`    | `8`     | Threads paralelas para crawl de seeds durante `streamworks discover`                        |
| `IPTV_DISCOVER_CACHE_TTL`  | `86400` | TTL em segundos do cache de páginas crawladas (1 dia). `0` desativa o cache de crawl   |
| `IPTV_DISCOVER_MAX_LINKS`  | `1500`  | Teto de links extraídos por seed. Teste com 3.000 preservou as mesmas 1.473 fontes: os links extras dos índices iptv-org eram duplicatas da seed principal |

```bash
# Crawl mais agressivo sem cache
IPTV_DISCOVER_WORKERS=16 IPTV_DISCOVER_CACHE_TTL=0 streamworks discover --max-links 1000
```

---

## Exemplos práticos de configuração

### Aumentar agressividade de fetch

```bash
IPTV_FETCH_WORKERS=64 IPTV_FETCH_TIMEOUT=30 streamworks fetch
```

### Validação conservadora (redes lentas)

```bash
IPTV_HOST_CONCURRENCY=2 IPTV_HOST_DELAY_MS=500 streamworks validate --timeout 30 --workers 4
```

### Validação por preset

```bash
streamworks validate --preset fast
streamworks validate --preset turbo
streamworks validate --preset max
streamworks validate --preset overpowered  # 56 workers / 12s, para hosts com ampla RAM/CPU
streamworks validate --preset sweet-full    # 56 workers / 14s, default do daily, do full e do /trigger
streamworks validate --preset sweet-daily   # 16 workers / 18s, perfil antigo do daily (só explícito)
streamworks full-validation --preset sweet-full
```

### Desativar cache para comparação limpa

```bash
streamworks validate --no-cache
# ou globalmente
IPTV_CACHE_TTL=0 streamworks validate
```

### Fonte privada com Bearer token

```bash
# Em ~/.bashrc ou em um .env carregado antes do streamworks:
export IPTV_BEARER_MINHA_TV="token-secreto"
```

```
# config/sources.txt:
minha-tv|https://minha.tv/lista.m3u|privado|autenticada via IPTV_BEARER_MINHA_TV
```

---

## Tabela de ação após mudança de config

| Arquivo alterado       | Comando para aplicar                              |
| ---------------------- | ------------------------------------------------- |
| `sources.txt`          | `streamworks update` ou `streamworks fetch && streamworks merge` |
| `discovery_seeds.txt`  | `streamworks daily` (inclui discover)                  |
| `source_allowlist.txt` | `streamworks fetch` (filtra no próximo fetch)          |
| `filters.txt`          | `streamworks normalize`                                |
| `blocked_hosts.txt`    | `streamworks normalize`                                |
| `epgs.txt`             | `streamworks normalize` ou `streamworks update`             |
| `profiles.json`        | `streamworks profiles`                                 |
| `gui_settings.json`    | Reabra a GUI ou clique em recarregar              |
