# Referência De Comandos

## Visão geral

```
./iptv <comando> [opções]    ← interface principal (uso diário)
./iptv-gui                   ← interface gráfica
./iptv-app                   ← app desktop Streamworks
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
./iptv update
```

### Validação da biblioteca atual

```
[normalized.m3u] → validate (cache + rate limit) → functional.m3u + ranking.csv
```

```bash
./iptv validate
```

### Rotina diária completa

```
discover → fetch → merge → normalize → validate → profiles → dashboard → archive
```

```bash
./iptv daily
```

### Investigação etapa a etapa

```bash
./iptv fetch     # baixar fontes
./iptv merge     # consolidar
./iptv normalize # filtrar/limpar
./iptv validate  # testar streams
./iptv profiles  # gerar recortes
./iptv dashboard # publicar HTML
./iptv archive   # snapshot diário
```

---

## Pipeline principal (`./iptv`)

### `update`

Atualiza a biblioteca sem validar. Fluxo: fetch → merge → normalize → profiles → dashboard.

```bash
./iptv update [--workers N] [--timeout N] [--progress-every N] [--limit N]
```

| Flag               | Padrão | Descrição                         |
| ------------------ | ------ | --------------------------------- |
| `--workers`        | `32`   | Threads de download paralelo      |
| `--timeout`        | `45`   | Timeout HTTP em segundos          |
| `--progress-every` | `25`   | Log a cada N fontes               |
| `--limit`          | `0`    | Processar só N fontes (0 = todas) |

```bash
./iptv update --workers 24 --timeout 60 --limit 200
```

---

### `validate`

Testa cada URL da biblioteca atual. Usa cache SQLite (TTL 7 dias por padrão),
preflight HTTP rápido e host-prefilter para reduzir tempo em hosts massivamente ruins.

```bash
./iptv validate [--input <path>] [--timeout N] [--workers N] [--limit N] [--progress-every N] [--no-cache] [--preset fast|turbo|max|moderate|thorough|overnight|tor]
```

