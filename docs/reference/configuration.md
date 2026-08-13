# Guia De Configuração

## Visão geral

```
config/
  sources.txt           → fontes diretas de M3U
  discovery_seeds.txt   → seeds para descoberta automática
  source_allowlist.txt  → domínios autorizados no crawler
  blocked_hosts.txt     → hosts bloqueados no normalize
  filters.txt           → regex de rejeição
  epgs.txt              → guias XMLTV/EPG
  profiles.json         → perfis temáticos
  gui_settings.json     → parâmetros persistidos pela GUI
```

Altere pela GUI (`streamworks desktop → Configurações`) ou diretamente no editor. Após mudança manual, rode o comando correspondente (ver tabela ao final).

---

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
origem secundária com health checks próprios (IPTV Nexus). Todos continuam
passando pela validação ativa local; o status declarado pelo upstream nunca é
usado como veredito.

No droplet, `tools/ci/droplet.sh deploy` acrescenta defaults ainda ausentes por
nome ou URL. Uma linha já existente, mesmo comentada, é preservada para que uma
implantação não reative quarentenas nem apague fontes adicionadas pela operação.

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
| `IPTV_FETCH_MAX_BYTES` | `0`      | Teto de bytes por fonte (Range HTTP; 0 = ilimitado). Trunca dumps gigantes em vez de abortar |
| `IPTV_SOURCE_MAX_ENTRIES` | `0`   | Teto de entradas por fonte no merge (0 = ilimitado)  |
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
| `IPTV_WORKERS`                  | `32`                             | Threads de validação paralela                          |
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
| `IPTV_CACHE_INCREMENTAL_VACUUM_PAGES` | `0` | Páginas de compactação incremental após expurgo; `0` evita compactar no caminho diário |
| `IPTV_CACHE_BATCHED` | `1` | Usa leitura/escrita SQLite em lote; `0` restaura temporariamente o caminho unitário para diagnóstico/rollback |

O cache fica em `data/validation_cache.db` (SQLite, WAL mode, thread-safe).
As chaves normalizam apenas host/esquema, porta-padrão, fragmento e `?` vazio;
query strings permanecem distintas por segurança. A validação consulta e grava
em lote, remove entradas expiradas no início/fim da execução e registra a
manutenção em `validation.json`.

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
| `IPTV_HOST_PREFILTER_MIN_SUCCESS_PCT` | `2`      | Se a amostra ficar abaixo desse % de sucesso, host é pulado   |
| `IPTV_HOST_PREFILTER_TIMEOUT`         | `5`      | Timeout por URL durante a amostragem do host-prefilter        |

O limiar de `IPTV_HOST_PREFILTER_MIN_URLS` precisa caber no catálogo real: com
5000 o prefiltro nunca disparava, porque em 2026-08-03 o maior host tinha 442
URLs e só 8 passavam de 150.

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
| `IPTV_HTTP_MAX_CONNECTIONS` | `IPTV_WORKERS` | Máximo de conexões no lote HTTP. |
| `IPTV_HTTP_MAX_PER_HOST` | `8` | Orçamento inicial por host; 429 e falhas transitórias o reduzem. |
| `IPTV_HTTP_MAX_BYTES` | `32768` | Limite de bytes para preflight, manifesto HLS e Range progressivo. |
| `IPTV_HTTP_RETRIES` | `1` | Retries para GET de preflight em timeout/DNS/conexão, 429 e 5xx. |
| `IPTV_HTTP_RETRY_BUDGET_PER_HOST` | `2` | Máximo total de retries HTTP por host a cada execução. |

Quando existe proxy SOCKS/Tor, o preflight assíncrono retorna ao caminho
`curl`, que preserva DNS remoto (`socks5h`) sem exigir uma segunda biblioteca
de SOCKS. `validation.json` expõe `async_http`, `validation_stages`,
`adaptive_hosts` e `circuit_skipped`; `not_tested` separa hosts pulados de
streams efetivamente inválidos.

### Scanner de logos (P3)

`streamworks logos` prioriza logos declaradas por `tvg-logo` e tenta o catálogo
curado para entradas sem logo. A árvore real do `tv-logo/tv-logos` é indexada
por país e alias exato; as URLs usam o SHA imutável listado pela API, portanto o
scanner não fabrica caminhos. O manifesto fica em
`data/cache/tv_logos_index.json`, é revalidado com ETag e continua utilizável
em modo stale se o GitHub estiver temporariamente indisponível.

