# tools/ci — pipeline no droplet DigitalOcean

O droplet `streamworks-pipeline` (fra1, s-2vcpu-4gb, `ssh streamworks-do`) roda a
validação pesada que não faz sentido no laptop. Código fica em `/opt/streamworks`
(deploy via rsync, não é clone git); segredos em `/opt/streamworks/.env`
(modelo em `droplet.env.example`).

## Uso diário (da máquina local)

```bash
tools/ci/droplet.sh status     # droplet + último pipeline
tools/ci/droplet.sh trigger    # dispara pipeline agora
tools/ci/droplet.sh full       # valida todas as URLs, preset sweet-full e cache privado
tools/ci/droplet.sh full-status # processo + últimas métricas de progresso
tools/ci/droplet.sh full-watch # acompanha o log exaustivo em tempo real
tools/ci/droplet.sh watch      # tail -f do log
tools/ci/droplet.sh sync       # baixa playlists/relatórios/cache
tools/ci/droplet.sh deploy     # envia src/, tools/, config/ + smoke test
tools/ci/droplet.sh snapshot   # snapshot completo na DO
```

## O que roda no droplet (cron gerenciado)

| Quando (Berlim) | O quê |
|---|---|
| 02:00 e 14:00 | `run_pipeline_remote.sh` — `daily` com um único `run_id`, snapshot atômico e preset overnight; a rodada das 02:00 atualiza a descoberta |
| sáb 06:30 | `run_full_validation_remote.sh` — cache novo, probe exaustivo e publicação atômica pelo `daily` |
| 09:00 e 21:00 | `watchdog.sh` — alerta se pipeline falhou, disco ≥80% ou queda >30% de streams |
| sex 05:30 | `source_health_remote.sh` — quarentena, revival e tendências das fontes |
| 20:00 | `host_block_remote.sh` — bloqueia hosts comprovadamente colapsados |
| dom 11:00 | `backup_state.sh` — cache, catálogo SQLite, configuração mutável, ponteiros/snapshots e `.env`, retém 4 |
| 04:00 | `retention_remote.sh` — rotação por tamanho, snapshots, relatórios e fatos antigos sob o lock global |
| a cada minuto | `publish_status.py` — status compacto para o Hub; stdout descartado, apenas erros persistidos |

`droplet.sh deploy` instala as dependências declaradas, substitui apenas o
bloco `STREAMWORKS MANAGED` do crontab, reinicia e verifica o Control Room e
executa o smoke da CLI. Também reconcilia `sources.txt`: fontes versionadas
novas são acrescentadas, enquanto
linhas existentes, quarentenas e fontes operacionais remotas são preservadas.
Não edite o bloco de cron no droplet: a próxima implantação o reconcilia.

## Auditoria após deploy

Depois de uma implantação, confira o estado pelo fluxo versionado e não por
edições remotas. O deploy é idempotente: deve deixar exatamente um bloco
`STREAMWORKS MANAGED`, sem jobs legados de estágios isolados. A verificação
operacional mínima é:

```bash
tools/ci/droplet.sh status
tools/ci/droplet.sh logs 30
```

O primeiro `daily` de um droplet recém-instalado cria `catalog.db` e o
ponteiro `playlists/current.json`. Até sua conclusão, `catalog-verify`,
exportação candidata e cutover devem permanecer bloqueados; isso impede que
uma playlist parcial seja publicada. O backup semanal passa a incluir o
catálogo assim que ele existir.

As execuções diárias usam cache. Para uma reavaliação realmente exaustiva,
`droplet.sh full` preserva o cache ativo, cria um cache privado por run, usa o
preflight HTTP apenas para rejeições definitivas, desliga prefilter e circuit
breaker coletivos e confirma no ffmpeg cada endpoint que passou ou foi adiado. A publicação continua passando pelo `daily`,
com um único `run_id`, staging e troca atômica do snapshot; o job não escreve
mais uma playlist legada separada do ponteiro consumido pelo Android. Um lock
global impede concorrência com cron, bot e outros disparos manuais. No Docker,
o bot publica `/trigger` e `/full` em `data/pipeline-queue`; o serviço
`pipeline-runner` consome a fila com recursos próprios. Reiniciar só o bot não
encerra o job. A full promove o cache privado apenas após o gate e aplica
cooldown de 6 horas para fingerprint idêntico (`STREAMWORKS_FULL_FORCE=1`
força uma repetição auditável). Backup,
retenção, saúde de fontes, auto-block e full-validation notificam falha ou
adiamento; o backup semanal também confirma sucesso. Cada run persiste lifecycle
em `data/run-state/run-<id>.json`, e o contrato de métricas precisa fechar antes
da promoção. O notificador só registra um envio após a Bot API responder
`ok: true`; eventos de run passam pela outbox idempotente por
`run_id:event_type` (timeout remoto permanece inerentemente ambíguo) e mantêm a
auditoria com modo
`0600`.

`publish_status.py` gera atomicamente
`data/dashboard/pipeline-status.json` a cada minuto. O snapshot contém job
ativo, progresso, catálogo publicado, cache, disco e última execução, e é
consumido pelo Hub local através do backend — o token privado nunca vai para o
renderer.
Após publicar, ele restaura somente a permissão de travessia em `data/`
(`0711`), necessária para o Caddy alcançar `data/dashboard`; listagem e escrita
do diretório operacional continuam bloqueadas.

## Serviços (systemd no droplet)

- `streamworks-bot` — bot Telegram interativo (`telegram_bot.py`): `/status`,
  `/trigger`, `/logs`, `/count`, `/disk`. Responde só ao chat autorizado.
- `caddy` — HTTPS das playlists e do dashboard, com token somente no `.env`.
  Os endereços de consumo são configuração operacional privada e não devem ser
  documentados nem enviados a logs.

## Fluxo de mudanças

Editar scripts **aqui** (fonte de verdade) e rodar `droplet.sh deploy`.
Nunca editar direto no droplet — a próxima sincronização sobrescreve.
