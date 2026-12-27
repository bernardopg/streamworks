# Saída da DigitalOcean — análise de viabilidade e plano de migração

> **Documento histórico.** A migração terminou em 2026-11-23. Os scripts do
> droplet citados aqui (`droplet.sh`, `install_cron_remote.sh`,
> `sync_results.sh`, `tools/ci/Caddyfile`) saíram do repositório em 2026-12-27.
> A operação atual está em [Stack Docker](docker-local.md).

> Levantamento feito em 2026-08-26 contra o estado real da conta DO, do
> droplet `streamworks-pipeline` e das duas máquinas do tailnet `<tailnet>.ts.net`.
> Todos os números abaixo vieram de `doctl`, `ssh` e leitura do repositório.

## 1. Situação atual

### 1.1 O que está sendo pago

| Item | Detalhe | Custo |
| --- | --- | --- |
| Droplet `streamworks-pipeline` | `s-2vcpu-4gb`, 80 GB, fra1, Ubuntu 24.04, **status `off`** | $0,035710/h → **~$24,00/mês** |
| 6 snapshots | 6,58 + 7,27 + 10,64 + 10,64 + 21,51 + 23,10 = **79,74 GiB** @ $0,06/GiB | **~$4,78/mês** |
| Reserved IPs | nenhum | $0 |
| **Total** | | **~$28,8/mês ≈ $346/ano ≈ R$ 1.870/ano** |

Fatura MTD em 26/08 às 06:12 UTC: **$27,33**. Bate com a conta acima.

### 1.2 🔴 Achado crítico #1 — desligar o droplet NÃO para a cobrança

`tools/ci/droplet.sh` documenta o comando `stop` como:

```
stop — desliga o droplet (para de cobrar, dados preservados)
```

**Isso está errado.** A documentação oficial da DO é explícita:

