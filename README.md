<p align="center">
  <img src="assets/streamworks.png" width="132" alt="Streamworks logo">
</p>

<h1 align="center">Streamworks</h1>

<p align="center">
  <strong>Cockpit local para descoberta, validação, playback e publicação de playlists IPTV.</strong>
</p>

<p align="center">
  <a href="#início-rápido">Início rápido</a> ·
  <a href="#comandos-essenciais">Comandos</a> ·
  <a href="#identidade-visual">Identidade visual</a> ·
  <a href="#documentação">Documentação</a>
</p>

<p align="center">
  <img alt="Python" src="https://img.shields.io/badge/Python-3.11%2B-7c3aed?style=flat-square">
  <img alt="Electron" src="https://img.shields.io/badge/Electron-React-a78bfa?style=flat-square">
  <img alt="Local first" src="https://img.shields.io/badge/local--first-operations-34d399?style=flat-square">
  <img alt="License" src="https://img.shields.io/badge/license-MIT-111126?style=flat-square">
</p>

Streamworks é um workspace local para descobrir, baixar, consolidar, validar,
organizar e consumir playlists M3U com visibilidade operacional. O projeto junta
pipeline Python, GUI Tk, app desktop Electron/React, dashboard web local,
integração Kodi, automação e relatórios de qualidade em uma única base.

O foco é operação prática: saber de onde cada stream veio, quais links ainda
funcionam, quais fontes pioraram, quais canais têm melhor QoS e quais saídas
estão prontas para consumo.

```text
┌──────────────────────────── Streamworks ────────────────────────────┐
│  descobrir fontes  ->  validar sinal  ->  escolher melhor stream     │
│  publicar perfis   ->  operar dashboard -> reproduzir no app/Kodi    │
└──────────────────────────────────────────────────────────────────────┘
```

## Fluxo Principal

```text
seeds/fontes -> fetch -> merge -> normalize -> validate -> profiles -> dashboard -> archive
```

1. `discover` encontra novas fontes M3U a partir de seeds controlados.
2. `fetch` baixa fontes diretas e descobertas para `data/raw/<data>/`.
3. `merge` consolida a biblioteca em `playlists/current/master.m3u`.
4. `normalize` remove ruído, bloqueia hosts, deduplica URLs e preserva metadados.
5. `validate` testa streams com cache, preflight HTTP, rate limit por host e score QoS.
6. `profiles` gera recortes temáticos em `playlists/current/profiles/`.
7. `dashboard` publica o painel local e métricas em `data/dashboard/`.
8. `archive` guarda snapshots históricos das saídas prontas.

## Superfícies De Uso

| Superfície | Comando | Uso principal |
| --- | --- | --- |
| App desktop | `./iptv-app` | Experiência Electron/React para navegar, buscar e reproduzir canais |
| GUI operacional | `./iptv-gui` | Operar pipeline, logs, presets, automação e edição de config |
| CLI | `./iptv <comando>` | Rotinas rápidas, automação e debug granular |
| CLI nomeada | `./streamworks <comando>` | Alias local com o nome público do projeto |
| Web local | `./iptv control-room` | Dashboard/API em `http://127.0.0.1:8472/` |
| Python instalado | `streamworks` | Entry point criado por `pip install -e .` |

`./iptv` continua existindo como launcher curto e compatível com o histórico do
workspace; o nome público do projeto é Streamworks.

## Início Rápido

```bash
cd /home/bitter/iptv

# App desktop moderno
./iptv-app

# GUI operacional clássica
./iptv-gui

# Hub para escolher GUI, app desktop ou servidor web
./iptv-launcher

# Atualizar biblioteca sem validação pesada
./iptv update

# Validar streams e gerar functional.m3u + qos_best.m3u
./iptv validate

# Rotina diária completa
./iptv daily
```

Para instalar os entry points Python no ambiente atual:

```bash
pip install -e .
streamworks --help
iptv-workspace --help  # alias compatível
iptv-launcher --list   # execute no checkout ou defina STREAMWORKS_ROOT
```

Dependências opcionais de desenvolvimento ficam em `requirements-dev.txt` e no
`app/package.json`.

## Saídas Importantes