Esta é uma etapa independente e nunca remove streams da playlist funcional.
URLs fora de HTTP(S), sem DNS público ou que resolvam para redes privadas são
bloqueadas inclusive após redirects e durante a resolução usada na conexão. O
scanner não herda proxies do ambiente, limita concorrência por host e revalida
itens expirados com ETag/Last-Modified. O resultado fica em
`data/reports/<data>/logo_report.json` e no catálogo local; URLs são persistidas
somente como HMAC opaca e referência sem valores de query. Hosts com amostra
mínima, zero sucesso e apenas falhas definitivas mantêm o cache por URL, mas
observações redundantes dos runs seguintes são compactadas.

O relatório complementar `logo_unmatched.json` ordena os títulos ainda ausentes
do índice por país, título normalizado, volume e fontes. Ele não contém URLs,
queries ou credenciais: serve para confirmar o arquivo real e adicionar aliases
exatos de maior impacto. Correspondência fuzzy permanece desativada.

| Variável | Padrão | Descrição |
| --- | --- | --- |
| `IPTV_LOGO_SCAN` | `1` | Inclui o scanner no `streamworks daily`; `0` é rollback operacional. |
| `IPTV_LOGO_TIMEOUT` | `8` | Timeout por logo em segundos. |
| `IPTV_LOGO_MAX_BYTES` | `2097152` | Tamanho máximo lido para uma imagem. |
| `IPTV_LOGO_CONCURRENCY` | `8` | Máximo de downloads de logo simultâneos. |
| `IPTV_LOGO_MAX_PER_HOST` | `4` | Máximo simultâneo contra um mesmo host. |
| `IPTV_LOGO_TTL` | `86400` | TTL em segundos da observação; evita novo GET da mesma URL. |
| `IPTV_LOGO_NEGATIVE_TTL` | `604800` | TTL de 404/410, URL inválida ou bloqueada; evita repetir falhas permanentes por 7 dias. |
| `IPTV_LOGO_ADOPT` | `1` | Reescreve `tvg-logo` nas playlists da execução com a logo verificada. |
| `IPTV_LOGO_INDEX_TTL` | `604800` | TTL do manifesto real do `tv-logos`; após expirar, usa ETag e preserva o último índice válido em falha transitória. |
| `IPTV_LOGO_INDEX_TIMEOUT` | `10` | Timeout em segundos para atualizar o índice fixo do GitHub. |
| `IPTV_LOGO_DEAD_HOST_MIN_URLS` | `20` | Amostra mínima de URLs únicas para compactar observações redundantes de um host com 0% de acesso e somente falhas definitivas. |
| `IPTV_LOGO_UNMATCHED_REPORT_LIMIT` | `1000` | Máximo de títulos distintos no ranking sanitizado `logo_unmatched.json`; `0` mantém somente os totais. |
| `IPTV_LOGO_SIBLING_REUSE` | `1` | O mesmo canal vindo de outra fonte herda a logo já verificada no run, sem nenhuma requisição nova. A identidade é título normalizado + país, então não mistura homônimos de mercados diferentes. |

### Saúde comparativa, discovery e watchdog

Cada `run_id` entra em `data/performance_history.json`; portanto as rodadas das
02:00 e 14:00 são pontos distintos. O gate usa mediana das últimas sete
execuções, compara também com a execução imediatamente anterior e não confunde
sucesso técnico da publicação com saúde do catálogo.

| Variável | Padrão | Descrição |
| --- | --- | --- |
| `STREAMWORKS_DISCOVERY_SCHEDULE` | `daily` | Descoberta na rodada das 02:00; aceita `weekly`, `always` e `off`. A rodada das 14:00 reutiliza o inventário. |
| `IPTV_HEALTH_VALID_WARN_PCT` | `8` | Queda percentual de streams funcionais contra a mediana que degrada a publicação. |
| `IPTV_HEALTH_VALID_CRITICAL_PCT` | `15` | Queda percentual que classifica degradação crítica. |
| `IPTV_HEALTH_RATE_WARN_PP` | `5` | Queda em pontos percentuais da taxa de sucesso para aviso. |
| `IPTV_HEALTH_RATE_CRITICAL_PP` | `10` | Queda em pontos percentuais da taxa para estado crítico. |
| `IPTV_WATCHDOG_DROP_PCT` | `15` | Proteção simples adicional contra queda entre playlists consecutivas. |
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
streamworks full-validation --preset overnight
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