> *"Droplets that are powered down but not destroyed. Droplets incur charges for
> as long as they remain on the platform, even if they are powered down. To stop
> these charges, destroy the Droplets."*
> — [docs.digitalocean.com](https://docs.digitalocean.com/support/i-dont-recognize-a-charge-on-my-invoice/)

E na referência do próprio `doctl compute droplet-action power-off`:

> *"Droplets that are powered off are still billable. To stop incurring charges
> on a Droplet, destroy it."*

O droplet foi desligado hoje (`power_off` concluído em **2026-08-26 10:08:30 UTC**)
e **continua faturando $24/mês integralmente**. Disco, CPU, RAM e IP seguem
reservados. Só `destroy` interrompe a cobrança.

**Ação corretiva no repo:** corrigir o texto de `stop` em `tools/ci/droplet.sh`
(duas ocorrências: bloco de comentário do cabeçalho e `usage()`), e a mensagem
de `cmd_stop` (`"✓ Droplet desligado. Disk e snapshot são preservados."` — hoje
precedida por `"para de cobrar compute"`). Também vale ajustar `cmd_cost`, que
projeta custo mas não menciona os ~$4,78/mês de snapshots.

### 1.3 🔴 Achado crítico #2 — conta com status `locked`

```
doctl account get
User Email                    Team         Droplet Limit   Status
bernardopgomes@hotmail.com    Be Bitter    3               locked
```

E `doctl compute volume list` retorna `403 You are not allowed to perform this operation`.

Duas hipóteses, com implicações muito diferentes:

- **(a) Conta suspensa pela DO** (cobrança recusada / revisão antifraude). Nesse
  cenário há **risco real de perda dos snapshots e do disco** se a suspensão
  evoluir para encerramento. Isso torna o backup **urgente**, não opcional.
- **(b) Token de API com escopo restrito** (sem `volume:read`), e `locked` sendo
  um artefato de leitura do campo. O `power_off` de hoje às 10:08 UTC foi aceito
  pela API, o que sugere que operações de escrita em droplet **ainda funcionam**.

**Este é o portão #0 do plano.** Antes de qualquer outra coisa, abrir o painel da
DO e confirmar qual dos dois casos é o real. Se for (a), o prazo de retenção
antes da destruição de recursos costuma ser curto.

### 1.4 Carga de trabalho real do droplet

Não é "um servidor", são **quatro responsabilidades distintas** com perfis de
recurso opostos:

| # | Responsabilidade | Origem | Perfil |
| --- | --- | --- | --- |
| 1 | **Pipeline de validação** — `run_pipeline_remote.sh` 02:00 e 14:00, full-validation sábado 06:30 | `install_cron_remote.sh` | **Pesado**: preset `overnight` = 8 workers ffmpeg concorrentes, timeout 60 s, probe ativo 30 s |
| 2 | **Publicação HTTPS** — playlists + dashboard estático | `tools/ci/Caddyfile` | **Leve**: `file_server` sobre 59 MB |
| 3 | **API de catálogo** — 3 rotas read-only proxy p/ `127.0.0.1:8472` | `Caddyfile` + `control_room_server.py` | **Médio**: Python residente + `catalog.db` de 507 MB |
| 4 | **Bot Telegram + cron auxiliar** — watchdog, retenção, source-health, heartbeat 1/min | `install_cron_remote.sh` | **Leve** |

O consumidor externo do (2) e (3) é o **app Android**, que aponta para
`https://104-248-36-113.sslip.io/catalog`. Ou seja: (2) e (3) **precisam de
uptime 24/7 e HTTPS público**; (1) e (4) não precisam de nenhum dos dois.

Essa assimetria é a chave da solução.

---

## 2. Inventário de capacidade

| | **droplet** (fra1) | **archinho** (200.169.1.50) | **homesystem** (177.116.1.140) |
| --- | --- | --- | --- |
| CPU | 2 vCPU | **12 threads** | **Intel Atom N455** — 1 core / 2 threads @ 1,66 GHz (2010) |
| RAM | 4 GB | **38 GB** (29 GB disp.) | **942 MB** (169 MB disp.) + 4 GB swap (618 MB já em uso) |
| Disco livre | 80 GB total | **455 GB** (btrfs) | 389 GB |
| Uptime | — | **15 min** — desktop, reinicia | **22 dias** — sempre ligado |
| ffmpeg | sim | **n9.0.1** | **ausente** |
| Docker | — | — | **29.7.2**, 6 containers ativos |
| Rede | IP público + HTTPS | atrás de NAT doméstico | atrás de NAT doméstico |

⚠️ **archinho e homesystem estão em redes/locais diferentes** (200.169.1.50 vs
177.116.1.140). Não são a mesma LAN — só se enxergam via Tailscale.

### 2.1 Resposta direta: o homesystem consegue rodar o pipeline?

**Não.** E não é por pouco.

1. **RAM.** O preset `overnight` roda **8 ffmpeg simultâneos**. O código já
   documenta que mesmo **4 GiB não bastavam**:

   > `src/iptv_pipeline.py:429` — *"Streams malformados podem induzir o decoder a
   > reservar centenas de MiB. No droplet de 4 GiB isso já fez vários ffmpeg e o
   > processo Python serem mortos pelo OOM killer."*

   O mitigador atual é `IPTV_FFMPEG_MEMORY_LIMIT_MIB=640` por probe. Com 8 workers
   isso é um teto de ~5 GB. O homesystem tem **169 MB livres**.

2. **O homesystem já está lotado.** Rodam nele: `homeassistant`, `esphome`,
   `portainer`, `mosquitto`, `filebrowser`, `uptime-kuma`, `fail2ban`, `dockerd`,
   `containerd`. Já usa 618 MB de swap em repouso. Colocar o pipeline ali
   provavelmente derruba o Home Assistant.

3. **CPU.** O Atom N455 é single-core de 2010, sem AES-NI. Mesmo que a validação
   seja majoritariamente I/O-bound, o parsing de manifests e a decodificação
   ficariam ordens de grandeza mais lentos. A janela das 02:00 não fecharia antes
   da das 14:00.

4. **Teto de hardware.** O N455 suporta no máximo 2 GB de RAM por especificação
   Intel. Nem investindo dinheiro o problema se resolve.

**Conclusão:** homesystem serve como **camada de publicação** (responsabilidades
2, 3 e 4), nunca como camada de cálculo.

### 2.2 archinho consegue rodar o pipeline?

**Sim, com folga.** 12 threads e 38 GB de RAM contra 2 vCPU / 4 GB do droplet —
é um upgrade de ~6x em CPU e ~9x em RAM. ffmpeg n9.0.1 já instalado. Espaço em
disco sobrando (455 GB livres para ~25 GB de payload).

O único problema do archinho é **não ser 24/7** (uptime de 15 min no momento da
análise). Mas o pipeline não precisa ser 24/7 — precisa rodar em duas janelas
diárias. Isso é resolvível com `systemd` timers + `Persistent=true`, que
executam a janela perdida no próximo boot.

---

## 3. Veredito de viabilidade

**Sim, é possível chegar a custo recorrente faturado zero.** Mas não com o
desenho "mover tudo para uma máquina". O desenho correto é **separar cálculo de
publicação**, porque as duas metades têm requisitos incompatíveis e cada máquina
atende exatamente uma delas.

### 3.1 Arquitetura recomendada

```
┌──────────────────────────────────────────────────────────────┐
│ archinho — 12 threads / 38 GB          (CÁLCULO, sob demanda)│
│                                                              │
│  systemd timer 02:00 / 14:00  →  streamworks cli daily        │
│  systemd timer sáb 06:30      →  full-validation              │
│  ffmpeg n9.0.1, 8+ workers (pode subir para 16)              │
│                                                              │
│         └─ ao fim: rsync artefatos ──┐                       │
└──────────────────────────────────────┼───────────────────────┘
                                       │ Tailscale (WireGuard)
┌──────────────────────────────────────▼───────────────────────┐
│ homesystem — Atom / 942 MB              (PUBLICAÇÃO, 24/7)   │
│                                                              │
│  ~/streamworks/publish/   ← playlists (59 MB) + dashboard     │
│                             + chunks de catálogo pré-gerados  │
│                                                              │
│  tailscale funnel --https=443  (file server, RAM ≈ 0)        │
│           ↓                                                  │
│  https://homesystem.<tailnet>.ts.net/...   ← app Android      │
│  TLS Let's Encrypt automático, sem abrir porta no roteador   │
└──────────────────────────────────────────────────────────────┘
```

**Por que Tailscale Funnel:**

- Já está instalado e autenticado nas duas máquinas (tailnet `<tailnet>.ts.net`).
- Incluso no plano **Personal, $0 "free forever"** — Funnel está marcado como
  disponível [para todos os planos](https://tailscale.com/docs/features/tailscale-funnel).
- Fornece **HTTPS público com certificado válido**, resolvendo o requisito do
  app Android sem domínio próprio e sem port-forward (ambas as máquinas estão
  atrás de NAT).
- `tailscale funnel /caminho/para/dir` serve arquivos **diretamente**, sem Caddy.
  Num host com 169 MB livres, eliminar um reverse proxy não é detalhe.

**Limitações do Funnel a respeitar** (da doc oficial):
- só portas `443`, `8443`, `10000`;
- só nomes sob `<tailnet>.ts.net` — a URL **muda**, exigindo reconfiguração do
  endpoint no app Android;
- *"non-configurable bandwidth limits"* — a DO entregava 4 TB/mês; o Funnel não
  publica número. Para 59 MB de playlists e poucos clientes, deve ser irrelevante,
  mas é uma **incógnita a medir**, não a assumir.

### 3.2 Alternativas de publicação (fallback)

| Opção | Custo | Prós | Contras |
| --- | --- | --- | --- |
| **A. Tailscale Funnel** *(recomendada)* | $0 | já instalado; HTTPS automático; sem NAT | URL `ts.net`; banda não documentada; beta |
| **B. Cloudflare Tunnel** | $0 (+ ~$10/ano domínio) | banda generosa; domínio próprio; maduro | exige domínio pago → não é custo zero |
| **C. GitLab Pages** | $0 | o projeto já vive no GitLab; 1 GB free; CDN | só estático (mata a rota 3 de catálogo); publicação via CI |
| **D. Hostinger** (`hostinger-bebitter`) | $0 marginal | já é pago; domínio real; 24/7 | ⚠️ **hospedagem compartilhada** — ver Anexo A: viola ToS e arrisca 4 domínios |

**Recomendação:** A como principal. **D foi investigada e reprovada** — ver
[Anexo A](#anexo-a--análise-da-hostinger-compartilhada). Como plano B fica
**B (Cloudflare Tunnel)**, ao custo de ~$10/ano de domínio.

### 3.3 Sobre "custo zero" — a ressalva honesta

O custo **faturado** vai a zero. O custo **de energia** não:

- **homesystem** (Atom, ~15 W): ~11 kWh/mês ≈ **R$ 10/mês** — mas já está ligado
  24/7 hoje. Custo marginal ≈ **R$ 0**.
- **archinho** rodando 24/7 (~70 W idle): ~50 kWh/mês ≈ **R$ 45/mês ≈ $8/mês**.
  Por isso o plano mantém o archinho **sob demanda** (só nas janelas do pipeline),
  e não como servidor permanente. Nas ~4 h/dia de pipeline o custo marginal cai
  para ~R$ 8/mês.

Mesmo no pior caso, sai de **R$ 155/mês** (DO) para **~R$ 10/mês** de energia.

---

## 4. Plano de execução

### Fase 0 — Destravar e proteger (fazer HOJE)

| # | Ação | Comando / onde |
| --- | --- | --- |
| 0.1 | Abrir o painel DO e descobrir por que a conta está `locked` | cloud.digitalocean.com/account |
| 0.2 | Se for suspensão por pagamento: regularizar **antes** de tentar o backup | — |
| 0.3 | Confirmar que o token `doctl` tem escopo completo | recriar em API → Tokens se necessário |
| 0.4 | Validar que ainda dá para ligar o droplet | `doctl compute droplet-action power-on 584349055 --wait` |

**Não avance sem o 0.4 verde.** Todo o resto depende de conseguir ler o disco.

### Fase 1 — Backup seletivo e verificável

> 🔴 **Os 6 snapshots na DO não são backup.** Snapshot da DO **só restaura
> para outro droplet da DO** — não há download para fora da plataforma. Se a
> conta `locked` for encerrada, os 79,74 GiB viram zero. Eles custam $4,78/mês
> e **não protegem a migração**.

**Você não precisa dos ~25 GB.** A imagem inteira é quase toda SO, `.venv` e
pacotes — tudo reproduzível. O que importa é **estado mutável que só existe no
droplet**, e ele cabe em ~600 MB. Os dois arquivos mais críticos têm alguns KB.

#### Tier 1 — 🔴 Insubstituível (KB — pegar primeiro)

| Arquivo | Por que só existe no droplet |
| --- | --- |
| `config/sources.txt` | `droplet.sh deploy` **exclui** este arquivo do rsync. `merge_mutable_config.py:74` garante que o deploy *nunca* reativa quarentena — o fluxo é mão única (repo → droplet). A quarentena acumulada nunca voltou |
| `config/blocked_hosts.txt` | Idem. `host_block_remote.sh` roda **diariamente às 20:00** auto-bloqueando hosts em colapso. O repo tem 22 linhas de 2026-08-13; o droplet acumulou ~13 dias a mais |
| `.env` | `TELEGRAM_BOT_TOKEN`, `PLAYLIST_TOKEN`, `IPTV_CATALOG_READ_TOKENS` |

**Custo de perder:** o auto-block e a quarentena se re-aprendem sozinhos
(`IPTV_SOURCE_FAILURE_STREAK=2`, ciclo semanal), mas levam **~2 a 4 semanas**
validando hosts mortos de novo. Não é catastrófico — é desperdício evitável por
alguns KB.

#### Tier 2 — 🟠 Caro de refazer (~600 MB)

| Arquivo | Estado local | Delta |
| --- | --- | --- |
| `data/validation_cache.db` | **2026-07-30** (48 MB) | ~27 dias defasado. Perder = uma full-validation do zero |
| `data/catalog.db` | 2026-08-24 (507 MB) | 2 dias |
| `data/reports/` + `dashboard/latest.json` | 2026-08-23 | É o **marco pré-migração** citado em 5.5.3 |

#### Tier 3 — 🟢 Dispensável (~24 GB)

SO, `.venv`, pacotes apt (reproduzíveis) · `Caddyfile`, `*.service`, cron
(**todos versionados no repo**) · `playlists/archive` (4,4 GB já locais) · logs.

#### Execução

```bash
# 1.1 — snapshot de segurança ANTES de mexer (rede de proteção na própria DO)
doctl compute droplet-action snapshot 584349055 \
  --snapshot-name "streamworks-pre-migracao-$(date +%Y%m%d)" --wait

# 1.2 — ligar e esperar SSH
tools/ci/droplet.sh start

# 1.3 — TIER 1 primeiro: segundos, e é o que não se recupera
DEST=~/backups/droplet-$(date +%Y%m%d)
mkdir -p "$DEST/tier1"
rsync -azP streamworks-do:/opt/streamworks/config/sources.txt \
           streamworks-do:/opt/streamworks/config/blocked_hosts.txt \
           streamworks-do:/opt/streamworks/.env  "$DEST/tier1/"

# Compare com o repo para ver quanto estado foi aprendido lá
diff <(sort config/blocked_hosts.txt) <(sort "$DEST/tier1/blocked_hosts.txt") | head

# 1.3b — TIER 2: ~600 MB, poucos minutos
mkdir -p "$DEST/tier2"
rsync -azP streamworks-do:/opt/streamworks/data/validation_cache.db \
           streamworks-do:/opt/streamworks/data/catalog.db  "$DEST/tier2/"
rsync -azP streamworks-do:/opt/streamworks/data/reports/      "$DEST/tier2/reports/"
rsync -azP streamworks-do:/opt/streamworks/data/dashboard/latest.json "$DEST/tier2/"

# 1.3c — OPCIONAL: imagem completa, só se quiser arquivo histórico (~25 GB, 1h+)
# rsync -azP --info=stats2 streamworks-do:/opt/streamworks/ "$DEST/opt-streamworks/"

# 1.4 — configuração de sistema fora de /opt
rsync -azP streamworks-do:/etc/caddy/           "$DEST/etc-caddy/"
rsync -azP streamworks-do:/etc/systemd/system/streamworks-*.service "$DEST/systemd/"
ssh streamworks-do 'crontab -l'                 > "$DEST/crontab.txt"
ssh streamworks-do 'systemctl list-units --type=service --state=running --no-legend' \
                                                > "$DEST/services.txt"
ssh streamworks-do 'dpkg --get-selections'      > "$DEST/pacotes.txt"

# 1.5 — SEGREDOS: .env vem dentro de /opt/streamworks, confira que chegou
#         (TELEGRAM_BOT_TOKEN, PLAYLIST_TOKEN, IPTV_CATALOG_READ_TOKENS)
test -f "$DEST/opt-streamworks/.env" && echo "OK: .env capturado"

# 1.6 — VERIFICAR antes de destruir qualquer coisa
du -sh "$DEST"
sha256sum "$DEST/opt-streamworks/data/catalog.db"
ssh streamworks-do 'sha256sum /opt/streamworks/data/catalog.db'   # devem bater
```

**Volume esperado:** o snapshot mais recente tem 23,10 GiB *incluindo o SO*.
O payload de aplicação deve ficar em **~20–25 GB** (`data/` + `playlists/`,
comparável aos 13 G + 4,9 G que já existem localmente). Cabe folgadamente nos
455 GB livres do archinho. Transferência fra1→BR: **~45 min a 1h30**.
A franquia de 4 TB do droplet cobre isso sem overage.

> ⚠️ Guarde `.env` fora do Git. `.gitignore` já cobre, mas o backup vai para
> `~/backups/`, não para o checkout.

### Fase 2 — Reconstruir o cálculo no archinho

```bash
# 2.1 — restaurar estado
rsync -a ~/backups/droplet-AAAAMMDD/opt-streamworks/data/      ~/iptv/data/
rsync -a ~/backups/droplet-AAAAMMDD/opt-streamworks/playlists/ ~/iptv/playlists/
# config/sources.txt e config/blocked_hosts.txt vivem no droplet e sofrem
# mutação por quarentena semanal e pelo /blockhosts do bot — restaure a versão
# do droplet, NÃO a do repositório.

# 2.2 — .env local a partir do backup do droplet
cp ~/backups/droplet-AAAAMMDD/opt-streamworks/.env ~/iptv/.env

# 2.3 — aproveitar o hardware maior (o droplet era limitado a 8 workers/4 GB)
#        archinho tem 12 threads e 38 GB: dá para subir
#        IPTV_FFMPEG_MEMORY_LIMIT_MIB pode voltar a folgar

# 2.4 — substituir cron do droplet por systemd timers com Persistent=true,
#        para que a janela perdida com a máquina desligada rode no próximo boot
```

**Tradução do cron para timers** (de `install_cron_remote.sh`):

| Cron atual (TZ Europe/Berlin) | Timer equivalente |
| --- | --- |
| `0 2 * * *` e `0 14 * * *` → `run_pipeline_remote.sh` | `streamworks-daily.timer`, `Persistent=true` |
| `30 6 * * 6` → full-validation | `streamworks-full.timer` |
| `0 9,21 * * *` → watchdog | `streamworks-watchdog.timer` |
| `0 4 * * *` → retenção | `streamworks-retention.timer` |
| `0 11 * * 0` → backup_state | `streamworks-backup.timer` |
| `30 5 * * 5` → source-health | `streamworks-source-health.timer` |
| `0 20 * * *` → host-block | `streamworks-hostblock.timer` |
| `* * * * *` → `publish_status.py` | **descartar** — heartbeat de 1/min existia para monitorar máquina remota |

⚠️ Revisar o `CRON_TZ=Europe/Berlin`. Fazia sentido para um droplet em Frankfurt.
No Brasil, decidir se as janelas devem seguir horário local (madrugada real) ou
manter Berlim por causa da correlação histórica das métricas em
`docs/operations/observability.md`.

### Fase 3 — Publicação no homesystem

```bash
# 3.1 — destino
ssh homesystem 'mkdir -p ~/streamworks/publish'

# 3.2 — habilitar Funnel (abre browser para aprovar 1x; grava nodeAttr na ACL)
ssh homesystem 'tailscale funnel --bg --https=443 /home/homesystem/streamworks/publish'

# 3.3 — no fim de cada pipeline no archinho, empurrar os artefatos
rsync -az --delete ~/iptv/playlists/current/ homesystem:~/streamworks/publish/playlists/
rsync -az --delete ~/iptv/data/dashboard/    homesystem:~/streamworks/publish/dashboard/
```

**Ponto em aberto que precisa de decisão de engenharia:** a rota `/catalog` do
`Caddyfile` faz `reverse_proxy` para o `control_room_server.py` em
`127.0.0.1:8472` — não é arquivo estático. Duas saídas:

- **(a) Pré-renderizar** `catalog-snapshot`, `catalog-v2/manifest` e os
  `catalog-v2/chunks/*` como arquivos estáticos no fim do pipeline, e servir
  tudo pelo file server do Funnel. **RAM adicional no homesystem: ~0.**
  Os chunks já são endereçados por `run_id` imutável
  (`control_room_server.py:146`), o que favorece muito essa abordagem.
  ✅ **Preferível.**
- **(b) Rodar o Control Room no homesystem.** Python residente + `catalog.db` de
  507 MB num host com 169 MB livres. **Alto risco de OOM** e de derrubar o Home
  Assistant. ❌ Evitar.

Investigar a viabilidade de (a) é a **tarefa técnica de maior valor** deste plano
— é ela que decide se o homesystem aguenta o papel.

### Fase 4 — Reapontar o app Android

O endpoint sai de `https://104-248-36-113.sslip.io/catalog` para
`https://homesystem.<tailnet>.ts.net/catalog`. Conferir `docs/platforms/android.md`
e `docs/catalog-auth-v2.md`. Preservar `IPTV_CATALOG_READ_TOKENS` e
`PLAYLIST_TOKEN` do `.env` — os caminhos com token continuam sendo o modelo de
autorização.

**Manter o droplet ligado durante esta fase** para poder comparar as respostas
das duas origens lado a lado.

### Fase 5 — Corte

Só depois de **um ciclo completo verde** (um `daily` das 02:00 + um das 14:00 +
uma full-validation de sábado rodando no archinho, com o app Android consumindo
do homesystem):

```bash
# 5.1 — snapshot final de arquivamento
doctl compute droplet-action snapshot 584349055 \
  --snapshot-name "streamworks-final-$(date +%Y%m%d)" --wait

# 5.2 — DESTRUIR o droplet (isto, e só isto, para os $24/mês)
doctl compute droplet delete 584349055

# 5.3 — apagar os snapshots antigos (isto para os $4,78/mês)
#        os 6 atuais somam 79,74 GiB; considere manter só o final por 1–2 meses
doctl compute snapshot delete 237062466 237063087 237217581 237217590 238993598 240674828

# 5.4 — confirmar conta zerada
doctl compute droplet list && doctl compute snapshot list && doctl balance get
```

> Manter o snapshot final por 1–2 meses custa ~$1,40/mês e é um seguro barato.
> Depois disso, apagar também.

---

## 5. Riscos

| Risco | Sev. | Mitigação |
| --- | --- | --- |
| Conta `locked` evoluir e levar os snapshots junto | **Alta** | Fase 0 hoje; backup por `rsync` antes de qualquer outra coisa |
| Destruir o droplet antes de validar a nova stack | **Alta** | Fase 5 só após um ciclo completo verde; snapshot final antes do delete |
| Perder `.env` (tokens Telegram/playlist/catálogo, irrecuperáveis) | **Alta** | Passo 1.5 verifica explicitamente; guardar fora do Git |
| `control_room_server` não caber no homesystem | **Média** | Pré-renderizar chunks estáticos (opção 3.a); fallback = Hostinger |
| Banda do Funnel insuficiente / beta instável | **Média** | Medir antes do corte; fallback = Hostinger ou Cloudflare Tunnel |
| archinho desligado na janela do pipeline | **Média** | `Persistent=true` nos timers |
| Sobrescrever `sources.txt` / `blocked_hosts.txt` mutados no droplet | **Média** | Restaurar a versão do droplet, não a do repo (ver 2.1) |
| IP residencial dinâmico | **Baixa** | Funnel não depende de IP fixo — sai por relay Tailscale |

---

## 5.5 Balanço — o que se perde e o que se ganha

> Decisão tomada: **archinho (cálculo) + homesystem (publicação)**.
> Esta seção registra o trade-off com honestidade, para que nenhuma perda
> apareça como surpresa depois do corte.

### 5.5.1 🔴 O que você PERDE

| # | Perda | Sev. | Detalhe concreto | Mitigação |
| --- | --- | --- | --- | --- |
| 1 | **Redundância de energia e internet** | 🔴 Alta | O droplet tinha energia e rede redundantes de datacenter. Em casa, queda de luz ou do provedor = pipeline parado **e** playlists fora do ar | Nobreak no homesystem (~R$ 300, one-time). O archinho pode perder a janela sem prejuízo permanente |
| 2 | **Uptime 24/7 do cálculo** | 🟠 Média | archinho é desktop — uptime observado: **15 min**. As janelas 02:00/14:00 podem ser perdidas | `systemd` timer com `Persistent=true` roda a janela perdida no próximo boot — mas **atrasada**, não no horário |
| 3 | **Baseline de validação de Frankfurt** | 🟠 Média | Toda a série histórica de `observability.md` foi medida do fra1. Do Brasil, latência, rotas e geo-bloqueio mudam — as taxas **vão mudar** | Recalibrar `IPTV_HEALTH_VALID_WARN_PCT=8` e `CRITICAL_PCT=15`, que senão disparam alarme falso na primeira semana |
| 4 | **IP fixo e reputação de datacenter** | 🟠 Média | `104.248.36.113` era estável. IP residencial é dinâmico e algumas fontes tratam faixas residenciais de forma diferente | Funnel não depende de IP fixo. Efeito nas fontes só se mede rodando |
| 5 | **Isolamento do workload** | 🟠 Média | O droplet era dedicado. Agora o pipeline divide o archinho com seu trabalho (builds, testes) e o homesystem serve junto com o **Home Assistant** | `nice`/`ionice` no pipeline; publicação estática mantém o homesystem em ~0 de RAM extra |
| 6 | **URL estável e Caddy próprio** | 🟠 Média | Sai `sslip.io` + Caddy; entra `homesystem.<tailnet>.ts.net`. Funnel é **beta**, só portas 443/8443/10000, com *"non-configurable bandwidth limits"* não publicados | Medir antes do corte; fallback Cloudflare Tunnel (~$10/ano de domínio) |
| 7 | **Snapshot em um comando** | 🟢 Baixa | `doctl ... snapshot` fazia backup completo da máquina | `backup_state.sh` já existe; btrfs no archinho tem snapshot nativo |
| 8 | **SLA de 99,9% e suporte** | 🟢 Baixa | Havia SLA formal da DO | Na prática quem operava já era você; o suporte nunca entrou no loop |
| 9 | **Banda de 1 Gbps / 4 TB** | 🟢 Baixa | Upload do homesystem medido: **11,3 MB/s (~90 Mbps)** | Sobra: as playlists são 59 MB e os clientes são poucos |

### 5.5.2 🟢 O que você GANHA

| # | Ganho | Magnitude | Detalhe concreto |
| --- | --- | --- | --- |
| 1 | **Fim do gasto recorrente** | **~R$ 1.780/ano** | R$ 148/mês → ~R$ 10/mês de energia marginal |
| 2 | **CPU** | **6×** | 2 vCPU → 12 threads |
| 3 | **RAM** | **9,5×** | 4 GB → 38 GB |
| 4 | **Disco livre** | **5,7×** | 80 GB totais → 455 GB livres |
| 5 | **Fim dos OOM kills** | — | `iptv_pipeline.py:429` documenta ffmpeg e Python mortos pelo OOM killer com 4 GiB. Com 38 GB o problema deixa de existir; `IPTV_FFMPEG_MEMORY_LIMIT_MIB=640` pode relaxar |
| 6 | **Paralelismo maior** | 8 → 16+ workers | O preset `overnight` foi calibrado para 2 vCPU. A full-validation semanal pode cair para uma fração do tempo |
| 7 | **Fim do risco de conta bloqueada** | 🔴→✅ | Sua conta DO está **`locked` agora**. Infra própria remove o poder de um terceiro desligar tudo |
| 8 | **Deploy instantâneo** | — | archinho é a máquina de desenvolvimento. O código roda onde é editado — sem `rsync`, sem smoke test remoto, sem drift |
| 9 | **Menos complexidade estrutural** | — | Some o `sync_results.sh` e toda a lógica de reescrever caminho absoluto `/opt/streamworks` (`control_room_server.py:1218`, `test_control_room_snapshot_resolution.py`) |
| 10 | **Snapshots locais ilimitados** | — | Hoje 79,74 GiB de snapshot custam $4,78/mês. Em 455 GB livres, custam zero |
| 11 | **Validação mais fiel ao usuário** | — | O app Android é usado **no Brasil**. Validar de Frankfurt media "o que Frankfurt alcança"; validar do Brasil mede o que o usuário real vive |
| 12 | **Sem exposição cambial** | — | Fim da cobrança em USD e do risco de dólar |
| 13 | **Monitoramento já instalado** | — | O homesystem já roda `uptime-kuma` e `fail2ban` |

### 5.5.3 ⚠️ O item 3 merece atenção especial

A mudança de Frankfurt para o Brasil aparece **nas duas colunas** — e isso não
é contradição:

- **Perda:** a série histórica perde comparabilidade. Os limiares de saúde foram
  calibrados contra a realidade de rede europeia e podem disparar alarme falso.
- **Ganho:** o catálogo passa a ser validado da mesma perspectiva de rede do
  público que o consome. Um stream que só responde bem da Europa era marcado
  como válido e chegava quebrado no celular do usuário brasileiro.

**Na prática:** espere um degrau nas métricas no primeiro run e **não o trate
como regressão**. Guarde o último `daily.json` do droplet como marco antes de
cortar, para poder comparar as duas perspectivas conscientemente.

### 5.5.4 Veredito

| | Perde | Ganha |
| --- | --- | --- |
| **Natureza** | Garantias de infraestrutura terceirizada | Capacidade, controle e custo |
| **Severidade real** | 1 alta, 5 médias, 3 baixas | 13 itens, dois deles estruturais |
| **Reversível?** | Sim, até a Fase 5 | — |

A única perda de severidade alta — **redundância de energia e rede** — se
resolve por ~R$ 300 de nobreak. Todas as outras são médias ou baixas e têm
mitigação conhecida.

Do outro lado, dois ganhos são **estruturais, não incrementais**: o fim dos OOM
kills (limitação real de qualidade do pipeline) e o fim da dependência de uma
conta que **está bloqueada neste momento**.

---

## 6. Resultado esperado

| | Antes | Depois |
| --- | --- | --- |
| Custo faturado | **~$28,8/mês** ($346/ano) | **$0** |
| Energia (marginal) | $0 | ~R$ 8–10/mês |
| CPU do pipeline | 2 vCPU | **12 threads** (~6x) |
| RAM do pipeline | 4 GB (com OOM kills) | **38 GB** (~9x) |
| Uptime da publicação | 24/7 | 24/7 (homesystem, 22 dias de uptime) |
| HTTPS público | sslip.io + Caddy/LE | `ts.net` + Funnel/LE |
| Disco | 80 GB | 455 GB livres |

**Economia: ~R$ 1.870/ano**, com pipeline mais rápido do que era na DO.

---

## 7. Próximos passos imediatos

1. **Descobrir por que a conta DO está `locked`** — bloqueia todo o resto.
2. **Corrigir a documentação de `stop` em `tools/ci/droplet.sh`** — a afirmação
   "para de cobrar" é falsa e é o motivo de o droplet estar desligado *e*
   faturando neste momento.
3. **Rodar a Fase 1 (backup)** assim que o item 1 estiver resolvido.
4. **Investigar a pré-renderização estática do catálogo** — decide se a
   arquitetura recomendada fecha.

---

## Anexo A — Análise da Hostinger compartilhada

> Investigado em 2026-08-26 por SSH direto em `hostinger-bebitter`.
> **Veredito: não serve para hospedar o StreamWorks.** Nem completo, nem parcial.

### A.1 O produto é hospedagem compartilhada, não VPS

```
hostname : br-asc-web1841.main-hosting.eu
usuário  : u762591502  (uid 762591502, sem root)
kernel   : 5.14.0-611.42.1.el9_7  (CloudLinux)
CageFS   : ATIVO  (~/.cagefs, /usr/bin/cagefs_enter.proxied)
```

⚠️ **Cuidado com os números aparentes.** `nproc` retorna **64** e `free -h`
mostra **502 GB de RAM** — mas isso é o **servidor físico inteiro** (AMD EPYC
9354P), compartilhado entre centenas de clientes. O `df` mostra o volume de
21 TB da máquina, não uma cota sua. Nada disso é seu.

O Hosting Agreement confirma que o que vale são limites de plano invisíveis pelo
shell:

> *"All Hosting plans... are subject to the following (but not limited)
> limitations: Inode count, Database size, **CPU power, amount of RAM, Entry
> Processes, Active Processes**."*

### A.2 O que existe e o que não existe

| Recurso | Estado | Impacto |
| --- | --- | --- |
| **ffmpeg / ffprobe** | ❌ ausente | 🔴 **é o núcleo da validação** |
| **Python (PATH)** | ❌ ausente | 🔴 todo o backend é Python |
| Python 3.11.14 | ⚠️ existe em `/opt/alt/python311/`, venv e pip funcionam | contorno possível |
| `systemd` | ❌ ausente | sem serviços (Control Room, bot) |
| `docker` | ❌ ausente | sem containers |
| `crontab` | ❌ ausente no shell | cron só pelo hPanel (limite 400) |
| `gcc` / `make` | ❌ ausentes | não compila dependências nativas |
| `xz` | ❌ ausente | nem descompacta tarballs padrão |
| root | ❌ | nada de portas privilegiadas, Caddy, TLS próprio |
| PHP 8.2.30, `bun` 1.3.14, git, rsync, curl | ✅ | ambiente é **web-only** |

### A.3 Testes práticos executados

1. **Binário estático roda?** ✅ Sim — subi um ffmpeg estático (johnvansickle
   7.0.2) e ele executou **na home**. `/tmp` está montado `noexec`
   (`Permission denied`), mas `~/` não.
2. **Probe real de stream?** ✅ Sim — `ffprobe` contra um HLS público retornou
   `aac,audio` / `h264,video` corretamente.
3. **Saída de rede?** ✅ Liberada (`curl` externo funciona).
4. **Daemon sobrevive à desconexão?** ✅ Sim, ao menos por minutos.
5. **Enforcement de recursos?** ⚠️ **A sessão SSH caiu** durante a descompressão
   de um `.xz` de 40 MB em Python. O trabalho terminou, mas a conexão foi
   derrubada — indício (não prova) de LVE cortando consumo de CPU.

**Conclusão técnica:** com esforço, *daria* para fazer rodar. É exatamente por
isso que a análise não pode parar aqui.

### A.4 🔴 O bloqueio real é contratual, não técnico

O Hosting Agreement proíbe, com todas as letras, quase tudo que o StreamWorks faz:

| Cláusula do Hosting Agreement | O que o StreamWorks faz |
| --- | --- |
| *"We prohibit the use of software or scripts run on our servers that **cause the server to load beyond a reasonable level**"* | 8 ffmpeg simultâneos, 2×/dia + full-validation semanal |
| *"(9) any script that causes a **degradation in the performance** of our server or network environment"* | idem |
| *"...programs designed to, or **capable of, using many resources**"* | o código já documenta OOM kills com 4 GiB |
| *"you shall not use the Services as: (1) **a repository or storage for files**; (2) a place to store material that **can be downloaded through other websites**"* | playlists M3U consumidas pelo app Android |
| *"Your website may not include: (7) **backups of content from another computer or website**"* | 🔴 mata a ideia de usar a Hostinger como destino do backup do droplet |
| *"(4) **commercial audio streaming** (more than one or two streams)"* | zona cinzenta para catálogo de streams |

Ou seja: **nem o pipeline, nem a publicação de playlists, nem o backup** cabem no
contrato. Não é uma tecnicalidade — são quatro cláusulas distintas.

### A.5 🔴 O risco assimétrico que decide a questão

A conta hospeda **quatro domínios reais**:

```
bebitterbebetter.com.br
ciesc-cmmg.com.br
drabrunagomes.com
scalpel.com.br
```

E o contrato é explícito quanto ao alcance da punição:

> *"You acknowledge and agree that **all websites associated with your hosting
> account may be removed** if one website is in violation of this Agreement."*

> *"The service can be **suspended and/or terminated without prior notice**."*

O cálculo fica trivial: você arriscaria derrubar sites de clientes
(`drabrunagomes.com`, `ciesc-cmmg.com.br`) — sem aviso prévio — para economizar
um pipeline que roda melhor numa máquina que você já tem. **Não compensa.**

### A.6 Veredito

| Papel | Cabe na Hostinger compartilhada? |
| --- | --- |
| Pipeline de validação (ffmpeg) | ❌ **Não** — sem ffmpeg/Python nativos, e viola 3 cláusulas |
| API de catálogo (Control Room) | ❌ **Não** — sem systemd, sem daemon Python suportado |
| Bot Telegram + crons | ❌ **Não** — sem systemd; cron só via hPanel |
| Playlists e dashboard estáticos | ⚠️ Tecnicamente trivial, mas cai em *"repository for files"* |
| Destino do backup do droplet | ❌ **Não** — proibição explícita, item (7) |

**Recomendação: deixe a Hostinger fazer o que ela faz bem — servir os quatro
sites.** Não misture o StreamWorks ali.

### A.7 Se quiser uma saída paga e sem manutenção — VPS Hostinger

> ⚠️ **Correção.** Uma versão anterior deste anexo dizia "~$5–8/mês, 1/4 do
> droplet DO". Estava **errado em três níveis**: valor em USD num documento em
> BRL, preço **promocional** apresentado como se fosse recorrente, e renovação
> omitida. É exatamente o mesmo erro que a seção 1.2 aponta no `droplet.sh`.
> Os números abaixo são os reais, conferidos na página BR em 2026-08-26.

**Tabela oficial (hostinger.com/br/servidor-vps):**

| Plano | vCPU | RAM | NVMe | Banda | Promo (24 m) | **Renovação** |
| --- | --- | --- | --- | --- | --- | --- |
| KVM 1 | 1 | 4 GB | 50 GB | 4 TB | R$ 29,99 | **R$ 59,99** |
| **KVM 2** | **2** | **8 GB** | **100 GB** | **8 TB** | **R$ 43,99** | **R$ 77,99** |
| KVM 4 | 4 | 16 GB | 200 GB | 16 TB | R$ 59,99 | **R$ 149,99** |
| KVM 8 | 8 | 32 GB | 400 GB | 32 TB | R$ 119,99 | **R$ 259,99** |

Três letras miúdas que mudam a conta:

1. **O preço promocional exige contrato de 24 meses** (*"Preço aplicável à
   compra por 24 meses"*).
2. **O pagamento é integral e antecipado** — *"Todos os planos são pagos de
   forma integral"*. KVM 2 = **R$ 1.055,76 de uma vez**.
3. **A renovação quase dobra** (KVM 2: +77%; KVM 4: +150%).

**Qual plano substitui o droplet?** O droplet é 2 vCPU / 4 GB / 80 GB. O KVM 1
**não serve**: 1 vCPU (metade do paralelismo), 4 GB (a mesma RAM que já causava
OOM kill) e 50 GB para um payload de ~23 GB mais crescimento. O equivalente
honesto é o **KVM 2**, que aliás é *melhor* que o droplet (8 GB em vez de 4).

**Custo real do KVM 2:**

```
24 meses à vista (promo) : R$ 1.055,76
depois disso             : R$    77,99/mês
média real em 36 meses   : R$    55,32/mês   (total R$ 1.991,64)
```

**Comparação honesta** (USD/BRL = 5,157 em 2026-08-26):

| Opção | R$/mês | Desembolso inicial | Recorrente? |
| --- | --- | --- | --- |
| **DigitalOcean hoje** ($28,8) | **~R$ 148** | R$ 0 | sim |
| KVM 2 — promo 24 m | R$ 43,99 | **R$ 1.055,76** | sim |
| KVM 2 — após renovação | R$ 77,99 | — | sim |
| KVM 2 — média 36 meses | **R$ 55,32** | — | sim |
| **Casa (archinho + Funnel)** | **~R$ 10** (energia) | R$ 0 | não faturado |

**Veredito revisado:** a direção continua válida — o KVM 2 é **~1/3 da DO no
promocional e ~1/2 na renovação**, com hardware melhor. Mas **não é "1/4"**, e
continua sendo custo recorrente com R$ 1.055,76 adiantados — o equivalente a
**sete meses de DigitalOcean pagos de uma vez**.

Em 3 anos: **R$ 1.991 (KVM 2)** contra **~R$ 360 de energia (casa)**. Se o
objetivo declarado é custo recorrente zero, o VPS **não atende** — ele só faz
sentido se você decidir que não quer administrar infra própria e aceita trocar
esse trabalho por ~R$ 55/mês.
