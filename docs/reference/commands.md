# Referência De Comandos

## Visão geral

```
streamworks <comando> [opções]    ← interface principal (uso diário)
streamworks desktop                   ← interface gráfica
streamworks desktop                   ← app desktop StreamWorks
streamworks                  ← entry point instalado via pip install -e .
python3 src/iptv_pipeline.py ← camada de baixo nível
```

---

## Workflows

### Atualização rápida da biblioteca

```
fetch → merge → normalize → profiles → dashboard
```

```bash
streamworks update
```

### Validação da biblioteca atual

```
[normalized.m3u] → validate (cache + rate limit) → functional.m3u + ranking.csv
[vod-normalized.m3u] → vod (cache + HTTP range) → vod.m3u
```

```bash
streamworks validate
```

### Rotina diária completa

```
discover → fetch → merge → normalize → validate → profiles → dashboard → archive → snapshot atômico
```

```bash
streamworks daily
```

### Investigação etapa a etapa

```bash
streamworks fetch     # baixar fontes
streamworks merge     # consolidar
streamworks normalize # filtrar/limpar
streamworks validate  # testar canais lineares
streamworks vod       # testar filmes e séries em pipeline independente
streamworks profiles  # gerar recortes
streamworks dashboard # publicar HTML
streamworks archive   # snapshot diário
```

---

## Pipeline principal (`streamworks`)

### `update`

Atualiza a biblioteca sem validar. Fluxo: fetch → merge → normalize → profiles → dashboard.

```bash
streamworks update [--workers N] [--timeout N] [--progress-every N] [--limit N]
```

| Flag               | Padrão | Descrição                         |
| ------------------ | ------ | --------------------------------- |
| `--workers`        | `56`   | Threads de download paralelo      |
| `--timeout`        | `45`   | Timeout HTTP em segundos          |
| `--progress-every` | `25`   | Log a cada N fontes               |
| `--limit`          | `0`    | Processar só N fontes (0 = todas) |

```bash
streamworks update --workers 24 --timeout 60 --limit 200
```

---

### `validate`

Testa cada URL da biblioteca atual. Usa cache SQLite (TTL 7 dias por padrão),
preflight HTTP rápido e host-prefilter para reduzir tempo em hosts massivamente ruins.

```bash
streamworks validate [--input <path>] [--timeout N] [--workers N] [--limit N] [--progress-every N] [--no-cache] [--preset fast|turbo|max|moderate|thorough|overnight|tor]
```

| Flag               | Padrão                             | Descrição                                                              |
| ------------------ | ---------------------------------- | ---------------------------------------------------------------------- |
| `--input`          | `playlists/current/normalized.m3u` | Playlist de entrada                                                    |
| `--timeout`        | `15`                               | Timeout por stream (segundos)                                          |
| `--workers`        | `56`                               | Threads de validação paralela                                          |
| `--limit`          | `0`                                | Validar só N streams (0 = todos)                                       |
| `--progress-every` | `50`                               | Log a cada N streams                                                   |
| `--no-cache`       | `false`                            | Ignora e descarta o cache de validação                                 |
| `--preset`         | —                                  | Aplica preset de workers/timeout e sobrescreve `--workers`/`--timeout` |

Presets de validação:

| Preset      | Workers | Timeout | Uso                                              |
| ----------- | ------- | ------- | ------------------------------------------------ |
| `fast`      | `64`    | `5s`    | Amostra rápida em rede boa                       |
| `turbo`     | `96`    | `4s`    | Melhor custo/benefício para listas muito grandes |
| `max`       | `128`   | `4s`    | Máxima velocidade para hardware e rede fortes    |
| `moderate`  | `32`    | `15s`   | Padrão equilibrado                               |
| `thorough`  | `16`    | `30s`   | Mais tolerante com streams lentos                |
| `overnight` | `8`     | `60s`   | Rodadas longas e conservadoras                   |
| `tor`       | `8`     | `30s`   | Otimizado para proxy SOCKS/Tor                   |

> **Tor/SOCKS.** Com um proxy SOCKS ativo (`ALL_PROXY=socks5h://...`), o preflight
> HTTP é auto-elevado para 20s (a menos que `IPTV_HTTP_PREFLIGHT_TIMEOUT` esteja
> definido) e um aviso é emitido. Use `--preset tor` para timeouts/workers
> coerentes com a latência da rede Tor. Exemplo:
>
> ```bash
> ALL_PROXY=socks5h://127.0.0.1:9050 streamworks validate --preset tor
> ```

Saídas geradas:

- `playlists/current/functional.m3u` — streams aprovados, ranqueados por fonte
- `playlists/current/qos_best.m3u` — melhor stream por canal/`tvg-id` segundo QoS
- `data/reports/<data>/validation.json` — resultados detalhados (inclui `cache_hits` e resumo `qos`)
- `data/reports/<data>/qos.json` — score por stream, tiers (`excellent/good/marginal/poor`), latência e recomendações
- `data/reports/<data>/ranking.csv` — ranking de fontes por taxa de sucesso
- `data/reports/<data>/report.html` — relatório visual da validação


QoS é best-effort: falha de leitura histórica ou geração do relatório não quebra a validação.
O score combina disponibilidade histórica (14 dias), latência observada e confiabilidade do host na rodada atual.

```bash
streamworks validate --workers 12 --timeout 10
streamworks validate --no-cache --timeout 15 --workers 8
streamworks validate --preset thorough
streamworks validate --input playlists/current/master.m3u --limit 500
```

---

### `vod`

Valida filmes e séries separados por `normalize`, sem atrasar ou colocar hosts
em quarentena no pipeline de canais lineares. Por padrão usa preflight HTTP com
range e cache compartilhado; FFmpeg é opcional porque arquivos MP4/MKV podem
ser grandes e multiplicariam o tempo da rodada.

```bash
streamworks vod [--input <path>] [--timeout N] [--workers N] [--limit N] [--progress-every N] [--no-cache] [--active-probe]
```

Entradas e saídas:

