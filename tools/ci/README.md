# tools/ci — pipeline no droplet DigitalOcean

O droplet `streamworks-pipeline` (fra1, s-2vcpu-4gb, `ssh streamworks-do`) roda a
validação pesada que não faz sentido no laptop. Código fica em `/opt/streamworks`
(deploy via rsync, não é clone git); segredos em `/opt/streamworks/.env`
(modelo em `droplet.env.example`).

## Uso diário (da máquina local)

```bash
tools/ci/droplet.sh status     # droplet + último pipeline
tools/ci/droplet.sh trigger    # dispara pipeline agora
tools/ci/droplet.sh full       # valida todas as URLs, overnight e cache novo
tools/ci/droplet.sh full-status # processo + últimas métricas de progresso
tools/ci/droplet.sh full-watch # acompanha o log exaustivo em tempo real
tools/ci/droplet.sh watch      # tail -f do log
tools/ci/droplet.sh sync       # baixa playlists/relatórios/cache
tools/ci/droplet.sh deploy     # envia src/, tools/, config/ + smoke test
tools/ci/droplet.sh snapshot   # snapshot completo na DO
```

## O que roda no droplet (cron root)

| Quando (Berlim) | O quê |
|---|---|
| 02:00 e 14:00 | `run_pipeline_remote.sh` — update → validate (preset overnight) → profiles → dashboard, com notificações Telegram |
| 06:30 | `watchdog.sh` — alerta se pipeline falhou, disco ≥80% ou queda >30% de streams |
| dom 05:00 | `backup_state.sh` — validation_cache.db (sqlite online backup) + .env, retém 4 |
| 04:00 | rotação: `pipeline-*.log` >14d; truncamento mensal dos demais logs |

As execuções diárias usam cache. Para uma reavaliação realmente exaustiva,
`droplet.sh full` preserva o cache anterior, cria um novo, desativa o preflight
curto e testa cada URL com ffmpeg. Um lock global impede concorrência com cron,
bot e outros disparos manuais.

`publish_status.py` gera atomicamente
`data/dashboard/pipeline-status.json` a cada minuto. O snapshot contém job
ativo, progresso, catálogo publicado, cache, disco e última execução, e é
consumido pelo Hub local através do backend — o token privado nunca vai para o
renderer.

## Serviços (systemd no droplet)

- `streamworks-bot` — bot Telegram interativo (`telegram_bot.py`): `/status`,
  `/trigger`, `/logs`, `/count`, `/disk`. Responde só ao chat autorizado.
- `caddy` — HTTPS das playlists e do dashboard, token no path
  (`PLAYLIST_TOKEN` no `.env`, Caddyfile em `tools/ci/Caddyfile`):
  - `https://104-248-36-113.sslip.io/p/<token>/playlists/functional.m3u`
  - `https://104-248-36-113.sslip.io/p/<token>/playlists/profiles/<perfil>.m3u`
  - `https://104-248-36-113.sslip.io/p/<token>/dashboard/`

## Fluxo de mudanças

Editar scripts **aqui** (fonte de verdade) e rodar `droplet.sh deploy`.
Nunca editar direto no droplet — a próxima sincronização sobrescreve.
