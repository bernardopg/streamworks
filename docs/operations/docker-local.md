# StreamWorks local em Docker

Este setup substituiu o antigo droplet por uma stack Docker e mantém os dados
operacionais fora da imagem. Desde 2026-12-05 ela roda em duas máquinas: a de
cálculo (jobs) e o host de publicação (control-room e gateway); veja
[Laptop como runner, homelab como publicação](#laptop-como-runner-homelab-como-publicação-desde-2026-12-05). Ele cobre pipeline agendado,
full-validation, catálogo, playlists, dashboard, Tor opcional, bot Telegram e
gateway HTTP. O CI não roda aqui: é o GitHub Actions hospedado.

## Capacidade validada neste host

- Intel Core i7-1255U, 12 CPUs lógicas;
- 38 GiB de RAM e 4 GiB de swap;
- 628 GiB livres em Btrfs;
- Docker 29.7.2, ffmpeg 9.0.1, Tailscale e `/dev/kvm` disponíveis.

É capacidade muito superior ao droplet antigo (2 vCPU/4 GiB/80 GiB). O
`scheduler` recebe até 10 CPUs/30 GiB.

## Pacotes do host

No Arch Linux, o setup usa Docker, Compose, Buildx, Python, OpenSSL, rsync e
Git. Tailscale é necessário somente para a publicação HTTPS:

```bash
sudo pacman -S --needed docker docker-compose docker-buildx python openssl rsync git tailscale
sudo systemctl enable --now docker tailscaled
```

As dependências Python da aplicação, aiohttp, ffmpeg, curl, jq, cron e Tor ficam
dentro da imagem.

## Estado recuperado

O inventário local encontrou:

- `data/`: 13 GiB, incluindo `catalog.db` (~485 MiB), cache e relatórios;
- `playlists/`: 4,9 GiB, incluindo `current`, snapshots e archive;
- `config/gui_settings.json`: igual ao workspace recuperado do Hub;
- workspace recuperado em `~/.config/StreamWorks Hub/workspace` (30 MiB);
- configuração recuperada com 136 sources ativas e 4 EPGs ativos;
- configuração atual do repositório com 195 sources e 53 EPGs ativos.

Depois do merge conservador, o estado instalado tem 181 sources ativas, 54 EPGs
ativos e 12 hosts bloqueados. A diferença para 195 preserva quarentenas e
exclusões recuperadas.

`tools/docker/setup_local.sh` preserva a configuração recuperada de sources,
bloqueios e GUI e acrescenta, sem reativar quarentenas, os defaults novos do
repositório; EPGs recuperados ausentes nos defaults também são anexados. A
importação recuperada só ocorre na primeira inicialização;
execuções seguintes não sobrescrevem mutações operacionais. EPGs, profiles,
allowlist e filtros usam os defaults mais recentes.
Os diretórios grandes `data/`, `playlists/` e `logs/` são montados diretamente
do checkout; não há cópia de 18 GiB.

## Inicialização

```bash
tools/docker/setup_local.sh
cd deploy/docker
docker compose ps
curl -fsS http://127.0.0.1:8080/healthz
```

O script cria `deploy/docker/.env` com modo `0600`, tokens novos para playlist e
catálogo e caminhos absolutos. Tokens antigos do droplet não foram encontrados
nos dados recuperados; atualize os consumidores para os tokens gerados. Preencha
`TELEGRAM_BOT_TOKEN` e `TELEGRAM_CHAT_ID` nesse arquivo para reativar o bot:

```bash
docker compose --profile telegram up -d telegram-bot
```

Nunca versione `.env`.

### Precedência da configuração nos jobs

Os jobs agendados (cron do `scheduler`) e os da fila (`pipeline-runner`) leem
a configuração nesta ordem, cada camada vencendo a anterior:

1. `deploy/docker/.env`, relido a cada run;
2. `environment:` do serviço no compose, inclusive o `compose.override.yml` do
   host (é ali que um host pequeno reduz `IPTV_WORKERS`, por exemplo);
3. ajustes salvos pela UI (`config/runtime_settings.json`).

O cron do Debian inicia cada job com ambiente limpo. Por isso, na subida do
contêiner, `tools/ci/container_env.py` grava em
`/run/streamworks/container-env.sh` só as chaves cujo valor no compose difere
do `.env`, e `tools/ci/load_env.sh` as reaplica depois do `.env`. Consequências:

- editar no `.env` uma chave que o compose não sobrescreve vale no próximo run,
  sem recriar nada;
- mudar o `environment:` ou o override exige `docker compose up -d`, que
  recria o contêiner e regrava o snapshot;
- depois de editar o `.env`, prefira `docker compose up -d` a
  `docker compose restart`: o restart regrava o snapshot com o ambiente antigo
  do contêiner, e as chaves editadas passariam a contar como sobrescritas.

A Control Room e o bot conferem a data de modificação, o tamanho e o inode do
arquivo antes de reutilizar a leitura em memória. Cada job recebe os ajustes
e `STREAMWORKS_SETTINGS_VERSION` ao preparar seu ambiente. Uma gravação
posterior vale para o próximo job. A exportação pode conter credenciais do
Telegram e do TMDB. Não imprima a saída de `runtime_settings.py --export`,
não habilite rastreamento do shell e evite registrar o ambiente inteiro.

Essa precedência vale para processos que compartilham os volumes. Com cálculo
e publicação em máquinas distintas, a fonte de verdade é a `config/` do
cálculo, e o host recebe uma cópia dela em todo batimento do `publish`. O que
o Hub do host muda (fontes, filtros, hosts, EPGs, aliases, descoberta e
ajustes) faz este caminho:

1. o control-room grava a mudança na `config/` do host e anota a operação em
   `data/config-changes/pending/`. Ele só anota quando o `publish-source.json`
   diz que aquela máquina é o destino da publicação;
2. a anotação acorda o `streamworks-queue-watch`; sem ele, espera o próximo
   batimento;
3. o `publish_to_host.sh` traz as anotações e `src/config_sync.py` as repete
   na `config/` do cálculo, com as mesmas validações. Vale a operação, não o
   arquivo: linhas que a quarentena ou o bot mudaram nesse meio-tempo ficam;
4. só então a `config/` volta ao host. Se ficou alguma mudança por aplicar,
   aqui ou lá, a cópia espera o ciclo seguinte.

A máquina de cálculo é atualizada antes do host: o `deploy_host.sh` troca a
exportação do `main`, que os jobs leem, e só depois implanta lá. Mantenha essa
ordem numa implantação manual. Com o host mais novo que os jobs, uma operação
que só a versão nova conhece é recusada e o valor volta ao anterior. O mesmo
vale para o primeiro batimento depois de um revert no `main`: aplique antes as
mudanças pendentes.

Edição do arquivo inteiro (modo avançado) só entra se o arquivo do cálculo
ainda for o que a pessoa viu. O que é recusado volta ao valor anterior e
aparece com o motivo, por sete dias, no topo de **Configurações**; o registro
fica em `data/config-changes/results.json`.

O arquivo `data/runtime_secrets.json` fica fora desse caminho. Configure as
credenciais na máquina consumidora. O gateway
lê a credencial de playlist do próprio ambiente ao iniciar.

Para conferir o que um job enxerga:

```bash
docker compose exec --user streamworks scheduler bash -c \
  '. tools/ci/load_env.sh; streamworks_load_env /opt/streamworks; env | grep ^IPTV_WORKERS'
```

### Decisões automáticas e evidência degradada

O auto-block de hosts (diário, 20:00) e o source-health (sexta, 06:15) tiram
hosts e fontes do inventário a partir dos últimos runs. Antes de aplicar,
ambos consultam `tools/ci/evidence_guard.py`: se algum dos 3 runs mais recentes
teve mais de 35% de falhas transitórias (`failure_classes.transient /
fresh_tested` no `validation.json`), o problema provável é o validador (CPU,
memória, rede) e não o host, e o job só relata. Referência medida: 8-17% nos
dailies saudáveis, 29% numa full, 40-74% com o homelab sobrecarregado.

- `IPTV_EVIDENCE_MAX_TRANSIENT_PCT` ajusta o teto;
- `STREAMWORKS_HOST_BLOCK_APPLY=0` e `STREAMWORKS_SOURCE_HEALTH_APPLY=0`
  forçam o modo relatório à mão (o revive de fontes continua).

## Laptop como runner, homelab como publicação (desde 2026-12-05)

O homelab (Phenom II X2 de 2009, 2 núcleos, 11 GB) rodou o pipeline de
2026-11-23 a 2026-12-05 e não aguentou o catálogo de 3,95 M entradas: daily de
3h30 a 6h, pressão de memória "full" em 26% do tempo, OOM do container e quatro
dailies seguidos sem publicar. O papel de cada máquina passou a ser:

| Máquina | Papel | Serviços |
| --- | --- | --- |
| Laptop (este host) | cálculo | `unbound`, jobs por timer, `telegram-bot`, `pipeline-runner` |
| Homelab | publicação 24 h | `control-room`, `gateway`, `unbound` |

No laptop:

- **Override:** `compose.laptop.yml` põe o `scheduler` (o cron) e o par
  `control-room`/`gateway` em profiles que não sobem. Os jobs usam peso de CPU
  baixo (`cpu_shares: 256`), então o uso interativo vence quando há disputa.
- **Dados:** em `/mnt/devcache/streamworks/{data,playlists,logs,config}`
  (`STREAMWORKS_*_DIR` no `.env`). O devcache é recriável e fica fora dos
  snapshots do Timeshift; o backup semanal (`backup_state.sh`, domingo 10:00, antes
  do VOD das 12:00 desde 2026-12-10, AUD-35) continua valendo.
- **Agenda:** timers do systemd do usuário em `deploy/systemd/laptop/`, com
  `Persistent=true`: o job perdido com o laptop desligado roda ao religar. Cada
  timer chama `tools/ci/laptop_job.sh <job>`, que faz `docker compose run` do
  `scheduler` com o script que o cron usava. Locks, notificações e relatórios
  não mudam.
- **Configuração:** com `docker compose run`, o `.env` é a configuração efetiva
  dos jobs, porque não há snapshot do ambiente do compose. É lá que ficam
  `IPTV_WORKERS=56` (o patamar medido neste host em 2026-09: 702 streams/min,
  contra 341 com 48) e `IPTV_DAILY_VOD=0`.
- **Daily só linear:** o merge continua separando o VOD em `vod-merged.m3u`,
  que o daily devolve a `current/`. O job semanal de VOD roda antes
  `normalize --vod-only`. Os snapshots do daily não levam mais o inventário VOD.
- **Publicação:** `tools/ci/publish_to_host.sh` roda depois de daily, full e
  VOD, e a cada 5 minutos pelo timer `publish`. Ele copia o snapshot novo para
  um nome temporário no host e o renomeia. Depois sincroniza o que o
  control-room lê, troca o `current.json` por último e mantém três snapshots no
  host. Tokens de aparelho, preferências do Hub e o `catalog.db` não são
  tocados; o `catalog.db` fica no laptop. Ele lê do `.env` só
  `STREAMWORKS_PUBLISH_HOST` (alias SSH do host),
  `STREAMWORKS_PUBLISH_ROOT` (raiz com `data/` e `playlists/`),
  `STREAMWORKS_PUBLISH_CONFIG_DIR` (a `config/` do control-room de lá) e
  `STREAMWORKS_PUBLISH_KEEP_SNAPSHOTS` (padrão 3); os tokens do `.env` não
  entram no ambiente nem nos argumentos do rsync. Com
  `STREAMWORKS_PUBLISH_HOST_FALLBACK` (outro alias SSH do mesmo host, por
  exemplo pela tailnet), a publicação troca de caminho quando o alias da LAN
  não responde.
- **Rede do notebook:** antes de `daily`, `full`, `vod`, `guide` e
  `source-health`, `tools/ci/network_gate.py` espera a internet por até
  3 minutos e adia o job se ela não vier ou se a conexão for limitada (ponto de
  acesso de celular). O adiamento fica em
  `data/run-state/network-deferred/<job>.json`, a unit termina sem erro e o
  batimento seguinte com rede livre dispara o job. O Android e as redes
  marcadas no NetworkManager são reconhecidos por ele; o iPhone, pelo gateway
  fixo `172.20.10.1`. Para liberar uma rede:
  `nmcli connection modify <nome> connection.metered no`. Para marcar outra
  como limitada, use `yes`. Um run pedido no Hub ou no bot não passa pelo
  porteiro.
- **VOD:** em toda chamada, se o `vod-current.json` daqui aponta para um run
  que o host não tem, a publicação copia `manifest.json` e `vod.db` para
  `playlists/vod-snapshots/<run_id>` e só então troca o ponteiro. O
  control-room confere o banco pelo hash do manifesto; sem a pasta ele cai no
  `playlists/current/vod.db` e responde `run_id: "legacy"` em
  `/api/vod/summary`, que é o sinal de que algo ficou para trás.
- **Jobs adiados:** o watchdog roda num contêiner de um job só. Quando ele
  quer relançar retenção, auto-block, source-health ou backup adiados pelo
  lock, grava o pedido em `data/run-state/aux-reschedule.list`, e
  `laptop_job.sh` dispara a unit do job (`streamworks-job@<job>.service`).
- **Guia de programação:** o job `guide` (timer a cada 6 h) baixa os XMLTV de
  `epgs.txt`, monta o índice "agora / a seguir" dos canais de
  `current/functional.m3u` e o grava em `data/guide/index.json.gz`; a
  publicação o leva ao host. O control-room só carrega esse arquivo. Montar o
  índice no homelab prendia um núcleo por 13 a 15 min a cada 6 h; aqui leva
  cerca de 1 min. Se o arquivo passar de 12 h (laptop fora do ar), o
  control-room volta a montar o índice sozinho.

- **Imagem acompanha o `main`:** o código entra na imagem (`COPY` no
  Dockerfile), e o build grava o commit no label
  `org.opencontainers.image.revision` e no ambiente (`STREAMWORKS_REVISION`).
  Antes de cada job, `laptop_job.sh` compara esse commit com o `origin/main`
  e, quando o `main` andou, reconstrói a imagem a partir de uma exportação do
  `origin/main` (`tools/ci/export_main.sh`, em
  `$(dirname STREAMWORKS_DATA_DIR)/deploy/main`, ou
  `STREAMWORKS_DEPLOY_WORKDIR`), não do checkout. O `Dockerfile`
  instala as dependências antes de copiar o código, então um commit sem
  mudança de dependência reconstrói em segundos. Um `flock`
  (`streamworks-main-export.lock`) serializa o rebuild e a implantação do host.
- **Scripts dos jobs também saem do `main` (AUD-13):** os timers apontam para
  o `laptop_job.sh` do checkout, mas ele só chama `tools/ci/run_from_main.sh`.
  Esse lançador exporta o `origin/main` para o mesmo diretório da imagem, liga
  o `.env` do checkout dentro da exportação e executa o `laptop_job.sh` de lá,
  com `STREAMWORKS_REPO` apontando para o checkout para as operações git. Até
  2026-12-10 era o checkout que rodava, e trocar de branch para trabalhar
  mudava os scripts da produção. Sem acesso ao GitHub, o job segue na
  exportação anterior. A imagem é reconstruída na revisão da exportação, e
  depois do rebuild o `pipeline-runner` e o `telegram-bot` são recriados, só
  com a fila ociosa (`data/pipeline-queue/running/` vazio).
  `STREAMWORKS_JOB_FROM_CHECKOUT=1` roda o checkout, só para depuração.
- **Derivados do snapshot em todo run:** daily e full-validation chamam
  `tools/ci/post_publish.sh` quando publicam, qualquer que seja o gatilho
  (timer, cron do host ou fila do bot). Ele gera a playlist completa do Brasil
  com o funil do país, monta o índice, confere o run com
  `channel_index_build.py --verify`, mede o funil de URLs e canais
  (`src/run_funnel.py`, só com `run_id`) e audita a classificação.
  Depois, gera e confere com `--verify` o `catalog-v3/` global e até dois
  países pedidos ao v2 ou ao v3 nos últimos sete dias. O timer traz o estado do host
  para `data/catalog_v2_host.json`. Sem ele, vale o estado local. País sem
  cards fica de fora. Se o passo `catalog-v3` falhar, o run-state registra
  a falha e o restante segue sem v3. No cálculo, as partes idênticas usam
  hardlinks quando possível. Em dois pacotes sintéticos iguais de 100 cards
  (global e BR), 32 partes compartilharam 13.170 dos 17.662 bytes de arquivos,
  poupando 128 KiB alocados. O rsync para o host copia o pacote inteiro.
  A pasta temporária vira `playlists/snapshots/<run>/derived/` de uma vez.
  Ela contém `channel_index.db`, `brasil-completa.m3u` e
  `classification-audit.json`. As playlists `pais-xx.m3u` já configuradas
  em `current/` são regeneradas com os dados desse snapshot. O manifesto
  continua cobrindo os arquivos originais. O rollback confere os mesmos hashes e reutiliza os derivados
  daquele run. O servidor prefere o índice do snapshot e aceita o legado
  em `data/` apenas quando o run confere. Enquanto carrega em segundo plano
  o índice existente do snapshot apontado, termina de atender com o anterior
  para evitar carregar a loja inteira. Sem índice novo não há essa espera.
  Os espelhos legados usam hardlinks quando possível e cópia entre volumes.
  A retenção leva junto um índice por snapshot (três no host e dez no
  cálculo por padrão, além dos protegidos no cálculo).
- **Espera dos derivados:** o timer deixa o ponteiro remoto intacto por até
  30 minutos desde a troca local, sem atrasar VOD ou fila. O prazo dá folga
  sobre os 22 minutos observados em 10/12/2026. Com `.derived-failed` ou
  prazo vencido, o publicador avisa no log e libera o `functional` no
  próximo ciclo. Se o pacote chegar depois, o timer completa o mesmo run.
  No host, Python 3 com SQLite confere o índice e prepara os espelhos
  antes do rename de `current.json`. Para validar, compare o `run_id`
  do ponteiro com `SELECT value FROM meta WHERE key='run_id'` no índice
  de `derived/` e confira o log do timer.
- **Diagnóstico:** os passos gravados no run-state são `country-playlist`,
  `channel-index`, `index-check`, `funnel` e `classification-audit`; passo
  novo no script entra também em `POST_PUBLISH_STEPS` de
  `tools/ci/run_state.py`, senão o registro falha a cada run. Falha num passo não reprova o run (o Hub segue no
  `functional`), mas fica no log, no run-state (`post_publish.steps`) e gera o
  aviso "Derivados do snapshot falharam" no Telegram no mesmo run, salvo com
  `--no-notify` ou `STREAMWORKS_POST_PUBLISH_NOTIFY=0`.
  `STREAMWORKS_SKIP_POST_PUBLISH=1` pula tudo.
- **Reprodução no funil:** os clientes relatam ao host se cada reprodução
  abriu (`POST /api/playback-events`, em `docs/catalog-auth-v2.md`). A cada
  ciclo o `publish_to_host.sh` traz `data/playback-stats/` do host e grava a
  seção `playback` no funil de cada run com eventos
  (`run_funnel.py --refresh-playback`). Falha aqui só deixa a seção um ciclo
  atrás. Dentro dela, `sessoes` mede o que houve depois da abertura:
  `travadas_por_hora` e `tempo_travado_pct` têm como denominador o tempo com o
  canal aberto (assistido mais travado), e `sessoes_com_troca` conta em quantas
  o player precisou de outra fonte. Fica `null` até o primeiro cliente
  atualizado relatar.
- **Consumo no funil (PIPE-08):** a seção `consumo` mede o que o usuário
  encontra, à parte do probe. Cada taxa sai como `{"n", "de", "pct"}`, com o
  denominador explícito (`src/run_consumption.py`):

  | Seção | Denominador | Medidas |
  |---|---|---|
  | `linear` | canais (cards) com ao menos uma variante `ok` | reserva, logo e o detalhe por gênero |
  | `linear.logos` | também os streams publicados | logo acessível e as 15 fontes que mais perdem |
  | `linear.guia` | canais de TV, sem as rádios | `tvg-id` vindo da fonte, `tvg-id` ambíguo e programa no ar em +0, +3, +6, +9 e +12 h |
  | `vod` (no funil do run VOD) | títulos sem conteúdo adulto | capa, ficha, ano, gênero e reserva |

  O guia é o `data/guide/index.json.gz` que existe na hora do funil, com a
  idade dele ao lado. Guia com 12 h ou mais não é medido, porque o
  control-room também o descarta. Para medir um run já publicado sem gravar
  nada: `run_funnel.py <run> --stdout`.
- **Títulos dos addons no funil (AUD-32):** o control-room conta, em
  `data/playback-stats/addons-<run>.json`, de onde toca cada filme e série que
  os addons mostraram. O funil do run VOD ganha a seção `addons`:
  `titulos_vistos`, `tocam_pela_casa`, `ganhos_via_addon`, `sem_fonte` e
  `nao_perguntados`. `ganhos_via_addon` é um piso: só entra o título que alguém
  abriu, que a casa não tem e para o qual um addon entregou stream tocável.
  Nenhum pedido a mais é feito aos addons, e do título fica só um resumo do id.
- **Versões visíveis:** antes de cada job, `laptop_job.sh` grava checkout,
  branch, alterações locais e revisão da imagem em
  `data/run-state/compute-versions.json`; `publish_status.py` leva esse
  arquivo e o resultado dos derivados ao host dentro do `pipeline-status.json`
  (`compute` e `derivatives`). O control-room expõe o bloco `versions` em
  `/api/state` e `/api/operations/overview`, e a aba Operações do Hub mostra o
  card "Versões" com um aviso para cada divergência: host e cálculo em
  commits diferentes, imagem atrás do `main`, índice de outro run ou
  derivados que falharam.
- **Latência das rotas (OPS-05):** o control-room guarda as últimas 512
  durações de cada rota `/api/` (parte variável do caminho fora) e a aba
  Operações mostra p50 e p95 por rota no card "Latência das rotas". O proxy de
  logo (`/api/logo-proxy`, 2 s) e `/api/channel-groups` (1,5 s) têm limite de
  p95; acima dele, com pelo menos 20 pedidos na janela, o card mostra o
  alerta. `STREAMWORKS_LATENCY_LIMITS` troca ou acrescenta limites
  (`/api/logo-proxy=2000,/api/state=250`). A janela é do processo: reiniciar
  o control-room zera os números.
- **Host de publicação acompanha o `main` (OPS-01):** a cada publicação,
  `publish_to_host.sh` chama `tools/ci/deploy_host.sh`. Se a revisão da
  imagem do control-room do host difere do `origin/main`, ele monta o
  renderer do Hub aqui (o host tem 2 núcleos), envia para
  `apps/hub/out/renderer.next` no host e roda lá, por SSH,
  `tools/ci/deploy_host_remote.sh`: checkout por fast-forward, build com
  `STREAMWORKS_REVISION`, troca do renderer, recriação do control-room e
  espera do healthcheck. Build quebrado não toca no contêiner; contêiner novo
  que não fica `healthy` em 4 minutos volta à imagem (tag
  `streamworks-local:rollback`), ao renderer e ao checkout de antes. O
  resultado fica em `data/run-state/host-deploy.json`; uma revisão que falhou
  só é tentada de novo depois de `STREAMWORKS_HOST_DEPLOY_RETRY_SECONDS`
  (padrão 3600). `tools/ci/deploy_host.sh --check` mostra as revisões sem
  implantar; `STREAMWORKS_HOST_DEPLOY=0` no `.env` desliga.
  Desde 2026-12-10 (AUD-12), o deploy só acontece quando o diff entre a
  revisão do host e o `main` toca algo que roda lá: mudanças só em `docs/`,
  `.tasks/`, `site/`, `tests/`, `apps/android/`, `.github/`, `tools/coverage/`
  ou `*.md` da raiz não recriam o control-room. Nem o deploy nem a publicação
  pedem o catálogo v2: a ronda do control-room o monta logo depois de subir ou
  de trocar de run, se algum aparelho o pediu nos últimos 30 dias (AUD-53).

Instalação dos timers:

```bash
mkdir -p ~/.config/systemd/user
ln -sf "$PWD"/deploy/systemd/laptop/streamworks-job@* ~/.config/systemd/user/
systemctl --user daemon-reload
for t in daily full vod guide source-health host-block retention backup watchdog publish; do
  systemctl --user enable --now "streamworks-job@${t}.timer"
done
loginctl enable-linger "$USER"   # timers rodam sem sessão aberta
```

Rodar um job na mão: `systemctl --user start streamworks-job@daily.service`
(log em `journalctl --user -u streamworks-job@daily`). Para devolver o pipeline
ao homelab, desligue os timers aqui e suba lá com `--profile pipeline-host`.

### Aviso de pedidos por HTTP (opcional)

O laptop consulta diretamente o Control Room do host de publicação em
`GET /internal/pipeline-queue?wait=1` com o cabeçalho `X-IPTV-Control-Token`.
O host aceita até duas esperas de 20 s. Sem `wait=1`, responde imediatamente.
A resposta contém apenas `count` e `revision` (hash dos nomes pendentes).
A espera fica fora da latência das rotas `/api/`. Ao detectar um pedido,
o serviço inicia `streamworks-job@heartbeat.service`, que traz os arquivos
por SSH como antes. Se o mesmo pedido continuar lá, tenta de novo após
um minuto. Falhas de rede têm espera crescente de 2 a 60 s.

Com os timers acima instalados e o host atualizado, crie no laptop
`~/.config/streamworks/queue-watch.env` com permissão 600, fora do Git.
Use um editor para definir uma variável por linha. Em `STREAMWORKS_QUEUE_URL`
ponha a URL base do Control Room, sem o caminho da rota, credenciais ou
consulta. Use HTTPS ou um túnel privado cifrado e um Host aceito pelo servidor.
Em `IPTV_CONTROL_TOKEN` ponha o token de controle efetivo do host. Não passe
o token na linha de comando. Após rotação, atualize o arquivo e reinicie o
serviço. Sem URL, o programa termina sem consultar nem alterar os timers.

Na raiz do checkout, instale e ative o aviso.

```bash
ln -sf "$PWD/deploy/systemd/laptop/streamworks-queue-watch.service" ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now streamworks-queue-watch.service
journalctl --user -u streamworks-queue-watch.service -n 20
```

Só depois de confirmar que um pedido do Hub dispara o heartbeat, aplique
opcionalmente o intervalo de 15 minutos. São 96 batimentos periódicos por
24 h em regime contínuo, mais conexões de inicialização, pedidos e publicações.
O padrão continua em 5 minutos. A linha vazia limpa os gatilhos anteriores,
por isso o trecho repõe também o disparo no boot.

```bash
dir=~/.config/systemd/user/streamworks-job@publish.timer.d
mkdir -p "$dir"
printf '%s\n' '[Timer]' 'OnUnitActiveSec=' 'OnBootSec=2min' 'OnUnitActiveSec=15min' > "$dir/queue-watch.conf"
systemctl --user daemon-reload
systemctl --user restart streamworks-job@publish.timer
systemctl --user list-timers streamworks-job@publish.timer
```

Para voltar a 5 minutos e desligar o aviso, remova somente esse ajuste.

```bash
rm -f ~/.config/systemd/user/streamworks-job@publish.timer.d/queue-watch.conf
systemctl --user daemon-reload
systemctl --user restart streamworks-job@publish.timer
systemctl --user disable --now streamworks-queue-watch.service
```

### Lock global e cadência dos jobs pesados (PIPE-04)

Daily, full-validation e VOD seguram o mesmo lock,
`/run/lock/streamworks-pipeline.lock` (`tools/ci/heavy_lock.sh`): dois jobs
pesados nunca rodam juntos. Até 2026-12-10 o VOD tinha só o lock dele e podia
rodar junto com um daily ou uma full disparados pelo bot.

| Job | Lock ocupado | Ajuste |
|---|---|---|
| daily | espera até 6 h e só então pula (`skipped`, `reason=lock_timeout`); desde 2026-12-10 (AUD-11), antes pulava na hora e perdia um dia | `STREAMWORKS_DAILY_LOCK_WAIT` (s, padrão 21600; 0 pula na hora) |
| full | espera até 4 h; esgotado, `skipped` com `reason=lock_timeout` | `STREAMWORKS_FULL_LOCK_WAIT` (s, padrão 14400) |
| VOD | espera até 4 h; esgotado, `skipped` com `reason=lock_timeout` | `STREAMWORKS_VOD_LOCK_WAIT` (s, padrão 14400) |

O lock próprio do VOD continua: um segundo VOD é recusado na hora. Quem pega
o lock grava o dono em `streamworks-pipeline.lock.owner`. Um job que vai
esperar avisa no Telegram ("… aguardando lock", com o dono registrado) e
marca o run com `lock_wait` no run-state. O histórico de runs do Hub mostra
"aguardando lock" e o dono; um run pulado mostra o motivo, e o detalhe mostra
quanto o run esperou. Retenção, saúde de fontes e auto-block usam o mesmo lock
sem gravar dono; nesse caso o aviso diz "job sem registro".

A cadência de cada tipo é ajuste do catálogo (`src/runtime_settings.py`,
grupo "Agenda"), editável no `.env` ou na aba de ajustes do Hub, que vence o
`.env`:

| Ajuste | Escolhas | Padrão |
|---|---|---|
| `STREAMWORKS_CADENCE_DAILY` | `24h`, `12h`, `8h`, `6h` (a partir das 04:00) | `24h`: 04:00 |
| `STREAMWORKS_CADENCE_FULL` | `weekly`, `twice-weekly` (quarta e sábado) | quarta 12:00 |
| `STREAMWORKS_CADENCE_VOD` | `weekly`, `twice-weekly` (domingo e quinta) | domingo 12:00 |

`tools/ci/job_cadence.py` roda no começo de todo `laptop_job.sh`, inclusive na
publicação a cada 5 minutos. Ele grava `OnCalendar` num drop-in de cada timer
(`~/.config/systemd/user/streamworks-job@<job>.timer.d/cadence.conf`) e
recarrega o systemd só quando algo mudou. Na escolha padrão o drop-in sai e
vale o `.timer` versionado. Valor inválido vale o padrão.

## Serviços

| Serviço | Função |
| --- | --- |
| `scheduler` | imagem dos jobs, rodada por `docker compose run`. O cron do contêiner (daily 00:00, full sábado 06:30 e auxiliares) só sobe com `--profile container-cron` desde 2026-12-10 (AUD-34); a agenda real são os timers do laptop |
| `control-room` | API do Hub publicada apenas em `127.0.0.1:8472`; internamente também atende o gateway |
| `gateway` | playlists/dashboard protegidos por token e três rotas read-only do catálogo em `127.0.0.1:8080` |
| `tor` | SOCKS5 interno para o preset Tor; o daily normal continua com saída direta |
| `telegram-bot` | perfil opcional `telegram` |

Comandos operacionais:

```bash
# daily manual sem Telegram (sempre como UID/GID do StreamWorks)
docker compose exec --user streamworks scheduler tools/ci/run_pipeline_remote.sh --no-notify

# full-validation manual; para retomada automática após reboot, prefira a fila do bot
docker compose exec --user streamworks scheduler tools/ci/run_full_validation_remote.sh

# logs
docker compose logs -f scheduler control-room gateway
 tail -f ../../logs/cron.log

# rebuild após alterar código
docker compose build && docker compose up -d
```

## Estado por execução, métricas e Telegram

Cada disparo recebe um `run_id` único, propagado pela fila, runner, pipeline,
relatórios e Telegram. A autoridade de lifecycle fica em:

- `data/run-state/run-<run_id>.json`: estado imutavelmente correlacionável do run;
- `data/run-state/latest-daily.json` e `latest-full.json`: ponteiros atômicos;
- `data/pipeline-queue/current.json`: item ativo da fila durável;
- `data/reports/<data>/validation.json`: métricas e contrato matemático;
- `data/performance_history.json`: histórico schema v2 com coortes equivalentes.

Parar os containers no meio de um daily ou de uma full mata os jobs do cron
com SIGKILL, e nenhum trap grava o estado terminal. Por isso o `scheduler`
roda `tools/ci/run_state.py reconcile` antes do cron: se o lock do pipeline
está livre, todo run `daily`/`full` ainda `running` é fechado como
`interrupted` (`reason=orphaned_after_restart`). Com o lock ocupado, nada é
tocado. Sem isso, o watchdog acusava "Pipeline diário ficou preso em estado
running" (caso do run `0c58c3bd` de 2026-09-28).

Na máquina de cálculo o `scheduler` não sobe como serviço, então quem faz
esse reconcile é o bot: a cada 5 min ele confere os ponteiros `latest-daily`,
`latest-full` e `latest-vod`. Run `running` há mais de 10 min com o lock livre
é fechado como `interrupted` e gera um aviso único no Telegram (chave
`interrupted:<run_id>`). Foi o caso do VOD semanal de 2026-12-06, que morreu
com o disco de dados e ficou "running" sem ninguém avisar.

### Histórico de runs no host de publicação (AUD-42)

O host só recebe a publicação e não tem os logs dos runs. Por isso:

- `run_state.py finish` lê o fim do log do run (até 256 KB, a partir de onde o
  run começou no log do dia) e grava a última linha `validate: concluido ...`
  como `results` no próprio `run-<run_id>.json`. O log do daily é um por dia e
  recebe mais de um run: o início vale do `start` e é medido de novo quando o
  run obtém o lock, porque durante a espera quem segurava o lock escreveu no
  mesmo arquivo. Run `skipped` nunca recebe `results`.
- O `publish_to_host.sh` leva os `run-*.json` ao host junto com os
  `latest-*.json`, e o `full_run_history` usa esse `results` antes de procurar
  o log. Runs encerrados antes desta mudança chegam sem `results` e aparecem
  sem números.
- O histórico mostra como `interrupted`, com o motivo `sem conclusão há <N>h`,
  o run que está `running` há mais de `IPTV_RUN_STALE_HOURS` (padrão 24). É só
  leitura: o arquivo do run não muda. Cobre o run que nenhum reconcile fecha,
  como o daily `d7841063`, interrompido na migração de 2026-12-05 e "em
  execução" no host desde então. A cópia da máquina de cálculo já estava
  fechada como `orphaned_after_restart`, e o primeiro publish a leva ao host.
- A cada chamada, o publish grava no host `data/run-state/publish-source.json`
  (`role: publish-target`). Com esse marcador, `/api/run-history` responde
  `can_activate: false` com a dica, e `POST /api/run-history/activate`
  responde 409: a troca do `current.json` do host seria desfeita no ciclo
  seguinte do publish. Para publicar outro run linear, rode na máquina de
  cálculo, a partir do checkout:

  ```bash
  docker compose --project-name streamworks \
    -f deploy/docker/compose.yml -f deploy/docker/compose.laptop.yml \
    run --rm --no-deps -T --user streamworks scheduler \
    /opt/streamworks/.venv/bin/streamworks snapshot-rollback --run-id <id> --apply
  ```

  Sem `--apply` o comando só mostra o alvo. O próximo publish leva o novo
  `current.json` ao host. O `streamworks` do PATH da máquina de cálculo é o Hub
  instalado e não enxerga os dados do contêiner.
- Se a máquina de cálculo parar e for preciso ativar um run no próprio host,
  apague o marcador no host (`rm data/run-state/publish-source.json` no
  checkout de lá). O publish seguinte o grava de novo.

Estados terminais são `completed`, `failed`, `skipped` e `interrupted`. O Hub e
o watchdog preferem esse estado estruturado. O fallback legado da full considera
somente logs com marcador explícito de sucesso/falha; um log de cooldown ou
interrompido não rebaixa a última full concluída para `unknown`.

Toda validação promovível precisa de `metrics_contract.schema =
streamworks-validation-metrics/v1` e `valid=true`. O contrato verifica:

```text
pool = testados + não testados
testados = testes frescos + cache
válidos = válidos frescos + válidos em cache
publicados = válidos + mantidos por histerese
```

O histórico calcula deltas no escopo mais estrito com três runs: a mesma
`cohort_key` (tipo, preset, slot, configuração, imagem e identidade opaca do
egress) e, se ela estiver fria, relaxa slot e imagem, depois egress e por fim
configuração, sem nunca misturar tipos de run (`performance.baseline.scope`).
Enquanto não há run comparável, os deltas são `null` e a interface informa
“baseline em aquecimento”; não compare esses valores com zero. Configuração
de fontes nova com pool e válidos mudando juntos também fica em aquecimento,
com `baseline.reason = "config_changed"` (ver `docs/operations/observability.md`).

Eventos Telegram de runners usam `run_id:event_type`. O notificador os entrega
pela outbox `data/telegram-outbox`, sob lock, e registra aceites confirmados em
`.delivered.json`; uma nova chamada da mesma chave após confirmação é ignorada.
A Bot API não aceita chave idempotente: se o servidor aceitar e a conexão expirar
antes da resposta, o retry ainda pode duplicar — essa ambiguidade não pode ser
eliminada no cliente. Mensagens de progresso/fim incluem o `run_id` para
correlação com os arquivos acima.

O andamento de um run é uma mensagem só: o bot a envia uma vez, com som, e
depois troca o texto a cada 10 min (`editMessageText`), com a hora da última
atualização. Aviso de processo sem avanço por 30 min é mensagem nova, com som.
Se a edição for recusada (mensagem apagada), o bot manda outra, silenciosa.

O `/agenda` e o "Próximo agendado" do `/status` leem
`data/run-state/schedule.json`, que `tools/ci/laptop_job.sh` regrava a cada
chamada com o próximo disparo de cada timer (`tools/ci/schedule_snapshot.py`).
Sem snapshot com menos de 26 h, o bot cai para o cron do contêiner, que é a
agenda certa onde o `scheduler` roda como serviço.

Auditoria rápida:

```bash
RUN_ID="$(jq -r .run_id data/run-state/latest-daily.json)"
jq . "data/run-state/run-${RUN_ID}.json"
jq '.metrics_contract, .host_probe_ranking, .probe_optimization' \
  "data/reports/$(date +%F)/validation.json"
jq '.performance, .run_id' data/dashboard/latest.json
```

### Evidência pós-mudança (2026-09-14)

O run real `6e18f15424db46c5bcb5f831d0654603`, enfileirado pelo Telegram como
`daily/sweet-daily`, concluiu em `2h23m` com exit `0`. Fila e run-state ficaram
`completed`; as notificações inicial e final foram aceitas. O contrato fechou:
39.830 no pool, 38.113 testados, 1.717 não testados; 18.439 testes frescos,
19.674 de cache; 6.170 válidos frescos + 3.362 cache = 9.532 publicados. A taxa
fresca foi 33,46%, incluindo cache 25,01%, score 100. Como era o primeiro run da
nova coorte, o status correto era `warming_up`. A fase `validate` consumiu cerca
de 95% do tempo total e continua sendo o principal alvo de otimização.

Em 15/09, a full real `6143a26af6bc49c88255db86ee8d59ed` revalidou
39.515 streams sem nenhum cache hit; os 243 não testados eram exatamente DRM
não suportado. O contrato de métricas fechou, mas 7.151 falhas transitórias
(17,99%) excederam o teto de 15%. O gate `enforcing` bloqueou o cutover, manteve
o ponteiro no run diário `371c45ff-6d4d-4423-9187-12b3b49eaa30`, preservou o
cache ativo e notificou a falha e o log no Telegram. Essa é a prova operacional
do comportamento fail-closed; o resultado não deve ser promovido manualmente.

## Resolução DNS (Unbound)

Desde 2026-09-04 os containers resolvem nomes através de um cache DNS próprio,
o serviço `unbound` do compose (IP fixo `172.28.0.53` na subnet `172.28.0.0/16`),
configurado em `deploy/docker/unbound.conf`.

**Motivo:** o pipeline resolve dezenas de milhares de hosts distintos por
execução (`IPTV_WORKERS=32`, preflight em lotes de 10 mil). Sem o cache, o
caminho era `aiohttp → 127.0.0.11 → 127.0.0.53` e o `systemd-resolved` do host —
um stub, não um resolvedor de alto volume — saturava em episódios de
`i/o timeout` que deixavam a máquina inteira sem resolução de nomes.

**Modo de operação:** forward (não recursivo). O firewall do Mullvad bloqueia
UDP/53 a partir das bridges do Docker enquanto "local network sharing" está em
`block`; medido em campo, somente o resolvedor do próprio Mullvad (`10.64.0.1`)
responde. O `unbound.conf` o usa como upstream primário, com `1.1.1.1` e
`9.9.9.9` como fallback para quando a VPN estiver desligada. DNSSEC permanece
ligado. Se o Mullvad mudar essa política, ajustar `forward-addr` no
`unbound.conf`.

**Pontos de atenção:**

- O DNS embutido do Docker (`127.0.0.11`) continua respondendo pelos nomes de
  serviço do compose (`tor`, `control-room`, ...); o `dns: 172.28.0.53` nos
  serviços troca apenas o upstream dele. O `gateway` não herda a âncora e segue
  pelo padrão.
- `IPTV_DNS_NAMESERVERS=auto` (em `deploy/docker/.env`) liga o resolvedor
  assíncrono `aiodns` no lugar do `ThreadedResolver` bloqueante do aiohttp.
  Nunca aponte a variável para `172.28.0.53`: isso burlaria o `127.0.0.11` e
  quebraria os nomes de serviço. Vazio fora do Docker preserva o padrão.
- `aiodns`/`pycares` vivem só em `deploy/docker/requirements-docker.txt` (imagem
  Docker). `requirements-runtime.txt` alimenta o Python portátil dos pacotes
  desktop e não deve receber dependências nativas.
- Builds usam `build.network: host`: com Mullvad ativo, o `resolv.conf` injetado
  nos passos `RUN` de build pode ter 5 nameservers e o glibc só lê os 3
  primeiros (todos bloqueados), derrubando o `pip`. Em rede do host, o Docker
  monta o `resolv.conf` do host e a resolução funciona. A imagem expõe
  `EXPOSE` nenhum e o build é do próprio checkout, sem código de terceiros nos
  `RUN`.

## Concorrência x VPN (limiar medido do link)

Em 2026-09-04, um run full `overpowered` (192 conexões) com a VPN desligada
saturou o roteador e derrubou o DNS de toda a casa (resolved do host com 285
timeouts; Unbound com recursão média de 1,08 s). Um teste controlado de carga
mediu o limiar do link, VPN off:

| Conexões simultâneas | RTT p95 | DNS p95 | Veredito |
|---|---|---|---|
| 32 | 79 ms | 289 ms | confortável |
| 64 | 142 ms | 280 ms | **limiar seguro** |
| 96 | 218 ms | 474 ms | degradando |
| 192 (overpowered) | ~1 s+ | timeouts | derruba a casa |

**Regra de operação:**

- `preset=overpowered` (192 conns): **somente com a VPN ligada** (o túnel
  absorve a carga como fluxo único e o exit do Mullvad faz o trabalho).
- `preset=balanced` (12 workers, timeout 20 s, 24 conexões ativas e batch
  2000): perfil conservador disponível para diagnóstico em qualquer estado da
  VPN; não é mais o default da full.
- `preset=sweet-full` (56w/14s, default da full-validation) e
  `preset=sweet-daily` (16w/18s, default do daily): pontos de equilíbrio
  calibrados nos runs de 2026-09-03/05 — ~91% da cobertura do `balanced` em
  ~57% do tempo (full) e −29% de tempo com a mesma cobertura (daily). Valores
  canônicos em `src/iptv_presets.py`; o 24s do daily virou 18s porque esticava
  a cauda dos ~2k timeouts/run sem recuperar válidos.

### Full-validation com Mullvad ativo: A/B medido (2026-09-17)

O A/B controlado (`65835ed0…` VPN-off vs `26683f1d…` VPN-on, mesmo preset
`sweet-daily`, mesmo pool ~38–39k, zero cache nos dois) confirmou o tunneling
como alavanca de qualidade **e** de tempo:

| Métrica | VPN-off | VPN-on | Δ |
|---|---|---|---|
| Preflight (8 lotes) | 64min (lotes 190–888s) | 33min (lotes 224–262s) | **−48%** |
| **Degrau 32w (run `6bec9e39`)** | — | **2h18m total, 15.809 publicados, transitórios 13,52%, valid_drop 0,02%, QoS excellent 4.116** | **−50% vs 16w** |
| Lote 1 (DNS-bound) | 685,6s | 262,2s | **2,6×** |
| Streams indo para probe ffmpeg | 29.221 | 25.045 | **−14%** (preflight resolveu mais conclusivamente) |
| Transitórios não resolvidos (gate ≤15%) | 20,2% ❌ | **14,44% ✅** | publicado |
| Fase ativa (16w) | ~2h50m (29k probes) | 1h50m (25k probes, 3,8/s) | −40% |
| Recuperação da 2ª passagem | 3.380/10.000 (34%) | 3.724/11.699 (31,8%) | estável |
| Resultado | fail-closed, nada publicado | **15.963 publicados** | — |

**Mecanismo:** com a VPN ligada o tráfego vira fluxo único pelo exit e o link
deixa de ser o gargalo por conexão. O exit `br-sao-wg-202` (São Paulo) foi
escolhido por auto-select = menor RTT desde BH; teto medido do túnel com
Cloudflare-SP: **~360 Mbps agregados** (8 conexões paralelas ≈ 1 conexão — já
no joelho da curva).

**Auto-scaling de workers (2026-09-17):** o runner da full coleta o contexto de
conexão pós-lock e, quando detecta VPN ativa (`vpn.active` ou
`mullvad_exit_ip`), exporta `IPTV_PRESET_WORKERS=32` (ajustável via
`IPTV_PRESET_WORKERS_VPN`). Sem VPN, a calibração original vale — os 192 conns
do overpowered só derrubaram DNS da casa com a VPN **desligada**.

**Escada de concorrência** (um env var por degrau, zero código; plano completo e critérios em `performance-roadmap.md`):
32 (atual) → 64 → parar. Critério para subir: lotes de preflight uniformes
(±10%), `transient_pct` ≤ 14%, válidos ≥ run anterior, tiers de QoS estáveis,
`eagain=0`. **Não saltar para 128**: demanda de banda (~256–512 Mbps para
probes de 2–4 Mbps) encosta/pass do teto de ~360 Mbps → saturação → RTT sobe →
falsos timeouts → transientes sobem e o gate reprova (ou, pior, válidos
perdidos na 1ª run de coorte nova, quando o `valid_drop_pct` ainda não tem
baseline). A telemetria que decide já está no `validation.json`
(`async_http.batch_timings`, `failure_classes`, `host_probe_ranking`) e no
`quality-*.json`.

**Cauda lenta conhecida:** ~3,8k falhas/ run custam ≥6s cada (hosts como
`cdn4.skygo.mn` 19s/falha, `ott-balancer.tvri.go.id` 26s/falha) — ~61min
cumulativos por full. Candidato futuro a "slow lane" (retestar por último com
timeout longo em vez de pagar 18s×URL na 1ª passada). `blocked_hosts.txt` já
cobre os 0%-em-3-runs (38 hosts, ~6,7k URLs poupadas por run).

Mudanças de infraestrutura feitas no mesmo diagnóstico: a rota default do wifi
(`Bitter`) foi pinada com `ipv4.route-metric 600` (o dongle USB, métrica 100,
é o único default — fim do flapping de rota sob check de conectividade falho)
e `net.core.default_qdisc=fq_codel` persistido em `/etc/sysctl.d/90-anti-
bufferbloat.conf`.

**Calibração final do `balanced` (medida com o preflight real, HTTP + ffmpeg):**
o teste puro de HTTP mediu limiar de 64 conns, mas os probes ffmpeg somam
banda de vídeo real além das conexões — 48 conns + 24 ffmpeg ainda inflava o
DNS p95 para 6 s. Configuração final: **24 conns + 12 workers**, estável em
RTT p95 76 ms e DNS p95 262 ms com o run completo em execução.

## HTTPS público via Tailscale Funnel

O gateway escuta somente em loopback. Para expor ao Android com TLS público:

```bash
sudo tailscale funnel --bg 8080
tailscale funnel status
```

Use o hostname `https://<maquina>.<tailnet>.ts.net` e mantenha os mesmos paths:

```text
/p/<PLAYLIST_TOKEN>/playlists/functional.m3u
/p/<PLAYLIST_TOKEN>/dashboard/
/p/<PLAYLIST_TOKEN>/api/vod/*     (GET: Cinema do Hub desktop)
/p/<PLAYLIST_TOKEN>/api/guide     (GET: guia do Hub desktop)
/catalog/api/catalog-snapshot
/catalog/api/catalog-v2/manifest
/catalog/api/catalog-v2/chunks/<id>
/catalog/api/preferences          (GET/POST, bearer do aparelho)
/catalog/api/playback-events      (POST, bearer do aparelho: a reprodução abriu ou não)
/catalog/api/vod/*                (GET: Cinema do app)
/catalog/api/stats                (GET: Estatísticas do app)
/catalog/api/categories           (GET: índice de canais do app)
/catalog/api/channel-groups       (GET: cards com filtros e facetas)
/catalog/api/channel-groups/lookup (GET: cards por chave ou id de fonte, com `country` opcional; favoritos e histórico do app)
/catalog/api/category-brands      (GET: emissoras da categoria)
/catalog/addon/<token>/*          (GET: o catálogo como addon, token do aparelho no caminho)
```

As leituras do app (Cinema, Estatísticas e o índice de canais) são abertas na
LAN (o Hub as lê sem token), mas pelo gateway
o Caddy grava `X-StreamWorks-Gateway: 1` por cima do que vier do cliente, e o
control-room passa a exigir o mesmo bearer do catálogo: os títulos de VOD
trazem URLs de stream com credencial da fonte, e os cards do índice trazem as
URLs das variantes. Operações, aparelhos e o resto
da API não passam pelo gateway.

Nenhuma rota do gateway devolve cookie (`header_down -Set-Cookie`). O
control-room grava o cookie do token de controle para a PWA da LAN e não o
grava em pedido que chega com o cabeçalho do gateway; até a 1.22.1 o 401 do
catálogo saía pelo gateway com esse cookie. Ele não era aceito de volta por
ali (o gateway remove `Cookie` e `X-IPTV-Control-Token` de todo pedido), mas
não devia sair.

Nesta instalação o endpoint público é
`https://archlinux.<tailnet>.ts.net`; o certificado Let's Encrypt e as rotas de
playlist/catálogo foram validados. O catálogo exige
`Authorization: Bearer <IPTV_CATALOG_READ_TOKENS>`. O Hub recuperado já foi
reapontado e os builds Android locais recebem esse endpoint por
`~/.gradle/gradle.properties`; informe o novo token pela tela de credenciais do
app. O Funnel depende
do host ligado; para disponibilidade 24/7, mantenha esta máquina ligada ou mova
somente `gateway`/publicação para o `homesystem`.

### Tailscale e Mullvad ao mesmo tempo

O acesso remoto ao host (Serve na porta 8472, Funnel e SSH) passa pelo
Tailscale, então ligar o Mullvad não pode derrubá-lo. Três peças no host, fora
deste repositório, garantem isso:

- `/etc/systemd/system/tailscaled.service.d/mullvad-split-tunnel.conf`:
  `ExecStartPost=mullvad split-tunnel add $MAINPID`. O `tailscaled` sai do
  túnel, e o plano de controle, o DERP e o UDP direto usam a interface física.
- `/etc/nftables.d/mullvad-tailscale.nft`, carregado por
  `tailscale-mullvad.service`: marca com `ct mark 0x00000f41` e
  `meta mark 0x6d6f6c65` o tráfego de e para `100.64.0.0/10` e
  `fd7a:115c:a1e0::/48` (entrada só via `tailscale0`). Sem isso, a regra 5209
  do Mullvad (antes da 5270 do Tailscale) e o firewall dele descartam o tráfego
  da tailnet. A mesma tabela restaura o `ct mark` que o `CONNMARK` do Tailscale
  corrompe nos pacotes excluídos.
- `mullvad lockdown-mode` desligado e LAN sharing em `allow`.

Validado em 2026-09-29 com o Mullvad conectado (`us-mia-wg-001`): iPhone em 4G
seguiu em conexão direta (28–135 ms) e o `controlplane` respondeu 200. A queda
de 2026-09-28 não foi do Mullvad: a máquina estava numa rede com inspeção TLS
Fortinet (`certificate signed by unknown authority` para
`controlplane.tailscale.com`), que bloqueava o Tailscale antes da VPN subir.

Para testar de longe sem risco de perder o acesso, arme o rollback antes:

```bash
sudo systemd-run --unit=mullvad-rollback --on-active=100 /usr/bin/mullvad disconnect
mullvad connect --wait
tailscale ping -c 3 <peer> && tailscale status
sudo systemctl stop mullvad-rollback.timer   # só se tudo respondeu
```

### Bloqueio de hosts: prazo, custo e canário (AUD-23)

Todo bloqueio em `blocked_hosts.txt` tem prazo (`expira AAAA-MM-DD`) e motivo.
O auto-block já carimbava 14 dias; os bloqueios manuais ficavam para sempre,
com o critério "0 ok em 3 runs" que podia ser defeito do validador. Para dar
prazo aos que não têm (30 dias por padrão):

```bash
streamworks cli hosts-block-ttl --days 30          # só relata
streamworks cli hosts-block-ttl --days 30 --apply  # regrava o arquivo
```

Na data, `expire_blocked_hosts` reabre o host no normalize; se ele seguir
morto, o auto-block o bloqueia de novo. O `normalize.json` traz o custo de
cada bloqueio em `dropped_blocked_by_host` (URLs e canais, os 50 maiores).

No dia 1 de cada mês o job `host-block` roda o canário: uma amostra de cada
host bloqueado passa pelo validador completo, e o resultado fica em
`data/reports/<dia>/blocked-canary.json`. Host que respondeu vira candidato a
desbloqueio no Telegram; nada é desbloqueado sozinho. Fora do dia 1:
`STREAMWORKS_BLOCK_CANARY=1` no job, ou `streamworks cli hosts-block-canary`.

## CI fora do host

Desde 2026-11-30 nenhum job de CI roda nesta máquina: o CI é o GitHub Actions
hospedado ([CI/CD e releases](../ci-cd-release.md)), inclusive o smoke do
emulador Android, que usa o KVM dos runners do GitHub. O serviço
`gitlab-runner` (perfil `ci`), `tools/docker/setup_gitlab_runner.sh` e o
cadastro `streamworks-local-docker-arch` (ID 55895419) no GitLab foram
removidos; o contêiner e a configuração com o token do runner foram apagados
do host. O executor montava o socket Docker do host, o que equivalia a acesso
root para qualquer job — mais um motivo para não reinstalá-lo.

## Limpeza do host

O timer de usuário `streamworks-docker-cleanup` executa
`tools/docker/host_cleanup.sh` diariamente: remove imagens sem tag além das
duas mais novas por repositório e tags `streamworks-local` além das três mais
novas. A imagem em uso pelos contêineres nunca é removida. Use `--dry-run`
para conferir antes. As units ficam em `~/.config/systemd/user/`:

```ini
# streamworks-docker-cleanup.service
[Unit]
Description=Limpeza diária das imagens do backend Docker do StreamWorks

[Service]
Type=oneshot
ExecStart=%h/development/streamworks/tools/docker/host_cleanup.sh
Nice=19
IOSchedulingClass=idle

# streamworks-docker-cleanup.timer
[Timer]
OnCalendar=daily
Persistent=true

[Install]
WantedBy=timers.target
```

## Backup e recuperação

O backup semanal versionado continua criando cópias SQLite consistentes e um tar
das playlists e da configuração mutável em `data/backups`; o primeiro backup
local foi validado após a migração. Além disso, faça snapshot para outro disco:

```bash
rsync -a --delete \
  data/ playlists/ logs/ "$HOME/.local/share/streamworks-docker/config/" \
  /caminho/do/backup/streamworks/
```

Antes de restaurar, pare `scheduler`, `control-room` e `telegram-bot`; restaure
os quatro diretórios e então suba a stack. Não copie arquivos `-wal`/`-shm`
isoladamente enquanto um banco estiver aberto.
