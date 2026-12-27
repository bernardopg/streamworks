# tools/ci: jobs, publicação e implantação

Scripts que operam o StreamWorks fora do GitHub Actions. A operação tem dois
papéis, descritos em [Stack Docker](../../docs/operations/docker-local.md):

- a **máquina de cálculo** roda os jobs em contêiner, disparados por timers do
  systemd do usuário (`deploy/systemd/laptop/`);
- o **host de publicação** serve o Control Room e o gateway, e só recebe
  snapshots prontos.

Nenhum script daqui precisa ser rodado à mão no dia a dia.

## Jobs

Todo timer chama `laptop_job.sh <job>`. Ele passa por `run_from_main.sh`, que
executa a exportação do `main`, e não o checkout de trabalho; reconstrói a
imagem quando o `main` andou e roda o script do job no serviço `scheduler`.

| Job | Quando (padrão) | Script |
| --- | --- | --- |
| `daily` | todo dia, 04:00 | `run_pipeline_remote.sh`: canais ao vivo, um `run_id` e snapshot atômico |
| `full` | quarta, 12:00 | `run_full_validation_remote.sh`: cache privado e confirmação de cada endpoint |
| `vod` | domingo, 12:00 | `run_vod_remote.sh`: filmes, séries e fichas |
| `guide` | 01:30, 07:30, 13:30 e 19:30 | `src/hub_guide.py build`: índice "agora / a seguir" |
| `source-health` | sexta, 08:15 | `source_health_remote.sh`: quarentena, retorno e tendência das fontes |
| `host-block` | todo dia, 20:00 | `host_block_remote.sh`: bloqueio dos hosts em colapso |
| `retention` | todo dia, 09:00 | `retention_remote.sh`: poda de snapshots, relatórios e fatos antigos |
| `watchdog` | 09:00 e 21:00 | `watchdog.sh`: avisa de run ausente, disco cheio e queda de streams |
| `backup` | domingo, 10:00 | `backup_state.sh`: catálogo, configuração mutável e ponteiros |
| `publish` | a cada 5 minutos | `publish_to_host.sh --heartbeat`: fila, status e publicação pendente |

Os horários de `daily`, `full` e `vod` mudam por `STREAMWORKS_CADENCE_*`
(`job_cadence.py`), no `.env` ou na tela de Configurações do Hub.

```bash
systemctl --user list-timers 'streamworks-job@*'         # agenda
systemctl --user start streamworks-job@daily.service     # roda um job agora
journalctl --user -u streamworks-job@daily -f            # acompanha
```

## Publicação e implantação

| Script | Função |
| --- | --- |
| `post_publish.sh` | derivados do snapshot: índice de canais, funil, auditoria e `catalog-v3/` |
| `publish_to_host.sh` | leva o snapshot ao host e troca o ponteiro por último |
| `pipeline_queue_watch.py` | espera a fila do host por HTTP e adianta o batimento (opcional) |
| `deploy_host.sh`, `deploy_host_remote.sh` | implantam o `main` no host quando o diff toca o que roda lá, com healthcheck e volta à versão anterior |
| `publish_status.py` | grava `data/dashboard/pipeline-status.json`, que o Hub lê |

O merge no `main` é a implantação; não há comando de deploy à mão.

## Regras

- **Um lock para os jobs pesados** (`heavy_lock.sh`): job que não o consegue
  no prazo registra o adiamento, e o watchdog o relança.
- **Estado do run** em `data/run-state/run-<id>.json` (`run_state.py`); as
  métricas precisam fechar antes de o snapshot ser promovido.
- **Avisos** saem por `notify_telegram.sh` e `telegram_outbox.py`: um envio por
  `run_id` e tipo de evento, registrado só depois de a API confirmar.
- **Configuração:** `load_env.sh` aplica `.env`, depois o `environment:` do
  compose e, por último, os ajustes do Hub. Segredo fica no `.env`, que não é
  versionado, e nunca vai para log.

## GitHub Actions

`ci_image.sh`, `android_*.sh`, `sign_android_bundle.sh` e `pipeline_scale.*`
servem aos workflows; veja [CI/CD e release](../../docs/ci-cd-release.md).
`preflight.sh` reproduz os gates do PR antes do push.