| Flag               | Padrão                             | Descrição                                                              |
| ------------------ | ---------------------------------- | ---------------------------------------------------------------------- |
| `--input`          | `playlists/current/normalized.m3u` | Playlist de entrada                                                    |
| `--timeout`        | `15`                               | Timeout por stream (segundos)                                          |
| `--workers`        | `32`                               | Threads de validação paralela                                          |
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
> ALL_PROXY=socks5h://127.0.0.1:9050 ./iptv validate --preset tor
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
./iptv validate --workers 12 --timeout 10
./iptv validate --no-cache --timeout 15 --workers 8
./iptv validate --preset thorough
./iptv validate --input playlists/current/master.m3u --limit 500
```

---

### `full-validation`

Validação completa com lock de processo (evita rodadas simultâneas) e log dedicado em `logs/`.

```bash
./iptv full-validation [--workers N] [--timeout N] [--input <path>] [--progress-every N] [--limit N] [--no-cache] [--preset fast|turbo|max|moderate|thorough|overnight|tor] [--lock-dir <path>] [--pre-normalize|--no-pre-normalize]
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
./iptv full-validation --workers 12 --timeout 15
./iptv full-validation --preset max
./iptv full-validation --preset max --lock-dir /tmp/iptv-full-validation-test.lock
```

---

### `daily`

Rotina completa. Sequência: discover → fetch → merge → normalize → validate → profiles → dashboard → archive.

```bash
./iptv daily
```

---

### `fetch`

Baixa apenas as fontes (diretas + descobertas). Saída em `data/raw/<data>/`.

```bash
./iptv fetch [--workers N] [--timeout N] [--progress-every N] [--limit N]
```

| Flag               | Padrão | Descrição           |
| ------------------ | ------ | ------------------- |
| `--workers`        | `32`   | Threads de download |
| `--timeout`        | `45`   | Timeout por fonte   |
| `--progress-every` | `25`   | Log a cada N fontes |
| `--limit`          | `0`    | Baixar só N fontes  |

---

### `merge`

Une todos os arquivos brutos de `data/raw/<data>/` em `playlists/current/master.m3u`.

```bash
./iptv merge [--input-dir <path>]
```

---

### `normalize`

Aplica filtros regex, deduplicação por URL e enriquecimento de metadados.

```bash
./iptv normalize [--input <path>]
```

Saída: `playlists/current/normalized.m3u`

---

### `profiles`

Gera recortes temáticos a partir de `config/profiles.json`.

```bash
./iptv profiles
```

Saída: `playlists/current/profiles/*.m3u`

---

### `stats`

Mostra métricas consolidadas em JSON (fontes, entradas, validados, perfis, etc.).

```bash
./iptv stats
```

---

### `dashboard`

Gera o dashboard HTML em `data/dashboard/index.html` e atualiza `latest.json`.

```bash
./iptv dashboard [--open]
```

`--open` abre no navegador após gerar.

---

### `archive`

Copia as saídas atuais para `playlists/archive/<data>/`.

```bash
./iptv archive
```

---

### `discover`

Crawla os seeds configurados em `config/discovery_seeds.txt` e descobre novas URLs M3U.

```bash
./iptv discover [--max-links N] [--workers N]
```

| Flag           | Padrão | Descrição                               |
| -------------- | ------ | --------------------------------------- |
| `--max-links`  | `500`  | Máximo de links a extrair por seed      |
| `--workers`    | `8`    | Threads de crawl paralelo               |

Saída em `data/discovered/<data>/discovered_sources.txt`. O cache de páginas dura `IPTV_DISCOVER_CACHE_TTL` segundos (padrão 86400).

> `--profile <FILE>` salva um dump `cProfile` para debug de performance.
> Disponível só via `python3 src/iptv_pipeline.py discover --profile <FILE>`
> (não exposto pelo wrapper `./iptv`).

### `discover-fast`

Gera um M3U de canais **FAST** (free ad-supported TV) direto da API pública do
provedor, sem depender de repos de terceiros. Escreve na mesma árvore que o
`fetch` produz (`data/raw/<data>/fast-pluto/`), então o `merge` seguinte já
inclui os canais.

```bash
./iptv discover-fast [--provider pluto] [--limit N]
```

| Flag         | Padrão  | Descrição                              |
| ------------ | ------- | -------------------------------------- |
| `--provider` | `pluto` | Provedor FAST (atualmente só Pluto TV) |
| `--limit`    | `0`     | Máximo de canais (0 = todos)           |

A região é inferida pelo IP de saída — combine com `ALL_PROXY`/Tor para gerar a
lista de outro país. As URLs HLS são montadas com os `stitcherParams` da sessão.
Exemplo de fluxo diário: `./iptv discover-fast && ./iptv merge && ./iptv validate`.

---

### `search`

Busca entradas por texto em qualquer campo (título, URL, fonte, grupo).

```bash
./iptv search <query> [--input <path>] [--limit N]
```

| Flag        | Padrão           | Descrição                                     |
| ----------- | ---------------- | --------------------------------------------- |
| `--input`   | `normalized.m3u` | Playlist de entrada (padrão: current/normalized.m3u) |
| `--limit`   | `50`             | Máximo de resultados retornados               |

```bash
./iptv search globo --limit 20
./iptv search "tv cultura" --input playlists/current/functional.m3u
```

Saída em JSON com campos `source_group`, `source`, `title`, `url`, `display`.

---

### `parse`

Imprime as entradas da playlist em TSV (`group`, `source`, `title`, `url`) para uso com `fzf` ou outros filtros.

```bash
./iptv parse [--input <path>]
```

| Flag      | Padrão           | Descrição            |
| --------- | ---------------- | -------------------- |
| `--input` | `normalized.m3u` | Playlist de entrada  |

```bash
# Selecionar canal interativamente com fzf e abrir no mpv
./iptv parse | fzf | awk '{print $4}' | xargs -I{} ./iptv play {}
```

---

### `compress-old`

Comprime diretórios antigos de `data/reports/` e `playlists/archive/` em `tar.gz`.

```bash
./iptv compress-old [--min-age-days N] [--dry-run]
```

| Flag             | Padrão  | Descrição                                         |
| ---------------- | ------- | ------------------------------------------------- |
| `--min-age-days` | `7`     | Idade mínima do diretório antes de comprimir      |
| `--dry-run`      | `false` | Mostra candidatos e economia estimada sem remover |

Use `--dry-run` antes de uma compressão real:

```bash
./iptv compress-old --min-age-days 30 --dry-run
./iptv compress-old --min-age-days 30
```

---

### `cloud-sync-export` / `cloud-sync-import` / `cloud-sync-push`

Sincroniza estado portátil entre máquinas: arquivos de `config/`, playlists atuais (`master.m3u`, `normalized.m3u`, `functional.m3u`, `qos_best.m3u`, perfis) e dashboard (`latest.json`, HTML/CSS/JS).

```bash
./iptv cloud-sync-export [--output-dir DIR]
./iptv cloud-sync-import BUNDLE.zip [--dry-run]
./iptv cloud-sync-push remote:iptv [--bundle BUNDLE.zip] [--dry-run]
```

| Comando             | Descrição                                                                 |
| ------------------- | ------------------------------------------------------------------------- |
| `cloud-sync-export` | Gera `data/sync/iptv-cloud-sync-<timestamp>.zip` com `sync-manifest.json` |
| `cloud-sync-import` | Restaura apenas caminhos permitidos; bloqueia path traversal/Zip Slip     |
| `cloud-sync-push`   | Envia bundle existente ou recém-criado para destino `rclone copy`         |

Exemplos:

```bash
./iptv cloud-sync-export
./iptv cloud-sync-import data/sync/iptv-cloud-sync-20260528-120000.zip --dry-run
./iptv cloud-sync-push gdrive:iptv --dry-run
./iptv cloud-sync-push s3:meu-bucket/iptv --bundle data/sync/iptv-cloud-sync-20260528-120000.zip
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
./iptv cache-stats
# {"total": 305829, "valid": 49228, "invalid": 256601}
```

### `cache-purge`

Remove entradas expiradas do cache (com base no TTL configurado).

```bash
./iptv cache-purge
# {"removed": 1234}
```

Para ignorar o cache completamente em uma validação:

```bash
./iptv validate --no-cache
./iptv full-validation --no-cache
```

---

## Relatórios de validação

### `report-html`

Gera ou abre o relatório visual de uma validação existente em `data/reports/<data>/report.html`.

```bash
./iptv report-html [--date YYYY-MM-DD] [--open]
```

| Flag     | Padrão  | Descrição                           |
| -------- | ------- | ----------------------------------- |
| `--date` | hoje    | Data do relatório a regenerar/abrir |
| `--open` | `false` | Abre o relatório no navegador       |

### `compare`

Compara dois `validation.json` históricos e grava um JSON de diff no diretório da data mais recente.

```bash
./iptv compare --date-a YYYY-MM-DD --date-b YYYY-MM-DD
```

Saída: `data/reports/<data-mais-recente>/compare_<date-a>_vs_<date-b>.json`

### `quarantine-check`

Lê o `ranking.csv` de uma validação e sugere (ou aplica) quarentena de fontes
ativas com taxa de sucesso muito baixa, comentando-as em `config/sources.txt`
com uma nota datada.

```bash
./iptv quarantine-check [--date YYYY-MM-DD] [--min-success-pct N] [--min-total N] [--apply]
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
./iptv quarantine-check --revive [--min-success-pct 25] [--sample-size 12] [--max-viable-entries 50000] [--apply]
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

---

## Streamworks e dashboard web

### `control-room`

Sobe o servidor HTTP local do Streamworks em `http://127.0.0.1:8472/`.

```bash
./iptv control-room [--host HOST] [--port N] [--no-open]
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
| `/api/update`    | `POST` | Dispara `./iptv update`                             |
| `/api/fetch`     | `POST` | Dispara `./iptv fetch`                              |
| `/api/merge`     | `POST` | Dispara `./iptv merge`                              |
| `/api/normalize` | `POST` | Dispara `./iptv normalize`                          |
| `/api/profiles`  | `POST` | Dispara `./iptv profiles`                           |
| `/api/archive`   | `POST` | Dispara `./iptv archive`                            |
| `/api/dashboard` | `POST` | Dispara `./iptv dashboard`                          |
| `/api/cancel`    | `POST` | Solicita cancelamento do job atual via SIGINT       |

Só um job de pipeline roda por vez; se houver operação em curso, o endpoint retorna `{"ok": false, "message": "Outra operação já está em andamento"}`.

---

## Snapshots do dashboard

### `dashboard-snapshot`

Captura um snapshot imutável do estado atual do dashboard (HTML, JS, CSS, latest.json).

```bash
./iptv dashboard-snapshot [--label "texto"]
```

| Flag      | Padrão | Descrição                              |
| --------- | ------ | -------------------------------------- |
| `--label` | `""`   | Rótulo legível para identificar o snap |

Snapshots ficam em `data/dashboard/snapshots/<timestamp>[-label]/`.

### `dashboard-snapshots`

Lista todos os snapshots capturados com metadados (timestamp, label, métricas).

```bash
./iptv dashboard-snapshots
```

### `dashboard-compare`

Gera um HTML comparador side-by-side entre dois snapshots com diff de `latest.json`.

```bash
./iptv dashboard-compare [--left SLUG] [--right SLUG] [--open]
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
./iptv play <url> [mpv|vlc|ffplay] ["Título"]
```

```bash
./iptv play https://host.tv/stream.m3u8 mpv "TV Cultura"
```

---

## Integração com Kodi

### `kodi-status`

Diagnóstico completo: binário do Kodi, pvr.iptvsimple, inputstreams, settings.xml e playlist padrão.

```bash
./iptv kodi-status
```

### `kodi-addon`

Regravar a configuração M3U/EPG do pvr.iptvsimple sem reinstalar o add-on.

```bash
./iptv kodi-addon [--list PATH] [--url URL] [--remote] [--epg URL] [--control-room-url URL]
```

| Flag                 | Padrão                          | Descrição                                             |
| -------------------- | ------------------------------- | ----------------------------------------------------- |
| `--list`             | `playlists/current/functional.m3u` | Caminho local da playlist                          |
| `--url`              | `""`                            | URL remota `http/https/smb/nfs/upnp` (sobrescreve `--list`) |
| `--remote`           | `false`                         | Aponta Kodi para playlist via Streamworks HTTP       |
| `--epg`              | `""`                            | URL do guia EPG                                       |
| `--control-room-url` | `http://127.0.0.1:8472/`       | URL do Streamworks HTTP (só com `--remote`)               |

### `kodi-install-addon`

Instala `pvr.iptvsimple` compilado no perfil local do Kodi (`~/.kodi/addons/pvr.iptvsimple`). Faz backup automático da versão anterior.

```bash
./iptv kodi-install-addon [--source DIR] [--list PATH] [--url URL] [--remote] [--epg URL]
```

| Flag       | Padrão                                                         | Descrição                         |
| ---------- | -------------------------------------------------------------- | --------------------------------- |
| `--source` | `/home/bitter/git-clones/xbmc/addons-omega/pvr.iptvsimple`    | Dir compilado com `addon.xml`     |

### `kodi-install-inputstreams`

Instala `inputstream.ffmpegdirect`, `inputstream.adaptive` e `inputstream.rtmp` compilados.

```bash
./iptv kodi-install-inputstreams [--source-root DIR]
```

### `kodi-setup`

Configura o pvr.iptvsimple e tenta abrir o Kodi.

```bash
./iptv kodi-setup [--list PATH] [--url URL] [--remote] [--epg URL] [--control-room-url URL]
```

```bash
# modo local
./iptv kodi-addon --list playlists/current/functional.m3u

# modo remoto NAS
./iptv kodi-addon --url smb://nas.local/media/iptv/functional.m3u

# modo remoto via Streamworks HTTP (Kodi em outra máquina da rede)
./iptv kodi-setup --remote --control-room-url http://192.168.1.10:8472/
```

Ver [KODI.md](KODI.md) para detalhes de compilação e recuperação.

---

## Automação (systemd e cron)

### systemd --user

```bash
./iptv install-systemd-user [--calendar EXPR] [--command CMD] [--dry-run]
./iptv status-systemd-user
./iptv remove-systemd-user
```

| Flag         | Padrão              | Descrição                  |
| ------------ | ------------------- | -------------------------- |
| `--calendar` | `*-*-* 05,17:00:00` | Expressão systemd calendar |
| `--command`  | `daily`             | Comando a executar         |
| `--dry-run`  | `false`             | Mostra o que seria gravado |

```bash
./iptv install-systemd-user --calendar '*-*-* 05:00:00' --command daily
```

### cron

```bash
./iptv install-cron [--schedule EXPR] [--command CMD] [--replace-existing] [--dry-run]
./iptv status-cron
./iptv remove-cron
```

| Flag                 | Padrão      | Descrição                   |
| -------------------- | ----------- | --------------------------- |
| `--schedule`         | `0 5 * * *` | Expressão cron              |
| `--command`          | `daily`     | Comando a executar          |
| `--replace-existing` | `false`     | Substitui entrada existente |
| `--dry-run`          | `false`     | Mostra o que seria gravado  |

```bash
./iptv install-cron --schedule '0 5 * * *' --command daily --replace-existing
```

Comandos permitidos para automação: `daily`, `update`, `validate`, `full-validation`, `fetch`, `merge`, `normalize`, `profiles`, `dashboard`.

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
python3 src/iptv_pipeline.py daily
python3 src/iptv_pipeline.py search --query "globo" --limit 20
python3 src/iptv_pipeline.py parse  # TSV para uso com fzf
```

---

## Regra prática

| Situação                        | Comando                                                  |
| ------------------------------- | -------------------------------------------------------- |
| Operação normal                 | `./iptv update` ou `./iptv daily`                        |
| Testar streams rapidamente      | `./iptv validate --limit 200`                            |
| Forçar re-teste ignorando cache | `./iptv validate --no-cache`                             |
| Depurar etapa específica        | `python3 src/iptv_pipeline.py <etapa>`                   |
| Comparar antes/depois           | `./iptv dashboard-snapshot` + `./iptv dashboard-compare` |
| Interface visual                | `./iptv-gui`                                             |

---

## Code Review (CodeRabbit)

Este repositório é local e não tem remoto. Para usar o CodeRabbit CLI:

```bash
# Configuração única (já feita, salva em .git/config)
git config coderabbit.baseBranch main

# Review do último commit
coderabbit review --agent -t all

# Review de um intervalo de commits
coderabbit review --from HEAD~3 --to HEAD

# Review de arquivo específico
coderabbit review src/iptv_pipeline.py
```

> **Nota:** Sem remoto, o CodeRabbit usa o branch local `main` como base de comparação.