| Caminho | Descrição |
| --- | --- |
| `playlists/current/master.m3u` | Biblioteca consolidada bruta |
| `playlists/current/normalized.m3u` | Biblioteca limpa, filtrada e deduplicada |
| `playlists/current/functional.m3u` | Streams aprovados na validação |
| `playlists/current/qos_best.m3u` | Melhor stream por canal segundo QoS |
| `playlists/current/profiles/*.m3u` | Recortes temáticos configuráveis |
| `data/reports/<data>/validation.json` | Resultado detalhado da validação |
| `data/reports/<data>/qos.json` | Latência, tier e score por stream |
| `data/reports/<data>/ranking.csv` | Ranking de fontes por taxa de sucesso |
| `data/dashboard/index.html` | Dashboard publicado localmente |
| `data/dashboard/latest.json` | Métricas lidas pela GUI, app e web UI |

`data/`, `logs/`, `playlists/`, `app/out/`, `*.tsbuildinfo`, caches Python e
`ruvector.db` são artefatos locais e não fazem parte da fonte versionada.

## Comandos Essenciais

| Comando | O que faz |
| --- | --- |
| `./iptv update` | `fetch -> merge -> normalize -> profiles -> dashboard` |
| `./iptv validate --preset fast` | Validação rápida com cache e QoS |
| `./iptv full-validation --preset overnight` | Validação completa com lock, log e archive |
| `./iptv search globo --limit 20` | Busca canais nas playlists atuais |
| `./iptv report-html --open` | Gera/abre relatório visual da última validação |
| `./iptv compare --date-a A --date-b B` | Compara validações históricas |
| `./iptv dashboard-snapshot --label antes` | Captura snapshot do dashboard |
| `./iptv cloud-sync-export` | Cria bundle ZIP portátil de config + saídas |
| `./iptv kodi-setup` | Configura playlist/EPG no Kodi e tenta abrir o app |

Presets de validação disponíveis: `fast`, `turbo`, `max`, `moderate`,
`thorough`, `overnight` e `tor` (otimizado para proxy SOCKS/Tor).

## Configuração

| Arquivo | Função |
| --- | --- |
| `config/sources.txt` | Fontes diretas de M3U |
| `config/discovery_seeds.txt` | Seeds para descoberta automática |
| `config/source_allowlist.txt` | Domínios permitidos durante crawl |
| `config/blocked_hosts.txt` | Hosts bloqueados no normalize |
| `config/filters.txt` | Regex de rejeição |
| `config/epgs.txt` | Guias XMLTV/EPG usados no cabeçalho das playlists |
| `config/profiles.json` | Perfis temáticos gerados em `profiles/` |
| `config/gui_settings.json` | Preferências, presets e proxy da GUI |

Autenticação suportada:

- Basic Auth embutido na URL, como `http://user:senha@host/lista.m3u`.
- Bearer por host via `IPTV_BEARER_<HOST>`, por exemplo
  `IPTV_BEARER_SERVIDOR_TV`.

Variáveis de maior impacto:

| Variável | Uso |
| --- | --- |
| `IPTV_FETCH_WORKERS`, `IPTV_FETCH_TIMEOUT` | Concorrência e timeout de download |
| `IPTV_WORKERS`, `IPTV_TIMEOUT` | Concorrência e timeout de validação |
| `IPTV_CACHE_TTL`, `IPTV_CACHE_TTL_VALID`, `IPTV_CACHE_TTL_INVALID` | TTL do cache SQLite |
| `IPTV_HOST_CONCURRENCY`, `IPTV_HOST_DELAY_MS` | Limite por host |
| `IPTV_HTTP_PREFLIGHT`, `IPTV_HOST_PREFILTER` | Aceleração e descarte de hosts ruins |
| `HTTP_PROXY`, `HTTPS_PROXY`, `NO_PROXY` | Proxy para subprocessos pesados |
| `IPTV_NO_NOTIFY=1` | Desativa notificações desktop |

Veja [docs/CONFIGURATION.md](docs/CONFIGURATION.md) para formatos e exemplos.

## App, GUI E Dashboard

O app Electron é a experiência visual principal: navegação por categorias,
busca, favoritos, histórico, player HLS/MPEG-TS, painéis de status/debug/config e
filtro por marca/canal agrupado. O app inicia o backend local em `127.0.0.1:8472`
e usa a API do servidor Python.

O pacote AppImage inclui um template do backend e cria um workspace gravável no
diretório de dados do aplicativo na primeira execução. Atualizações renovam o
código e o renderer; fontes e preferências locais permanecem nesse workspace.

O player embutido usa uma cadeia de fallbacks para aproximar o comportamento do
`mpv` em fontes live instáveis: HLS via `hls.js`, MPEG-TS via `mpegts.js`, relay
HLS→TS e, em último caso, transcode local com `ffmpeg` para corrigir áudio MP2
incompatível com Chromium/MSE. Veja [docs/PLAYBACK.md](docs/PLAYBACK.md) para a
arquitetura completa e os comandos de diagnóstico.