- `playlists/current/vod-normalized.m3u`: candidatos separados pelo `normalize`;
- `playlists/current/vod.m3u`: filmes e episódios aprovados;
- `playlists/current/vod.db`: catálogo SQLite consumido pelo Hub;
- `playlists/vod-current.json`: ponteiro atômico da geração VOD ativa;
- `playlists/vod-snapshots/<run_id>/`: par imutável `vod.m3u` + `vod.db` com hashes;
- `data/vod-reports/<data>/validation.json`: métricas da rodada;
- `data/vod-validated/<data>/vod.m3u` e `vod.db`: artefatos datados;
- `playlists/archive/<data>/vod.m3u`: cópia operacional.

Atributos `iptv-content-kind="vod"` e `iptv-vod-kind="movie|series|recording"` ficam no
M3U para a futura integração do Hub/Electron. O grupo de origem permanece em
`iptv-group-raw`.

```bash
streamworks normalize
streamworks vod
streamworks vod --limit 1000                 # amostra sem FFmpeg
streamworks vod --active-probe --limit 100   # auditoria profunda
```

A publicação é independente e transacional: o ponteiro só muda quando playlist
e banco passam pela geração completa. Falha VOD preserva tanto a geração VOD
anterior quanto todos os artefatos lineares.

A concorrência por host usa `IPTV_VOD_HTTP_MAX_PER_HOST` (padrão `24`). A
validação VOD nunca executa autoquarentena, evitando efeitos colaterais sobre
canais do mesmo provedor.

### `vod-enrich`

```bash
streamworks vod-enrich [--budget N] [--kind movie|series|all] [--workers N] [--refresh]
```

Busca no TMDB a ficha de filmes e séries da geração VOD ativa (pôster e
backdrop HD, sinopse, elenco, duração, classificação indicativa, notas e
temporadas) e grava em `data/cache/vod_metadata.db`, fora do snapshot. Com
`OMDB_API_KEY`, anexa as notas IMDb, Rotten Tomatoes e Metacritic.

- `--budget` (padrão `3000`): títulos novos por execução e por tipo; `0`
  processa todos. Desde 2026-12-11 (AUD-25) filmes e séries têm orçamentos
  separados: antes os filmes consumiam o orçamento inteiro. Para valores
  diferentes por tipo, `IPTV_VOD_ENRICH_BUDGET_MOVIE` e
  `IPTV_VOD_ENRICH_BUDGET_SERIES`.
- A fila segue o número de itens do título no catálogo (cópias do filme,
  episódios da série), do maior para o menor.
- Depois das fichas, busca o nome dos episódios que nenhuma fonte escreveu:
  uma chamada por série traz até 20 temporadas em pt-BR, e outra em en-US só
  se faltar nome. Vale o orçamento de séries, com teto de 500 séries e 120
  segundos por execução; o resto fica para a seguinte, com as séries nunca
  consultadas na frente. A temporada completa vale 180 dias; a que tem
  episódio sem nome, 7. `--budget 0` tira os dois tetos.
- `--kind` (padrão `all`): restringe a filmes ou séries.
- `--workers` (padrão `8`): requisições paralelas ao TMDB.
- `--refresh`: ignora o cache fresco (found vale 180 dias, miss 7 dias desde
  2026-12-11; eram 30).
- A busca olha os 10 primeiros resultados do TMDB, compara sem acento,
  pontuação e conectivo ("Lei e Ordem" casa com "Lei & Ordem") e, se a
  busca pt-BR falhar, tenta a grafia com "&" e depois a busca en-US (AUD-27).
