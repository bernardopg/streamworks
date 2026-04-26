# Project Map

## Visão geral

Este repositório é um workspace local de IPTV dividido em quatro áreas:

1. configuração (`config/`)
2. código-fonte (`src/`)
3. artefatos gerados (`data/`, `playlists/`, `logs/`)
4. documentação (`README.md`, `docs/`, `docs/legacy/`)

## Diretórios importantes

### `config/`
Arquivos de entrada e parâmetros do pipeline.

- `sources.txt` — fontes diretas para fetch
- `discovery_seeds.txt` — seeds para descoberta controlada
- `source_allowlist.txt` — domínios/rotas autorizados no discover/crawl
- `filters.txt` — regex que removem lixo/placeholders
- `epgs.txt` — guias XMLTV/EPG adicionados ao cabeçalho das playlists
- `profiles.json` — definição dos perfis temáticos
- `gui_settings.json` — parâmetros persistidos pela GUI

### `src/`
Código Python e assets do dashboard.

- `iptv_pipeline.py` — pipeline bruto: discover, fetch, merge, normalize, validate, profiles, dashboard, archive
- `iptv_ops.py` — camada operacional/CLI `./iptv`
- `iptv_gui.py` — interface desktop Tk
- `control_room_server.py` — servidor HTTP local do control room
- `webui/` — template HTML/CSS/JS do dashboard/control room

### `assets/`
Assets visuais do app.

- `iptv-control-room.png` — ícone principal usado pela janela Tk e pelo launcher desktop
- `iptv-control-room.svg` — versão vetorial do ícone

### `data/`
Artefatos intermediários e relatórios.

- `raw/<data>/` — downloads brutos
- `merged/<data>/` — bibliotecas consolidadas intermediárias
- `normalized/<data>/` — bibliotecas limpas
- `validated/<data>/` — bibliotecas aprovadas
- `reports/<data>/` — relatórios JSON/TSV/CSV
- `dashboard/` — `index.html`, `styles.css`, `app.js`, `latest.json`
- `dashboard/snapshots/` — snapshots internos do dashboard
- `dashboard/comparisons/` — comparadores visuais entre snapshots

### `playlists/`
Saída pronta para consumo.

- `current/master.m3u`
- `current/normalized.m3u`
- `current/functional.m3u`
- `current/profiles/*.m3u`
- `archive/<data>/...`

### `logs/`
Logs de rotinas mais pesadas.

Exemplo importante:
- `logs/full-validation-YYYYMMDD-HHMMSS.log`

## Entradas executáveis

- `./iptv` — frontend CLI principal
- `./iptv-gui` — frontend gráfico principal
- `iptv-control-room.desktop` — launcher desktop apontando para a GUI com ícone dedicado

## Relação entre os componentes

### CLI

`./iptv`
-> importa `src/iptv_ops.py`
-> chama funções do `src/iptv_pipeline.py`

### GUI

`./iptv-gui`
-> importa `src/iptv_gui.py`
-> dispara comandos do `src/iptv_ops.py`
-> lê métricas de `data/dashboard/latest.json`
-> pode iniciar `src/control_room_server.py`
-> configura automação visual para systemd/cron
-> usa presets calibrados para o hardware detectado

### Dashboard web

`src/iptv_pipeline.py::render_dashboard()`
-> usa `src/webui/`
-> gera `data/dashboard/index.html`
-> atualiza `data/dashboard/latest.json`

## Arquivos-chave para manutenção

Se quiser entender rapidamente o projeto, leia nesta ordem:

1. `README.md`
2. `docs/COMMANDS.md`
3. `docs/CONFIGURATION.md`
4. `src/iptv_ops.py`
5. `src/iptv_pipeline.py`
6. `src/iptv_gui.py`
7. `src/control_room_server.py`
