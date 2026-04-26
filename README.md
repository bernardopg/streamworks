# IPTV Workspace

Workspace local para descobrir, baixar, unificar, validar, recortar e publicar playlists M3U com uma operação previsível.

## O que este projeto faz

O fluxo principal do projeto é:

1. descobrir novas playlists públicas a partir de seeds controlados
2. baixar fontes declaradas em `config/`
3. consolidar tudo em uma biblioteca mestre
4. normalizar e filtrar entradas inválidas ou indesejadas
5. validar streams para gerar uma biblioteca funcional
6. gerar perfis temáticos prontos para consumo
7. publicar um dashboard/player local e arquivar o resultado diário

## Modos de uso

### 1. GUI desktop

Abra a interface gráfica:

```bash
cd /home/bitter/iptv
./iptv-gui
```

A GUI agora tem:
- barra de rolagem na coluna lateral para mostrar todas as ações
- card de `Full validation`
- presets de performance ajustados ao hardware detectado: `Econômico`, `Rápido`, `Balanceado`, `Agressivo`, `Laboratório` e `Overnight`
- janela de configurações gráficas para editar parâmetros e arquivos em `config/`
- import/export de bundle de configurações pela GUI
- aba gráfica de automação para systemd/cron com status real, preview, instalação e remoção
- aba de snapshots internos do dashboard com comparador visual
- atalhos: `Ctrl+,`, `F5` e `F6`
- ícone próprio do app em `assets/iptv-control-room.png`

### 2. CLI operacional

Comandos mais usados:

```bash
cd /home/bitter/iptv
./iptv update
./iptv validate
./iptv full-validation
./iptv dashboard --open
./iptv control-room --no-open
./iptv stats
./iptv daily
```

## Documentação organizada

- `docs/PROJECT_MAP.md` — mapa do projeto, diretórios e arquivos principais
- `docs/COMMANDS.md` — explicação de cada comando, com exemplos
- `docs/CONFIGURATION.md` — o que faz cada arquivo dentro de `config/`
- `docs/GUI.md` — como usar a GUI, a rolagem e a tela de configurações
- `docs/KODI.md` — instalação local do IPTV Simple Client e integração Kodi
- `docs/legacy/` — material antigo mantido apenas como referência histórica

## Estrutura principal

- `config/` — fontes, EPGs, filtros, perfis, allowlist, seeds e ajustes da GUI
- `src/` — pipeline, helpers operacionais, GUI desktop, servidor web e assets web
- `data/raw/<data>/` — downloads brutos por dia
- `data/merged/<data>/` — biblioteca intermediária consolidada
- `data/normalized/<data>/` — biblioteca limpa/normalizada
- `data/validated/<data>/` — biblioteca validada
- `data/reports/<data>/` — relatórios JSON/TSV/CSV do pipeline
- `data/dashboard/` — dashboard HTML publicado localmente
- `playlists/current/` — saídas atuais em uso
- `playlists/archive/<data>/` — snapshots históricos
- `logs/` — logs operacionais, incluindo full validation

## Fluxo recomendado

### Atualização rápida da biblioteca

```bash
./iptv update
```

Usa:
- fetch
- merge
- normalize
- profiles
- refresh do dashboard

### Validação rápida da biblioteca atual

```bash
./iptv validate
```

Usa a biblioteca atual, testa streams e gera:
- `playlists/current/functional.m3u`
- ranking por fonte em `data/reports/<data>/ranking.csv`
- relatório em `data/reports/<data>/validation.json`

### Validação completa com log dedicado

```bash
./iptv full-validation
```

Útil para rodadas mais pesadas e rastreáveis. Gera log em `logs/full-validation-*.log`.

### Rotina diária completa

```bash
./iptv daily
```

Executa:
- discover
- fetch
- merge
- normalize
- validate
- profiles
- dashboard
- archive

## Arquivos de saída mais importantes

- `playlists/current/master.m3u` — biblioteca consolidada
- `playlists/current/normalized.m3u` — biblioteca filtrada/normalizada
- `playlists/current/functional.m3u` — streams aprovados na validação
- `playlists/current/profiles/*.m3u` — recortes temáticos
- `data/dashboard/index.html` — dashboard local
- `data/dashboard/latest.json` — métricas consumidas pela GUI

## Observações práticas

- `./iptv` é a superfície principal para operação diária; `./iptv-gui` abre a interface desktop (ambos são scripts Python puros, sem `.sh` intermediário).
- `src/iptv_pipeline.py` expõe comandos de baixo nível para trabalho mais granular.
- a GUI consome e salva ajustes em `config/gui_settings.json`
- os arquivos em `config/` podem ser editados manualmente ou pela GUI
- o dashboard HTML é gerado em `data/dashboard/`, enquanto os assets-fonte vivem em `src/webui/` (`index.html` como template com tokens `__NOME__`, `styles.css` e `app.js`) — basta editar esses arquivos e rodar `./iptv dashboard` para ver a mudança
- tema visual do dashboard e da GUI compartilham a mesma paleta (`#0b0e14` base + accent amber `#ff9557`) para o produto parecer uma coisa só
- `iptv-control-room.desktop` permite instalar o launcher no menu do sistema (copie para `~/.local/share/applications/`)
