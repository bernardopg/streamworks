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
    "prefer_validated": true,
    "max_entries": 500
  }
]
```

`sources`, `groups` e `hosts` exigem correspondência exata após normalização para minúsculas. `include`, `exclude`, `languages` e `regions` aceitam correspondência parcial.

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
| `IPTV_CACHE_TTL`         | `604800` | Validade do cache em segundos (7 dias). `0` desativa o cache                     |
| `IPTV_CACHE_TTL_VALID`   | `604800` | TTL para resultados válidos (sucessos)                                           |
| `IPTV_CACHE_TTL_INVALID` | `86400`  | TTL para resultados inválidos (falhas), reduzindo persistência de falhas antigas |

O cache fica em `data/validation_cache.db` (SQLite, WAL mode, thread-safe).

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
| `IPTV_HOST_PREFILTER`                 | `1`      | Amostra hosts de alto volume e pula os claramente “mortos”    |
| `IPTV_HOST_PREFILTER_MIN_URLS`        | `5000`   | Só aplica host-prefilter acima desse volume por host          |
| `IPTV_HOST_PREFILTER_SAMPLE`          | `25`     | Quantidade de URLs usadas na amostra por host                 |
| `IPTV_HOST_PREFILTER_SAMPLE_LARGE`    | `100`    | Tamanho de amostra para hosts muito grandes                   |
| `IPTV_HOST_PREFILTER_LARGE_HOST_URLS` | `100000` | A partir desse volume, usa a amostra grande                   |
| `IPTV_HOST_PREFILTER_MIN_SUCCESS_PCT` | `2`      | Se a amostra ficar abaixo desse % de sucesso, host é pulado   |
| `IPTV_HOST_PREFILTER_TIMEOUT`         | `5`      | Timeout por URL durante a amostragem do host-prefilter        |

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

### Alertas de queda de qualidade

| Variável                | Padrão | Descrição                                                                                         |
| ----------------------- | ------ | ------------------------------------------------------------------------------------------------- |
| `IPTV_ALERT_DROP_PCT`   | `30`   | Queda em pontos percentuais na taxa de sucesso que dispara alerta de falha em massa               |
| `IPTV_ALERT_MIN_ENTRIES` | `50`   | Volume mínimo de streams testados para que o alerta seja avaliado (evita falsos positivos em runs pequenos) |

O alerta é emitido via `feedback(level="error")` ao final de `validate_playlist()`, comparando com a média dos últimos 7 dias de `data/reports/`.

### Descoberta de fontes

| Variável                   | Padrão  | Descrição                                                                              |
| -------------------------- | ------- | -------------------------------------------------------------------------------------- |
| `IPTV_DISCOVER_WORKERS`    | `8`     | Threads paralelas para crawl de seeds durante `streamworks discover`                        |
| `IPTV_DISCOVER_CACHE_TTL`  | `86400` | TTL em segundos do cache de páginas crawladas (1 dia). `0` desativa o cache de crawl   |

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