A GUI Tk é a mesa operacional para rodar tarefas pesadas, acompanhar logs,
editar arquivos de configuração, alternar proxy/VPN/Tor, instalar automação e
gerenciar snapshots. Ela usa os mesmos comandos da CLI.

O dashboard web é gerado a partir de `src/webui/` e publicado em
`data/dashboard/`. Edite os templates em `src/webui/index.html`,
`src/webui/styles.css` e `src/webui/app.js`; depois rode `./iptv dashboard`.

## Identidade Visual

Streamworks usa uma identidade dark, técnica e cinematográfica: base quase
preta, violeta como assinatura principal, emerald para sinais saudáveis e
geometria inspirada em roteamento de streams. A marca deve parecer uma mesa de
operação de mídia, não um painel SaaS genérico.

<p align="center">
  <img src="assets/streamworks.png" width="96" alt="Streamworks app icon">
</p>

| Elemento | Valor | Uso |
| --- | --- | --- |
| Base | `#07070D` | Canvas principal, app e dashboard |
| Surface | `#111126` | Painéis, cards e áreas elevadas |
| Violet | `#7C3AED` | Ação principal, foco, assinatura de marca |
| Soft violet | `#A78BFA` | Estados ativos, links e realces leves |
| Emerald | `#34D399` | Online, saudável, stream ativo |
| Rose | `#FB7185` | Falhas, riscos e alertas críticos |

O símbolo combina trilhas de sinal, roteamento e um núcleo de playback. Ele foi
desenhado para continuar legível em tamanhos pequenos, incluindo titlebar,
launcher desktop e sidebar do app.

Assets oficiais:

- `assets/streamworks.png` — master canônico em alta resolução, sem estrela
- `assets/streamworks-tray.svg` — símbolo compacto para a bandeja do desktop
- `assets/icons/hicolor/` — variantes Freedesktop para launchers Linux
- `tools/generate_brand_assets.sh` — gera os derivados de PWA, Apple, favicon,
  tray e hicolor a partir do master

O launcher desktop é `streamworks.desktop` e usa `Icon=streamworks`.
Para instalar no menu local:

```bash
./iptv-launcher --desktop-entry > ~/.local/share/applications/streamworks.desktop
for size in 16 32 48 64 128 256 512; do
  install -Dm644 "assets/icons/hicolor/${size}x${size}/apps/streamworks.png" \
    "$HOME/.local/share/icons/hicolor/${size}x${size}/apps/streamworks.png"
done
gtk-update-icon-cache ~/.local/share/icons/hicolor 2>/dev/null || true
```

## Estrutura Do Repositório

```text
config/                       configuração editável
src/                          pipeline Python, GUI Tk, servidor e web UI
app/                          app Electron/React
assets/                       ícones oficiais Streamworks
  Streamworks Design System/  tokens, guidelines e previews visuais
docs/                         documentação operacional
tests/                        testes Python
tools/                        utilitários auxiliares
```

## Documentação

| Documento | Conteúdo |
| --- | --- |
| [docs/COMMANDS.md](docs/COMMANDS.md) | Referência completa de comandos e flags |
| [docs/CONFIGURATION.md](docs/CONFIGURATION.md) | Arquivos de config e variáveis de ambiente |
| [docs/GUI.md](docs/GUI.md) | GUI, atalhos, automação, snapshots e launcher |
| [docs/KODI.md](docs/KODI.md) | Integração Kodi/IPTV Simple Client |
| [docs/IOS_ACCESS.md](docs/IOS_ACCESS.md) | Acesso via iPad/iPhone (PWA no Safari), sem macOS |
| [docs/PLAYBACK.md](docs/PLAYBACK.md) | Arquitetura do player Electron, protocolo `iptv://`, HLS/MPEG-TS e fallbacks com ffmpeg |
| [docs/PROJECT_MAP.md](docs/PROJECT_MAP.md) | Mapa técnico de módulos e artefatos |
| [Streamworks Design System](assets/Streamworks%20Design%20System/README.md) | Identidade visual, tokens e regras de UI |
| [TODO.md](TODO.md) | Backlog priorizado |
| [DONE.md](DONE.md) | Histórico de entregas |

## Validação De Mudanças

```bash
pytest -q
npm --prefix app run test
./iptv --help
```

Para mudanças visuais no app, rode também:

```bash
npm --prefix app run build
./iptv-app --dev
```
