# IPTV Workspace

Workspace local para descobrir, baixar, unificar, validar, recortar e publicar playlists M3U com operação previsível e rastreável.

## O que este projeto faz

```
seeds/fontes → fetch → merge → normalize → validate → profiles → dashboard → archive
```

1. Descobrir novas playlists públicas a partir de seeds controlados
2. Baixar fontes declaradas em `config/`
3. Consolidar tudo em uma biblioteca mestre
4. Normalizar e filtrar entradas inválidas
5. Validar streams (cache de 7 dias — runs subsequentes 50-70% mais rápidos)
6. Gerar perfis temáticos prontos para consumo
7. Publicar dashboard local e arquivar resultado diário

## Início rápido

```bash
cd /home/bitter/iptv

# GUI desktop (recomendado para uso diário)
./iptv-gui

# Atualizar biblioteca (fetch → merge → normalize → profiles → dashboard)
./iptv update

# Validar streams e gerar functional.m3u
./iptv validate

# Rotina diária completa
./iptv daily
```

## Modos de uso

### GUI desktop

```bash
./iptv-gui
```

Dispara qualquer rotina com um clique, acompanha logs em tempo real, mostra métricas do workspace, configura automação (systemd/cron), ajusta proxy/VPN/Tor, alterna tema claro/escuro e edita fontes, filtros e perfis no ambiente gráfico.

Atalhos: `Ctrl+,` (configurações) · `F5` (update) · `F6` (validate)

### CLI operacional

```bash
./iptv <comando> [opções]
./iptv --help
```

Ver [docs/COMMANDS.md](docs/COMMANDS.md) para referência completa de comandos.

## Estrutura de diretórios

```
config/          → fontes, EPGs, filtros, perfis, seeds, ajustes da GUI
src/             → pipeline, CLI, GUI desktop, servidor web, assets web
data/
  raw/<data>/    → downloads brutos
  merged/<data>/ → biblioteca consolidada intermediária
  normalized/    → biblioteca limpa
  validated/     → streams aprovados na validação
  reports/<data>/→ relatórios JSON/TSV/CSV
  dashboard/     → dashboard HTML publicado localmente
  validation_cache.db → cache SQLite de resultados de validação
playlists/
  current/       → saídas em uso (master, normalized, functional, profiles/)
  archive/<data>/→ snapshots históricos
logs/            → logs de validação completa e cron
```

## Saídas principais

| Arquivo                            | Descrição                              |
| ---------------------------------- | -------------------------------------- |
| `playlists/current/master.m3u`     | Biblioteca consolidada bruta           |
| `playlists/current/normalized.m3u` | Filtrada e normalizada                 |
| `playlists/current/functional.m3u` | Streams que passaram na validação      |
| `playlists/current/qos_best.m3u`   | Melhor stream por canal segundo QoS    |
| `playlists/current/profiles/*.m3u` | Recortes temáticos                     |
| `data/dashboard/index.html`        | Dashboard local                        |
| `data/dashboard/latest.json`       | Métricas em tempo real (lida pela GUI) |

## Features recentes

| Feature                          | Como usar                                                                                                                               |
| -------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------- |
| **Auth Basic/Bearer**            | `http://user:senha@host/lista.m3u` no `sources.txt`, ou `IPTV_BEARER_HOST=token`                                                        |
| **Cache de validação**           | Ativo por padrão (TTL 7 dias). `./iptv validate --no-cache` força re-teste                                                              |
| **Rate limiting por host**       | Padrão 48 conexões/host. Ajuste via `IPTV_HOST_CONCURRENCY`                                                                             |
| **Preflight + Host Prefilter**   | Probe rápido por URL e amostragem por host para pular provedores claramente offline                                                     |
| **Presets de validação**         | `./iptv validate --preset fast`, `turbo`, `max`, `moderate`, `thorough` ou `overnight`                                                  |
| **Relatórios HTML e comparação** | `./iptv report-html --open` e `./iptv compare --date-a ... --date-b ...`                                                                |
| **QoS por stream**                | `./iptv validate` mede latência, gera `data/reports/<data>/qos.json` e `playlists/current/qos_best.m3u`                                  |
| **Dashboard com gráficos**       | `./iptv dashboard` inclui histórico de sucesso e streams válidos quando há relatórios anteriores                                        |
| **REST local do Control Room**   | `GET /api/status` e `POST /api/update`, `/api/fetch`, `/api/merge`, `/api/normalize`, `/api/profiles`, `/api/archive`, `/api/dashboard`, `/api/cancel` |
| **Control Room móvel**           | Web UI responsivo com dock touch-first para busca, player e lista em smartphones |
| **Cloud sync portátil**          | `cloud-sync-export/import/push` replica config, playlists atuais e dashboard via ZIP/rclone |
| **Compressão histórica**         | `./iptv compress-old --min-age-days 7 --dry-run` revisa reports/archives antes de comprimir                                             |
| **Empacotamento local**          | `pip install -e .` expõe `iptv-workspace` e `iptv-gui` no ambiente Python atual                                                         |

## Documentação

| Documento                                      | Conteúdo                                         |
| ---------------------------------------------- | ------------------------------------------------ |
| [docs/COMMANDS.md](docs/COMMANDS.md)           | Referência completa de todos os comandos e flags |
| [docs/CONFIGURATION.md](docs/CONFIGURATION.md) | Arquivos de config e variáveis de ambiente       |
| [docs/GUI.md](docs/GUI.md)                     | Interface gráfica, atalhos, presets e automação  |
| [docs/KODI.md](docs/KODI.md)                   | Integração com Kodi e IPTV Simple Client         |
| [docs/PROJECT_MAP.md](docs/PROJECT_MAP.md)     | Mapa de arquivos e relação entre componentes     |
| [TODO.md](TODO.md)                             | Roadmap priorizado (P0–P4) com bugs e features   |

## Observações práticas

- `./iptv` é a superfície principal; `./iptv-gui` abre a interface desktop
- `src/iptv_pipeline.py` expõe comandos de baixo nível para trabalho granular
- O dashboard usa tokens `__NOME__` no template em `src/webui/` — edite lá, rode `./iptv dashboard`
- Tema visual: padrão Electron dark/neon/glassmorphism, com base `#07070d`, acento violeta `#a78bfa` e estados emerald/rose
- Para silenciar notificações desktop em automação/headless, use `IPTV_NO_NOTIFY=1`
- Artefatos gerados não ficam versionados: `app/out/` é recriado por `npm run build`, `*.tsbuildinfo` é cache do TypeScript e `ruvector.db` é cache binário local de indexação/análise, não dependência de runtime
- `iptv-control-room.desktop` permite instalar o launcher no menu do sistema