- Título que a busca não resolve ainda pode casar por outra prova: o
  dicionário revisado, o id do IMDb no `tvg-id`, a capa do TMDB que a fonte
  traz ou o título cortado num separador com o ano exato. A ordem e os limites
  estão em [Visão geral](../architecture/overview.md#ficha-dos-títulos-do-vod).
- Minisséries verticais (`Dramas Curtos`), karaokê, clipes, cinejornais e
  conteúdo adulto não são consultados e mantêm a capa da fonte. O resumo os
  conta em `aside`, e as verticais também em `vertical`.
- O estado `latest-vod-enrich.json` traz em `catalog` o total de títulos do
  catálogo com ficha, sem ficha e fora da busca. Os números de `found` e `miss`
  são só os da execução.

Sem `TMDB_API_TOKEN`, sai com código 2. O `streamworks vod` roda o mesmo
enriquecimento com budget depois de publicar, e no Telegram `/enrich` o
enfileira na fila do `pipeline-runner`.

### `vod-omdb-refresh`

```bash
streamworks vod-omdb-refresh [--limit N]
```

Busca só a nota do OMDb das fichas que ficaram com `omdb_pending` quando a
cota grátis (1.000/dia) acabou, sem refazer a busca no TMDB. O daily o roda no
fim, com `--limit 900` (`STREAMWORKS_OMDB_DAILY_LIMIT`). Até 2026-12-11 a
ficha pendente vencia em 1 dia e repetia a busca TMDB inteira. Sem
`OMDB_API_KEY`, não faz nada.

### `vod-recheck`

```bash
streamworks vod-recheck [--titles N] [--timeout N] [--workers N] [--max-per-host N]
```

Testa as fontes dos filmes mais votados no TMDB, as reproduções que falharam e
o que já vinha falhando. Quem falha em dois dias diferentes some do Cinema até
abrir de novo. A conta de painel que cai inteira cede a vez às fontes vivas já
no primeiro dia. O daily o roda no fim, com 1.000 filmes
(`STREAMWORKS_VOD_RECHECK_TITLES`; 0 desliga) e teto de 20 minutos
(`STREAMWORKS_VOD_RECHECK_TIMEOUT`, em segundos). Detalhes em
[vod-streaming.md](../operations/vod-streaming.md).

---

### `full-validation`

Validação completa com lock de processo (evita rodadas simultâneas) e log dedicado em `logs/`.

```bash
streamworks full-validation [--workers N] [--timeout N] [--input <path>] [--progress-every N] [--limit N] [--no-cache] [--preset fast|turbo|max|moderate|thorough|overnight|tor] [--lock-dir <path>] [--pre-normalize|--no-pre-normalize]
```

| Flag                 | Padrão                             | Descrição                                                              |
| -------------------- | ---------------------------------- | ---------------------------------------------------------------------- |
| `--workers`          | `16`                               | Threads de validação                                                   |
| `--timeout`          | `15`                               | Timeout por stream                                                     |
| `--input`            | `playlists/current/normalized.m3u` | Playlist de entrada                                                    |
| `--progress-every`   | `50`                               | Frequência de log                                                      |
| `--limit`            | `0`                                | Validar só N streams (0 = todos)                                       |
| `--no-cache`         | `false`                            | Ignora e descarta o cache de validação                                 |
| `--preset`           | —                                  | Aplica preset de workers/timeout e sobrescreve `--workers`/`--timeout` |
| `--lock-dir`         | `/tmp/iptv-full-validation.lock`   | Diretório de lock para evitar concorrência entre rodadas               |
| `--pre-normalize`    | ligado                             | Executa `merge` + `normalize` antes de `validate`                      |
| `--no-pre-normalize` | desligado                          | Usa diretamente o `--input` sem atualizar a normalização               |

Sequência interna (padrão): merge → normalize → validate → profiles → dashboard → archive.
Log gravado em `logs/full-validation-YYYYMMDD-HHMMSS.log`.

Quando `--pre-normalize` está ligado e não existe `data/raw/<hoje>`, o comando usa automaticamente o snapshot `data/raw/` mais recente que tenha arquivos `.m3u`.

```bash
streamworks full-validation --workers 12 --timeout 15
streamworks full-validation --preset max
streamworks full-validation --preset max --lock-dir /tmp/iptv-full-validation-test.lock
```

---

### `daily`

Rotina completa. Sequência: discover → fetch → merge → normalize → validate → profiles → dashboard → archive → snapshot atômico. Em caso de erro antes da publicação, o ponteiro e as playlists previamente publicadas são preservados.

```bash
streamworks daily
```

Consulte [Catálogo e snapshots](../operations/catalog.md) para validar o
`run_id`, recuperar uma falha e operar a janela de cutover.

---

### `fetch`

Baixa apenas as fontes (diretas + descobertas). Saída em `data/raw/<data>/`.

```bash
streamworks fetch [--workers N] [--timeout N] [--progress-every N] [--limit N]
```

| Flag               | Padrão | Descrição           |
| ------------------ | ------ | ------------------- |
| `--workers`        | `56`   | Threads de download |
| `--timeout`        | `45`   | Timeout por fonte   |
| `--progress-every` | `25`   | Log a cada N fontes |
| `--limit`          | `0`    | Baixar só N fontes  |

---

### `merge`

Une todos os arquivos brutos de `data/raw/<data>/` em `playlists/current/master.m3u`.

```bash
streamworks merge [--input-dir <path>]
```

---

### `normalize`

Aplica filtros regex, deduplicação por URL e enriquecimento de metadados.

```bash
streamworks normalize [--input <path>]
```

Saída: `playlists/current/normalized.m3u`

---

### `profiles`

Gera recortes temáticos a partir de `config/profiles.json`.

```bash
streamworks profiles
```

Saída: `playlists/current/profiles/*.m3u`

---

### `channel-index`

Monta o índice único de canais do run publicado (`data/channel_index.db`):
todas as URLs com categoria, país, qualidade, formato, saúde e
classificação. O Hub passa a responder o catálogo a partir dele. Detalhes em
`docs/operations/catalog.md`, "Índice único de canais".

```bash
streamworks channel-index
streamworks channel-index --refresh-reference
```

---

### `playlist-pais` / `playlist-brasil`

Gera a playlist completa de um país a partir do snapshot ativo, organizada
por seção (Abertos, Esportes, Notícias...), e o funil do país em
`data/reports/<data>/country-funnel-xx.json`. `playlist-brasil` é o atalho
para `--pais BR`. Critérios e ordem em `docs/operations/catalog.md`,
"Playlist por país".

```bash
streamworks playlist-brasil
streamworks playlist-pais --pais AR
streamworks playlist-pais --playlist functional.m3u --output brasil.m3u --refresh-reference
```

Saída: `playlists/current/brasil-completa.m3u` (Brasil) ou `pais-xx.m3u`, e
as contagens por seção e o resumo do funil em JSON.

---

### `stats`

Mostra métricas consolidadas em JSON (fontes, entradas, validados, perfis, etc.).

```bash
streamworks stats
```

---

### `dashboard`

Gera o dashboard HTML em `data/dashboard/index.html` e atualiza `latest.json`.

```bash
streamworks dashboard [--open]
```

`--open` abre no navegador após gerar.

---

### `archive`

Copia as saídas atuais para `playlists/archive/<data>/`.

```bash
streamworks archive
```

---

### `discover`

Crawla os seeds configurados em `config/discovery_seeds.txt` e descobre novas URLs M3U.

```bash
streamworks discover [--max-links N] [--workers N]
```

| Flag           | Padrão | Descrição                               |
| -------------- | ------ | --------------------------------------- |
| `--max-links`  | `500`  | Máximo de links a extrair por seed      |
| `--workers`    | `8`    | Threads de crawl paralelo               |

Saída em `data/discovered/<data>/discovered_sources.txt`. O cache de páginas dura `IPTV_DISCOVER_CACHE_TTL` segundos (padrão 86400).

> `--profile <FILE>` salva um dump `cProfile` para debug de performance.
> Disponível só via `python3 src/iptv_pipeline.py discover --profile <FILE>`
> (não exposto pelo wrapper `streamworks`).

### `discover-fast`

Gera um M3U de canais **FAST** (free ad-supported TV) direto da API pública do
provedor, sem depender de repos de terceiros. Escreve na mesma árvore que o
`fetch` produz (`data/raw/<data>/fast-pluto/`), então o `merge` seguinte já
inclui os canais.

```bash
streamworks discover-fast [--provider pluto] [--limit N]
```

| Flag         | Padrão  | Descrição                              |
| ------------ | ------- | -------------------------------------- |
| `--provider` | `pluto` | Provedor FAST (atualmente só Pluto TV) |
| `--limit`    | `0`     | Máximo de canais (0 = todos)           |

A região é inferida pelo IP de saída — combine com `ALL_PROXY`/Tor para gerar a
lista de outro país. As URLs HLS são montadas com os `stitcherParams` da sessão.
Origem com erro ou sem canal na região termina com erro e mantém o arquivo do dia.
O cliente é o mesmo do provedor "Pluto TV" do Hub (`src/fast_pluto.py`).
Exemplo de fluxo diário: `streamworks discover-fast && streamworks merge && streamworks validate`.

---

### `search`

Busca entradas por texto em qualquer campo (título, URL, fonte, grupo).

```bash
streamworks search <query> [--input <path>] [--limit N]
```

| Flag        | Padrão           | Descrição                                     |
| ----------- | ---------------- | --------------------------------------------- |
| `--input`   | `normalized.m3u` | Playlist de entrada (padrão: current/normalized.m3u) |
| `--limit`   | `50`             | Máximo de resultados retornados               |

```bash
streamworks search globo --limit 20
streamworks search "tv cultura" --input playlists/current/functional.m3u
```

Saída em JSON com campos `source_group`, `source`, `title`, `url`, `display`.

---

### `parse`

Imprime as entradas da playlist em TSV (`group`, `source`, `title`, `url`) para uso com `fzf` ou outros filtros.

```bash
streamworks parse [--input <path>]
```

| Flag      | Padrão           | Descrição            |
| --------- | ---------------- | -------------------- |
| `--input` | `normalized.m3u` | Playlist de entrada  |

```bash
# Selecionar canal interativamente com fzf e abrir no mpv
streamworks parse | fzf | awk '{print $4}' | xargs -I{} streamworks play {}
```

---

### `compress-old`

Comprime diretórios antigos de `data/reports/` e `playlists/archive/` em `tar.gz`.

```bash
streamworks compress-old [--min-age-days N] [--dry-run]
```

| Flag             | Padrão  | Descrição                                         |
| ---------------- | ------- | ------------------------------------------------- |
| `--min-age-days` | `7`     | Idade mínima do diretório antes de comprimir      |
| `--dry-run`      | `false` | Mostra candidatos e economia estimada sem remover |

Use `--dry-run` antes de uma compressão real:

```bash
streamworks compress-old --min-age-days 30 --dry-run
streamworks compress-old --min-age-days 30
```

---

### `cloud-sync-export` / `cloud-sync-import` / `cloud-sync-push`

Sincroniza estado portátil entre máquinas: arquivos de `config/`, playlists atuais (`master.m3u`, `normalized.m3u`, `functional.m3u`, `qos_best.m3u`, perfis) e dashboard (`latest.json`, HTML/CSS/JS).

```bash
streamworks cloud-sync-export [--output-dir DIR]
streamworks cloud-sync-import BUNDLE.zip [--dry-run]
streamworks cloud-sync-push remote:iptv [--bundle BUNDLE.zip] [--dry-run]
```

| Comando             | Descrição                                                                 |
| ------------------- | ------------------------------------------------------------------------- |
| `cloud-sync-export` | Gera `data/sync/iptv-cloud-sync-<timestamp>.zip` com `sync-manifest.json` |
| `cloud-sync-import` | Restaura apenas caminhos permitidos; bloqueia path traversal/Zip Slip     |
| `cloud-sync-push`   | Envia bundle existente ou recém-criado para destino `rclone copy`         |

Exemplos:

```bash
streamworks cloud-sync-export
streamworks cloud-sync-import data/sync/iptv-cloud-sync-20260528-120000.zip --dry-run
streamworks cloud-sync-push gdrive:iptv --dry-run
streamworks cloud-sync-push s3:meu-bucket/iptv --bundle data/sync/iptv-cloud-sync-20260528-120000.zip
```

---

## Cache de validação

O cache fica em `data/validation_cache.db` (SQLite, WAL, thread-safe). TTL configurável via `IPTV_CACHE_TTL` (padrão: `604800` s = 7 dias).

TTLs separados por resultado:

- `IPTV_CACHE_TTL_VALID` — TTL para sucessos (padrão: 7 dias)
- `IPTV_CACHE_TTL_INVALID` — TTL para falhas (padrão: 1 dia)

### `cache-stats`

Mostra estatísticas do cache SQLite: total de entradas, válidas e inválidas.

```bash
streamworks cache-stats
# {"total": 305829, "valid": 49228, "invalid": 256601}
```

### `cache-purge`

Remove entradas expiradas do cache (com base no TTL configurado).

```bash
streamworks cache-purge
# {"removed": 1234}
```

Para ignorar o cache completamente em uma validação:

```bash
streamworks validate --no-cache
streamworks full-validation --no-cache
```

---

## Relatórios de validação

### `report-html`

Gera ou abre o relatório visual de uma validação existente em `data/reports/<data>/report.html`.

```bash
streamworks report-html [--date YYYY-MM-DD] [--open]
```

| Flag     | Padrão  | Descrição                           |
| -------- | ------- | ----------------------------------- |
| `--date` | hoje    | Data do relatório a regenerar/abrir |
| `--open` | `false` | Abre o relatório no navegador       |

### `compare`

Compara dois `validation.json` históricos e grava um JSON de diff no diretório da data mais recente.

```bash
streamworks compare --date-a YYYY-MM-DD --date-b YYYY-MM-DD
```

Saída: `data/reports/<data-mais-recente>/compare_<date-a>_vs_<date-b>.json`

### `quarantine-check`

Lê o `ranking.csv` de uma validação e sugere (ou aplica) quarentena de fontes
ativas com taxa de sucesso muito baixa, comentando-as em `config/sources.txt`
com uma nota datada.

```bash
streamworks quarantine-check [--date YYYY-MM-DD] [--min-success-pct N] [--min-total N] [--apply]
```

| Flag                | Padrão | Descrição                                                |
| -------------------- | ------ | --------------------------------------------------------- |
| `--date`              | hoje   | Data da validação a analisar                              |
| `--min-success-pct`   | `5.0`  | Taxa de sucesso abaixo da qual a fonte é sugerida          |
| `--min-total`         | `20`   | Volume mínimo de streams testados para considerar a fonte |
| `--apply`             | `false`| Sem essa flag, só lista as sugestões (dry-run)             |

Sem `--apply`, retorna JSON com as fontes candidatas sem modificar nada.
Com `--apply`, comenta as linhas correspondentes em `config/sources.txt`.

#### Modo `--revive` (inverso)

Re-sonda as fontes **já em quarentena** (comentadas) baixando uma amostra real de
streams e descomenta as que voltaram a funcionar. Automatiza o ciclo manual de
recuperar fontes que revivem no upstream.

```bash
streamworks quarantine-check --revive [--min-success-pct 25] [--sample-size 12] [--max-viable-entries 50000] [--apply]
```

| Flag                   | Padrão  | Descrição                                                          |
| ----------------------- | ------- | ------------------------------------------------------------------ |
| `--revive`              | `false` | Ativa o modo inverso                                               |
| `--min-success-pct`     | `25.0`  | Taxa mínima na amostra para reativar (default do revive)           |
| `--sample-size`         | `12`    | Quantos streams testar por fonte                                   |
| `--max-viable-entries`  | `50000` | Fontes maiores que isso seguem inviáveis (0 = sem limite)          |
| `--apply`               | `false` | Sem a flag, só lista candidatas; com ela, descomenta em sources.txt |

O probe baixa só a **cabeça** da playlist (5 MB via Range HTTP,
`IPTV_REVIVAL_PROBE_MAX_BYTES`). Fontes cujo download é truncado nesse teto são
tratadas como grandes demais e **não** reativadas automaticamente — a menos que
o fetch diário também esteja capado (ver `IPTV_FETCH_MAX_BYTES`).

### `source-reliability`

Lê o catálogo e resume, por fonte, a série histórica dos últimos runs: uptime,
volatilidade e tendência. Serve de insumo para decidir quarentena com base em
comportamento ao longo do tempo, e não em um único dia ruim.

```bash
streamworks source-reliability [--runs 10] [--min-total 20]
```

| Flag          | Padrão | Descrição                                                     |
| ------------- | ------ | ------------------------------------------------------------- |
| `--runs`      | `10`   | Tamanho da janela de runs analisada                            |
| `--min-total` | `20`   | Ignora runs em que a fonte teve menos variantes que este valor |

A janela padrão é a mesma que `catalog-prune` preserva; encurtar a retenção do
catálogo abaixo de `--runs` cega este relatório.

### `source-triage`

E3/R8: decisão sanitizada por fonte — `fix`, `quarantine`, `review` ou
`keep` — a partir do `validation.json` e do `fetch.json` do dia e do
`catalog.db`. Grava `data/reports/<data>/source_triage.json` sem URL, query
nem token.

| Flag | Padrão | Descrição |
| --- | --- | --- |
| `--date` | hoje | Data do relatório lido |
| `--limit` | `10` | Quantas piores fontes listar em `worst` |
| `--no-write` | desligado | Não grava `source_triage.json` |
| `--summary` | desligado | Imprime o resumo de texto em vez do JSON |
| `--apply` | desligado | Quarentena por TTL das descobertas com decisão `quarantine` |

Regras (constantes em `src/iptv_source_triage.py`):

- `fix`: fonte do `sources.txt` com fetch falho (DNS, timeout, 4xx, 5xx,
  espelho expirado). Descoberta com fetch falho vira `quarantine` em vigor,
  porque o backoff de discovery (D14) já adia novas tentativas.
- `quarantine`: ao menos 20 testes frescos, menos de 10% válidos e **nenhum**
  válido exclusivo (stream válido que só essa fonte entregou no run).
- `review`: taxa abaixo de 10% com válidos exclusivos, ou estabilidade de 7
  dias 15 pp abaixo da de 30 dias.
- `keep`: o resto.

`projected_quarantine` mostra testes e segundos de probe poupados por run e
os válidos exclusivos que se perderiam. Fontes descobertas não têm linha no
`sources.txt`; a quarentena delas fica em `data/discovered_quarantine.json`,
chaveada pelo SHA-256 da URL, com prazo de 14 dias que dobra a cada
reincidência (máximo 112). Na expiração a fonte volta ao fetch e é medida de
novo. O source-health de sexta roda esta triagem com `--apply`.

### `source-policy`

PIPE-06: ordem, frequência e quarentena por custo por válido, em **modo
sombra**: só relata, nada muda no fetch nem na validação. Lê o `source_ranking`
do `validation.json` do dia e os válidos do run no `catalog.db` (fonte, canal
e host) e grava `data/reports/<data>/source_policy.json`, sem URL, query nem
token. O source-health de sexta roda o relatório e manda o resumo no Telegram.

| Flag | Padrão | Descrição |
| --- | --- | --- |
| `--date` | hoje | Data do relatório lido |
| `--limit` | `10` | Quantas fontes listar no resumo |
| `--no-write` | desligado | Não grava `source_policy.json` |
| `--summary` | desligado | Imprime o resumo de texto em vez do JSON |

Regras (constantes em `src/iptv_source_policy.py`, repetidas em
`thresholds` no relatório). Canal exclusivo é canal com válido no run que só
chega por aquela fonte:

- `daily`: toda fonte com canal exclusivo, e o resto que não cai abaixo;
- `quarantine`: sem canal exclusivo e, com ao menos 20 testes frescos, menos
  de 10% válidos ou mais de 120 s de probe por válido;
- `weekly`: sem canal exclusivo e mais de 30 s por válido ou estabilidade de
  30 dias abaixo de 50%;
- ordem proposta: do menor custo por válido ao maior.

O relatório traz o antes e o depois por fonte (`after`: testes e segundos de
probe por dia) e por host (`hosts`: válidos antes e por dia depois), a
cobertura de canais (`coverage.preserved` só é falso se algum canal deixasse
de ter fonte), as mudanças em relação ao último relatório
(`changes_since_previous`) e a lista `review`: fontes protegidas por canal
exclusivo que gastam mais de 600 s de probe por canal exclusivo, para decisão
humana.

No run publicado `48dc5477` (2026-12-10): 1.228 fontes diárias, 22 semanais e
1 em quarentena; o probe diário cairia de 244.200 s para 243.114 s e os
110.540 canais seriam preservados. O custo se concentra em fontes com canal
exclusivo (uma só gasta 46% do probe e entrega 1.438 canais exclusivos), por
isso a economia sem perder canal é pequena; `review` aponta duas fontes caras
por canal exclusivo.

### `hosts-block`

Sugere (ou aplica) bloqueio de hosts que pararam de responder. No modo padrão
pega hosts que zeraram na janela; com `--collapse` pega hosts que despencaram
sem zerar, gravando um TTL para reavaliação.

O canal pulado pelo circuito aberto conta só para o tamanho do host. Para dar
um host como morto é preciso falha testada em cada run da janela, em pelo
menos 10 canais distintos, e nenhum canal válido.

```bash
streamworks hosts-block [--runs 3] [--min-streams 100] [--apply]
streamworks hosts-block --collapse [--floor 50] [--drop-pct 90] [--ttl-days 14] [--apply]
streamworks hosts-block --host exemplo.tld --apply
```

| Flag             | Padrão  | Descrição                                                     |
| ---------------- | ------- | ------------------------------------------------------------- |
| `--runs`         | `3`     | Janela de runs do catálogo                                    |
| `--min-streams`  | `100`   | Tamanho mínimo do host, contando o que o circuito aberto pulou |
| `--collapse`     | `false` | Pega hosts que colapsaram (não zeraram) em runs consecutivos  |
| `--floor`        | `50`    | Teto absoluto de streams ok por run no modo `--collapse`      |
| `--drop-pct`     | `90`    | Queda mínima frente ao pico no modo `--collapse`              |
| `--ttl-days`     | `14`    | Dias até reavaliar o auto-bloqueio de colapso                 |
| `--host`         | —       | Bloqueia exatamente este host, ignorando a sugestão automática |
| `--apply`        | `false` | Anexa a `config/blocked_hosts.txt`; sem a flag é dry-run       |

Na máquina de cálculo este comando roda diariamente às 20:00 pelo timer
`streamworks-job@host-block`, que chama `tools/ci/host_block_remote.sh`.

### `hosts-concentration`

Mostra como os streams se concentram por host e quais hosts caíram em relação
ao próprio pico. Diagnóstico de leitura apenas — não altera configuração.

```bash
streamworks hosts-concentration [--min-streams N] [--drop-pct N]
```

### `catalog-prune`

Remove do catálogo runs antigos e o histórico de validações/fetches associado,
mantendo o banco em tamanho operável. Depois remove as variantes e os streams
que ficaram sem origem, validação, resolução ou logo em qualquer run mantido;
uma URL que volta depois da janela é registrada de novo, com ids novos.

```bash
streamworks catalog-prune                 # dry-run: apenas conta o que sairia
streamworks catalog-prune --apply
```

| Flag              | Padrão | Descrição                                                        |
| ----------------- | ------ | ---------------------------------------------------------------- |
| `--keep-runs`     | `10`   | Runs preservados — é a janela que `source-reliability` lê        |
| `--history-runs`  | `60`   | Runs preservados em validações e fetches                         |
| `--apply`         | `false`| Executa a remoção; sem a flag apenas conta                       |

A janela longa de validações guarda só runs de canais. A validação de um run
VOD segue `--keep-runs`: as séries de confiabilidade descartam esses runs, e
eles seguravam milhões de variantes que o merge carrega na memória.

---

## Release e canário

### `release-canary`

Promove uma release em estágios, observando a trilha de eventos entre eles e
comparando o resultado com os SLOs de `config/slo.json`. Só avança enquanto
todos os SLOs seguem verdes.

```bash
streamworks release-canary                                   # estágios 5, 15 e 30 min
streamworks release-canary --stages 5,10 --min-events 10
streamworks release-canary --auto-rollback --save canario.json
```

| Flag             | Padrão    | Descrição                                                        |
| ---------------- | --------- | ---------------------------------------------------------------- |
| `--stages`       | `5,15,30` | Minutos acumulados de observação por estágio                     |
| `--min-events`   | `20`      | Amostra mínima por estágio; abaixo disso o canário não promove   |
| `--auto-rollback`| `false`   | Reaponta `current.json` para o snapshot anterior ao pausar        |
| `--slo-file`     | `config/slo.json` | Arquivo de SLOs alternativo                              |
| `--events-file`  | trilha do dia | Trilha JSONL específica                                      |
| `--save`         | —         | Grava o resultado JSON neste caminho                             |

Sem amostra suficiente ele **pausa** em vez de promover às cegas: silêncio na
trilha não é sinal de saúde. Ao violar um SLO, pausa, grava o motivo e sai com
código 2 — com `--auto-rollback` o ponteiro volta antes da saída.

O rollback do snapshot servido e o downgrade dos clientes estão em
[Catálogo e snapshots](../operations/catalog.md).

---

## StreamWorks e dashboard web

### `control-room`

Sobe o servidor HTTP local do StreamWorks em `http://127.0.0.1:8472/`.

```bash
streamworks control-room [--host HOST] [--port N] [--no-open]
```

| Flag        | Padrão      | Descrição           |
| ----------- | ----------- | ------------------- |
| `--host`    | `127.0.0.1` | Interface de escuta |
| `--port`    | `8472`      | Porta TCP           |
| `--no-open` | `false`     | Não abre o browser  |

Endpoints operacionais:

| Endpoint         | Método | Ação                                                |
| ---------------- | ------ | --------------------------------------------------- |
| `/api/status`    | `GET`  | Estado do job em background e últimas linhas de log |
| `/api/update`    | `POST` | Dispara `streamworks update`                             |
| `/api/fetch`     | `POST` | Dispara `streamworks fetch`                              |
| `/api/merge`     | `POST` | Dispara `streamworks merge`                              |
| `/api/normalize` | `POST` | Dispara `streamworks normalize`                          |
| `/api/profiles`  | `POST` | Dispara `streamworks profiles`                           |
| `/api/archive`   | `POST` | Dispara `streamworks archive`                            |
| `/api/dashboard` | `POST` | Dispara `streamworks dashboard`                          |
| `/api/validate-vod` | `POST` | Dispara `streamworks vod` (Cinema)                     |
| `/api/cancel`    | `POST` | Solicita cancelamento do job atual via SIGINT       |

Só um job de pipeline roda por vez; se houver operação em curso, o endpoint retorna `{"ok": false, "message": "Outra operação já está em andamento"}`.

O servidor que só recebe a publicação de outra máquina recusa essas etapas e `/api/validate` com `{"ok": false, "message": ...}`: o resultado sumiria na publicação seguinte.

---

## Snapshots do dashboard

### `dashboard-snapshot`

Captura um snapshot imutável do estado atual do dashboard (HTML, JS, CSS, latest.json).

```bash
streamworks dashboard-snapshot [--label "texto"]
```

| Flag      | Padrão | Descrição                              |
| --------- | ------ | -------------------------------------- |
| `--label` | `""`   | Rótulo legível para identificar o snap |

Snapshots ficam em `data/dashboard/snapshots/<timestamp>[-label]/`.

### `dashboard-snapshots`

Lista todos os snapshots capturados com metadados (timestamp, label, métricas).

```bash
streamworks dashboard-snapshots
```

### `dashboard-compare`

Gera um HTML comparador side-by-side entre dois snapshots com diff de `latest.json`.

```bash
streamworks dashboard-compare [--left SLUG] [--right SLUG] [--open]
```

| Flag      | Padrão           | Descrição                                 |
| --------- | ---------------- | ----------------------------------------- |
| `--left`  | penúltimo snap   | Slug do snapshot da esquerda (anterior)   |
| `--right` | último snap      | Slug do snapshot da direita (atual)       |
| `--open`  | `false`          | Abre o comparador no navegador            |

Saída em `data/dashboard/comparisons/compare-<left>-vs-<right>.html`.

---

## Playback e integração

### `play`

Abre uma URL diretamente em um player externo.

```bash
streamworks play <url> [mpv|vlc|ffplay] ["Título"]
```

```bash
streamworks play https://host.tv/stream.m3u8 mpv "TV Cultura"
```

---

## Integração com Kodi

### `kodi-status`

Diagnóstico completo: binário do Kodi, pvr.iptvsimple, inputstreams, settings.xml e playlist padrão.

```bash
streamworks kodi-status
```

### `kodi-addon`

Regravar a configuração M3U/EPG do pvr.iptvsimple sem reinstalar o add-on.

```bash
streamworks kodi-addon [--list PATH] [--url URL] [--remote] [--epg URL] [--control-room-url URL]
```

| Flag                 | Padrão                          | Descrição                                             |
| -------------------- | ------------------------------- | ----------------------------------------------------- |
| `--list`             | `playlists/current/functional.m3u` | Caminho local da playlist                          |
| `--url`              | `""`                            | URL remota `http/https/smb/nfs/upnp` (sobrescreve `--list`) |
| `--remote`           | `false`                         | Aponta Kodi para playlist via StreamWorks HTTP       |
| `--epg`              | `""`                            | URL do guia EPG                                       |
| `--control-room-url` | `http://127.0.0.1:8472/`       | URL do StreamWorks HTTP (só com `--remote`)               |

### `kodi-install-addon`

Instala `pvr.iptvsimple` compilado no perfil local do Kodi (`~/.kodi/addons/pvr.iptvsimple`). Faz backup automático da versão anterior.

```bash
streamworks kodi-install-addon [--source DIR] [--list PATH] [--url URL] [--remote] [--epg URL]
```

| Flag       | Padrão                                                         | Descrição                         |
| ---------- | -------------------------------------------------------------- | --------------------------------- |
| `--source` | `~/git-clones/xbmc/addons-omega/pvr.iptvsimple` (`STREAMWORKS_KODI_BUILD_ROOT`) | Dir compilado com `addon.xml`     |

### `kodi-install-inputstreams`

Instala `inputstream.ffmpegdirect`, `inputstream.adaptive` e `inputstream.rtmp` compilados.

```bash
streamworks kodi-install-inputstreams [--source-root DIR]
```

### `kodi-setup`

Configura o pvr.iptvsimple e tenta abrir o Kodi.

```bash
streamworks kodi-setup [--list PATH] [--url URL] [--remote] [--epg URL] [--control-room-url URL]
```

```bash
# modo local
streamworks kodi-addon --list playlists/current/functional.m3u

# modo remoto NAS
streamworks kodi-addon --url smb://nas.local/media/iptv/functional.m3u

# modo remoto via StreamWorks HTTP (Kodi em outra máquina da rede)
streamworks kodi-setup --remote --control-room-url http://192.168.1.10:8472/
```

Ver [Kodi](../integrations/kodi.md) para detalhes de compilação e recuperação.

---

## Outros comandos

Comandos de operação detalhados no documento da área. `streamworks <comando>
--help` lista as flags.

| Comando | O que faz | Detalhes |
| --- | --- | --- |
| `publish-held --run-id RUN [--no-post-publish]` | Publica um run que o daily segurou pela trava de queda (AUD-52) e roda o pós-publicação | [Catálogo](../operations/catalog.md) |
| `snapshot-rollback [--run-id RUN] [--apply]` | Reaponta `current.json` para um snapshot publicado anterior, conferindo os hashes do manifesto; sem `--apply` é dry-run | [Catálogo](../operations/catalog.md) |
| `snapshots-prune [--keep 10] [--apply]` | Remove snapshots antigos, preservando os apontados por ponteiros | [Catálogo](../operations/catalog.md) |
| `catalog-advance --run-id RUN` | Avança o ponteiro `active` para um run publicado (export, compare, promote e activate) | [Catálogo](../operations/catalog.md) |
| `catalog-active-status` | Confere o ponteiro e as evidências do modo `active` | [Catálogo](../operations/catalog.md) |
| `catalog-backfill-structure --run-id RUN` | Completa os detalhes v3 de um run a partir do raw local | [Catálogo](../operations/catalog.md) |
| `catalog-backfill-legacy-structure --run-id RUN` | Recupera metadados estruturais de snapshot anterior ao v3; não use no daily | [Catálogo](../operations/catalog.md) |
| `vault [stats\|retest\|seed\|unretire]` | Cofre de streams: estados, reteste antecipado por host ou fonte, reconstrução a partir do `catalog.db` e reativação de fonte | [Catálogo](../operations/catalog.md) |
| `hosts-block-ttl [--days 30] [--apply]` | Dá prazo e motivo aos bloqueios de host que não têm (AUD-23) | [Stack Docker](../operations/docker-local.md) |
| `hosts-block-canary [--sample 5]` | Testa uma amostra de cada host bloqueado com o validador completo (AUD-23) | [Stack Docker](../operations/docker-local.md) |
| `epgs` | Valida todas as fontes XMLTV de `config/epgs.txt` | [Configuração](configuration.md) |
| `device-token create\|list\|revoke` | Credencial por aparelho, com escopo `catalog`, `preferences` ou `addons` | [Autenticação do catálogo](../catalog-auth-v2.md) |
| `diagnostics-report [--days 1] [--strict]` | Diagnóstico ponta a ponta contra os SLOs; `--strict` sai com código 2 quando não está saudável | [Observabilidade](../operations/observability.md) |
| `report-series [--name daily.json] [--days 10]` | Série diária de um relatório (quente ou `.tar.gz`), com as lacunas | — |

---

## Automação (systemd e cron)

### systemd --user

```bash
streamworks install-systemd-user [--calendar EXPR] [--command CMD] [--dry-run]
streamworks status-systemd-user
streamworks remove-systemd-user
```

| Flag         | Padrão              | Descrição                  |
| ------------ | ------------------- | -------------------------- |
| `--calendar` | `*-*-* 05,17:00:00` | Expressão systemd calendar |
| `--command`  | `daily`             | Comando a executar         |
| `--dry-run`  | `false`             | Mostra o que seria gravado |

```bash
streamworks install-systemd-user --calendar '*-*-* 05:00:00' --command daily
```

### cron

```bash
streamworks install-cron [--schedule EXPR] [--command CMD] [--replace-existing] [--dry-run]
streamworks status-cron
streamworks remove-cron
```

| Flag                 | Padrão      | Descrição                   |
| -------------------- | ----------- | --------------------------- |
| `--schedule`         | `0 5 * * *` | Expressão cron              |
| `--command`          | `daily`     | Comando a executar          |
| `--replace-existing` | `false`     | Substitui entrada existente |
| `--dry-run`          | `false`     | Mostra o que seria gravado  |

```bash
streamworks install-cron --schedule '0 5 * * *' --command daily --replace-existing
```

Comandos permitidos para automação: `daily`, `update`, `validate`, `vod`, `full-validation`, `fetch`, `merge`, `normalize`, `profiles`, `dashboard`.

---

## Camada de baixo nível: `src/iptv_pipeline.py`

Use para trabalho granular ou depuração etapa a etapa.

```bash
python3 src/iptv_pipeline.py discover --max-links 500 --workers 8
python3 src/iptv_pipeline.py discover --profile discover_profile.prof
python3 src/iptv_pipeline.py fetch --workers 16 --timeout 45
python3 src/iptv_pipeline.py merge
python3 src/iptv_pipeline.py normalize
python3 src/iptv_pipeline.py validate --preset moderate
python3 src/iptv_pipeline.py stats
python3 src/iptv_pipeline.py dashboard
python3 src/iptv_pipeline.py compare --date-a 2026-05-01 --date-b 2026-05-02
python3 src/iptv_pipeline.py archive
python3 src/iptv_pipeline.py daily --preset overnight --no-discover
python3 src/iptv_pipeline.py catalog-stats
python3 src/iptv_pipeline.py catalog-verify
python3 src/iptv_pipeline.py runs --limit 20
python3 src/iptv_pipeline.py catalog-compact --apply
python3 src/iptv_pipeline.py catalog-cutover-status --required-runs 7
python3 src/iptv_pipeline.py catalog-export --run-id RUN_ID
python3 src/iptv_pipeline.py catalog-compare --run-id RUN_ID
python3 src/iptv_pipeline.py catalog-promote --run-id RUN_ID --required-runs 7
python3 src/iptv_pipeline.py catalog-activate --run-id RUN_ID --required-runs 7
python3 src/iptv_pipeline.py catalog-rollback
python3 src/iptv_pipeline.py logos
python3 src/iptv_pipeline.py search --query "globo" --limit 20
python3 src/iptv_pipeline.py parse  # TSV para uso com fzf
```

---

## Regra prática

| Situação                        | Comando                                                  |
| ------------------------------- | -------------------------------------------------------- |
| Operação normal                 | `streamworks update` ou `streamworks daily`                        |
| Testar streams rapidamente      | `streamworks validate --limit 200`                            |
| Forçar re-teste ignorando cache | `streamworks validate --no-cache`                             |
| Depurar etapa específica        | `python3 src/iptv_pipeline.py <etapa>`                   |
| Comparar antes/depois           | `streamworks dashboard-snapshot` + `streamworks dashboard-compare` |
| Interface visual                | `streamworks desktop`                                             |

---
