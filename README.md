# IPTV Workspace

Workspace para organizar, baixar, descobrir, unificar, validar e publicar listas M3U de forma limpa e previsível.

## Objetivo
- ingerir várias fontes de listas M3U definidas em `config/sources.txt`
- descobrir novas playlists a partir de seeds controlados em `config/discovery_seeds.txt`
- salvar snapshots brutos por data em `data/raw/<YYYY-MM-DD>/`
- unificar tudo em uma playlist mestre em `playlists/current/master.m3u`
- validar os streams e gerar `playlists/current/functional.m3u`
- gerar playlists personalizadas em `playlists/current/profiles/`
- manter histórico diário em `playlists/archive/<YYYY-MM-DD>/`
- gerar relatórios em `data/reports/`
- publicar um dashboard/player local em `data/dashboard/index.html`

## Estrutura criada
- `config/` — fontes e parâmetros
- `data/raw/` — downloads brutos diários
- `data/merged/` — listas unificadas intermediárias
- `data/normalized/` — listas padronizadas
- `data/validated/` — listas aprovadas pelo validador
- `data/reports/` — manifestos e estatísticas
- `playlists/current/` — saída atual
- `playlists/archive/` — histórico por dia
- `playlists/current/profiles/` — playlists personalizadas por perfil
- `scripts/` — rotinas antigas e materiais legados
- `src/` — lógica central em Python
- `src/iptv_ops.py` — comandos operacionais, player, Kodi, cron e systemd em Python
- `src/webui/` — template, CSS e JS do control room
- `iptv` — entrada principal da linha de comando em Python
- `iptv-gui` — launcher desktop em Python
- `logs/` — logs das rotinas

## Fluxo diário
1. `src/iptv_pipeline.py discover` encontra playlists adicionais a partir de seeds e allowlist.
2. `./iptv fetch` baixa todas as fontes declaradas.
3. `src/iptv_pipeline.py merge` consolida e deduplica por URL.
4. `src/iptv_pipeline.py validate` testa os links e gera a playlist funcional.
5. `src/iptv_pipeline.py profiles` cria recortes personalizados.
6. `./iptv daily` orquestra tudo, gera dashboard e arquiva o resultado.

## Comandos principais
```bash
cd /home/bitter/iptv
./iptv fetch
python3 ./src/iptv_pipeline.py merge --input-dir ./data/raw/$(date +%F) --output ./playlists/current/master.m3u
python3 ./src/iptv_pipeline.py validate --input ./playlists/current/master.m3u --output ./playlists/current/functional.m3u
./iptv profiles
./iptv dashboard --open
./iptv control-room --open
./iptv daily
```

## Observações
- O pipeline preserva `#EXTINF` e linhas auxiliares como `#EXTVLCOPT`.
- Os comandos operacionais agora vivem em `./iptv` e `src/iptv_ops.py`; os `.sh` antigos foram removidos.
- A descoberta automatica deve ficar restrita a catalogos publicos e controlados; ajuste `config/source_allowlist.txt` e `config/discovery_seeds.txt` antes de ampliar o crawl.
- A configuração inicial usa fontes públicas como exemplo; substitua ou adicione novas fontes em `config/sources.txt`.
- A validação com `ffmpeg` pode ser pesada em listas grandes; ajuste `VALIDATION_LIMIT` e `VALIDATION_WORKERS` conforme necessário.
- Perfis iniciais moram em `config/profiles.json` e podem ser refinados por fonte, grupo, host e palavras-chave.
- Para abrir a interface completa com playback nativo via `mpv`, use `./iptv control-room --open`.
- Para automação local sem cron, use `./iptv install-systemd-user`.
- Para abrir a GUI desktop, use `./iptv-gui`.
