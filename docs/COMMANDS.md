# Commands Reference

## Camada principal: `./iptv`

A interface recomendada para uso diário é o binário local `./iptv`.

```bash
cd /home/bitter/iptv
./iptv --help
```

## Comandos operacionais

### `./iptv update`
Executa o fluxo curto de atualização da biblioteca.

O que faz:
- fetch das fontes
- merge das playlists baixadas
- normalize do catálogo
- geração de perfis
- refresh do dashboard

Parâmetros úteis:
- `--workers`
- `--timeout`
- `--progress-every`
- `--limit`

Exemplo:
```bash
./iptv update --workers 24 --timeout 60 --progress-every 50 --limit 200
```

### `./iptv validate`
Valida a biblioteca atual e gera a saída funcional.

O que produz:
- `playlists/current/functional.m3u`
- `data/reports/<data>/validation.json`
- `data/reports/<data>/ranking.csv`

Parâmetros úteis:
- `--input`
- `--timeout`
- `--workers`
- `--limit`
- `--progress-every`

Exemplo:
```bash
./iptv validate --timeout 10 --workers 8 --limit 500
```

### `./iptv full-validation`
Rodada de validação completa com lock e log dedicado.

Quando usar:
- testes mais pesados
- comparação entre ajustes
- troubleshooting com histórico em log

Parâmetros úteis:
- `--workers`
- `--timeout`
- `--input`
- `--progress-every`

Exemplo:
```bash
./iptv full-validation --workers 12 --timeout 12 --input playlists/current/normalized.m3u
```

### `./iptv daily`
Executa o fluxo diário completo.

Sequência:
- discover
- fetch
- merge
- normalize
- validate
- profiles
- dashboard
- archive

Exemplo:
```bash
./iptv daily
```

### `./iptv fetch`
Baixa apenas as fontes declaradas e descobertas.

Use quando quiser avaliar a etapa de ingestão isoladamente.

### `./iptv merge`
Une as playlists brutas em `playlists/current/master.m3u`.

### `./iptv normalize`
Aplica filtros, deduplicação e enriquecimento.

Saída padrão:
- `playlists/current/normalized.m3u`

### `./iptv profiles`
Gera playlists temáticas definidas em `config/profiles.json`.

Saída padrão:
- `playlists/current/profiles/*.m3u`

### `./iptv stats`
Mostra estatísticas consolidadas em JSON.

Útil para:
- scripts
- inspeção rápida
- conferência das métricas vistas na GUI

### `./iptv dashboard`
Gera o dashboard local.

Parâmetro útil:
- `--open` — abre no navegador depois de gerar

### `./iptv control-room`
Sobe o servidor HTTP local do control room.

Parâmetros úteis:
- `--host`
- `--port`
- `--no-open`

Exemplo:
```bash
./iptv control-room --host 127.0.0.1 --port 8472 --no-open
```

## Playback e integração externa

### `./iptv play <url> [player] [title]`
Abre uma URL diretamente em um player suportado.

Players suportados:
- `mpv`
- `vlc`
- `ffplay`

Exemplo:
```bash
./iptv play https://exemplo.com/stream.m3u8 mpv "Canal teste"
```

### `./iptv kodi-addon`
Escreve a configuração do addon IPTV Simple apontando para a playlist atual.

### `./iptv kodi-install-addon`
Instala no perfil local do Kodi o `pvr.iptvsimple` compilado em
`/home/bitter/git-clones/xbmc/addons-omega/pvr.iptvsimple`, regrava a configuração M3U/EPG
e marca o add-on como habilitado no banco local do Kodi.

### `./iptv kodi-install-inputstreams`
Instala no perfil local do Kodi os add-ons compilados `inputstream.ffmpegdirect`,
`inputstream.adaptive` e `inputstream.rtmp`, e marca os três como habilitados no
banco local do Kodi. O padrão usa `/home/bitter/git-clones/xbmc/addons-omega`,
compatível com o Kodi 21.3 instalado nesta máquina.

### `./iptv kodi-setup`
Configura o addon e tenta abrir o Kodi.

### `./iptv kodi-status`
Mostra diagnóstico do Kodi, do `pvr.iptvsimple`, playlist padrão e dependências
`inputstream.*`.

## Automação

### `./iptv install-systemd-user`
Cria service/timer de usuário para refresh periódico.

Parâmetros úteis:
- `--dry-run`
- `--calendar`
- `--command`

Exemplo:
```bash
./iptv install-systemd-user --calendar '*-*-* 05,17:00:00' --command daily
```

### `./iptv status-systemd-user`
Mostra o status do timer systemd do workspace.

### `./iptv remove-systemd-user`
Remove o service/timer de usuário do workspace.

### `./iptv install-cron`
Instala uma entrada de cron para a rotina diária ou outro comando permitido.

Parâmetros úteis:
- `--schedule`
- `--command`
- `--dry-run`
- `--replace-existing`

Exemplo:
```bash
./iptv install-cron --schedule '0 5 * * *' --command daily --replace-existing
```

### `./iptv status-cron`
Mostra o status da entrada cron do workspace.

### `./iptv remove-cron`
Remove entradas cron relacionadas ao workspace IPTV.

### `./iptv dashboard-snapshot`
Captura um snapshot interno de `data/dashboard/`.

Parâmetro útil:
- `--label`

### `./iptv dashboard-snapshots`
Lista snapshots internos já capturados.

### `./iptv dashboard-compare`
Gera um comparador visual entre snapshots do dashboard.

Parâmetros úteis:
- `--left`
- `--right`

## Camada avançada: `src/iptv_pipeline.py`

Use esta camada quando quiser trabalhar etapa por etapa, com mais granularidade.

Exemplos:
```bash
python3 src/iptv_pipeline.py discover --max-links 500
python3 src/iptv_pipeline.py fetch --workers 16 --timeout 45
python3 src/iptv_pipeline.py merge
python3 src/iptv_pipeline.py normalize
python3 src/iptv_pipeline.py validate --workers 6 --timeout 12
python3 src/iptv_pipeline.py stats
python3 src/iptv_pipeline.py dashboard
python3 src/iptv_pipeline.py daily
```

## Regra prática

- para operação normal: use `./iptv`
- para ajuste fino ou depuração: use `src/iptv_pipeline.py`
- para comparação visual e testes iterativos: use `./iptv-gui`
