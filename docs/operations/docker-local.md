# StreamWorks local em Docker

Este setup substitui o antigo droplet por uma stack no host Arch Linux e mantém
os dados operacionais recuperados fora da imagem. Ele cobre pipeline agendado,
full-validation, catálogo, playlists, dashboard, Tor opcional, bot Telegram,
gateway HTTP e GitLab Runner com KVM.

## Capacidade validada neste host

- Intel Core i7-1255U, 12 CPUs lógicas;
- 38 GiB de RAM e 4 GiB de swap;
- 628 GiB livres em Btrfs;
- Docker 29.7.2, ffmpeg 9.0.1, Tailscale e `/dev/kvm` disponíveis.

É capacidade muito superior ao droplet antigo (2 vCPU/4 GiB/80 GiB). O
`scheduler` recebe até 10 CPUs/30 GiB. O runner aceita dois jobs simultâneos,
com teto de 5 CPUs/10 GiB por job. Isso corrige a configuração antiga
`concurrent=1` sem estrangular Vitest: três jobs limitados a 3 CPUs causaram
timeouts nos testes de UI durante a validação inicial.

## Pacotes do host

No Arch Linux, o setup usa Docker, Compose, Buildx, Python, OpenSSL, rsync e
Git. Tailscale é necessário somente para a publicação HTTPS:

```bash
sudo pacman -S --needed docker docker-compose docker-buildx python openssl rsync git tailscale
sudo systemctl enable --now docker tailscaled
```

As dependências Python da aplicação, aiohttp, ffmpeg, curl, jq, cron e Tor ficam
dentro da imagem. O
Android Emulator dos jobs recebe `/dev/kvm` sem tornar o runner privilegiado.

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

Nunca versione `.env` nem `runner/config/config.toml`.

## Serviços

| Serviço | Função |
| --- | --- |
| `scheduler` | daily 02:00/14:00, full sábado 06:30, watchdog, backup, retenção, source-health, host-block e status por minuto |
| `control-room` | API de catálogo em rede interna na porta 8472 |
| `gateway` | playlists/dashboard protegidos por token e três rotas read-only do catálogo em `127.0.0.1:8080` |
| `tor` | SOCKS5 interno para o preset Tor; o daily normal continua com saída direta |
| `telegram-bot` | perfil opcional `telegram` |
| `gitlab-runner` | perfil opcional `ci`, executor Docker e `/dev/kvm` |

Comandos operacionais:

```bash
# daily manual sem Telegram
docker compose exec scheduler tools/ci/run_pipeline_remote.sh --no-notify

# full-validation
docker compose exec scheduler tools/ci/run_full_validation_remote.sh

# logs
docker compose logs -f scheduler control-room gateway
 tail -f ../../logs/cron.log

# rebuild após alterar código
docker compose build && docker compose up -d
```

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
/catalog/api/catalog-snapshot
/catalog/api/catalog-v2/manifest
/catalog/api/catalog-v2/chunks/<id>
```

Nesta instalação o endpoint público é
`https://archlinux.taile4d68.ts.net`; o certificado Let's Encrypt e as rotas de
playlist/catálogo foram validados. O catálogo exige
`Authorization: Bearer <IPTV_CATALOG_READ_TOKENS>`. O Hub recuperado já foi
reapontado e os builds Android locais recebem esse endpoint por
`~/.gradle/gradle.properties`; informe o novo token pela tela de credenciais do
app. O Funnel depende
do host ligado; para disponibilidade 24/7, mantenha esta máquina ligada ou mova
somente `gateway`/publicação para o `homesystem`.

## GitLab Runner

O runner antigo `streamworks-local-docker` (ID 54297080) estava `stale`; seu
token não foi recuperado e o cadastro foi removido depois da substituição. A
instalação local criou o runner `streamworks-local-docker-arch` (ID 55895419),
GitLab Runner 19.3.1, online, com tags `ci,kvm` e `run_untagged=false`.

Para recriar o cadastro no futuro, crie um project runner no GitLab com essas
tags, copie o token `glrt-...` e execute:

```bash
GITLAB_RUNNER_TOKEN='glrt-...' tools/docker/setup_gitlab_runner.sh
cd deploy/docker
docker compose --profile ci ps
docker compose --profile ci logs -f gitlab-runner
```

A configuração fica em `deploy/docker/runner/config/config.toml`. O executor usa
o socket Docker do host; isso equivale a acesso root ao host. Aceite somente
jobs do projeto confiável e mantenha branches/tags protegidas para segredos de
release.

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
