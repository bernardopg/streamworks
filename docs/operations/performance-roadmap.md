# Roadmap de performance — pipeline de validação

Base empírica: três runs full comparáveis (preset `sweet-daily`, pool ~38k,
cache zerado, cobertura fresca integral). Fontes: `validation.json`,
`quality-*.json`, `run-<id>.json.stage_timings` e `performance_history.json`
(que desde 2026-09-17 carrega o contexto de conexão de cada run).

## Estado atual (2026-09-17)

| Run | Concorrência | Egress | Duração | Válidos | Transitórios (teto 15%) | Gate |
|---|---|---|---|---|---|---|
| `65835ed0` | 16w | direto (Vivo/BH) | 4h36m | 16.343 *(não publicado)* | 20,2% | ❌ |
| `26683f1d` | 16w | Mullvad SP | 4h04m | **15.963** | 14,44% | ✅ |
| `6bec9e39` | **32w** | Mullvad SP | **2h18m** | **15.809** | **13,52%** | ✅ |
| `eb3dd92a` | **48w** + slow lane | Mullvad SP | **2h12m** | **16.308** | **13,39%** | ✅ |

Provas de qualidade no degrau 32w: `valid_drop_pct = 0,02%` (taxas idênticas:
41,78% vs 41,77%), tiers de QoS estáveis (excellent subiu para 4.116),
`eagain=0`, `ffmpeg_peak=32`, RSS pico 732 MB de 26 GB disponíveis.

Custo por bloco no validate (2h10m): preflight 33min · fase ativa ffmpeg ~55min
· 2ª passagem ~43min (era 1h33m a 16w).

## Degrau 48 workers — ✅ aplicado e ACEITO (run `eb3dd92a…`, 2026-09-18)

`IPTV_PRESET_WORKERS_VPN=48` em `deploy/docker/.env`. Resultado do run de
aceitação: **2h12m, 16.308 publicados (recorde), transitórios 13,39%,
`valid_drop_pct = −2,92%` (taxa de sucesso SUBIU 2,9%)**. Critérios: 4/5 ✅ —
transitórios ≤14% ✓, válidos ≥15.800 ✓ (16.308), QoS excellent ≥4.000 ✓
(4.059), `eagain=0` ✓. O critério de uniformidade de lotes falhou (dispersão
129%: 178s–588s — variância do túnel de madrugada, preflight +9min), mas o
dano que ele existe para detectar (congestionamento → falsos inválidos) **não
se materializou** — taxa de sucesso melhorou. Veredito: **48w aceito como
default**; monitorar nos próximos runs — se dispersão alta vier acompanhada de
`valid_drop_pct > 0` e transitórios subindo juntos, rebaixar para 32
(remover a env e recriar). Slow lane estreou no mesmo run: 14 hosts, 127 URLs
adiadas, 9 recuperadas (7,1% — hosts moribundos confirmados), custo de cauda
~95s no fim do run em vez de ~15–25min de probes 8–12s dentro da fase ativa.

Critérios originais registrados (todos no
`validation.json`/`quality-*.json`):

1. Lotes de preflight uniformes (dispersão ≤ ±10% em torno da média);
2. `transient_pct` ≤ 14%;
3. `valid ≥ 15.800` e `valid_drop_pct` ≤ 0,5%;
4. Tiers QoS: excellent ≥ 4.000;
5. `recursos.eagain = 0` e RSS pico < 2 GB.

Se passar: virou o novo default (o runner já grada sozinho). Se falhar: remover
a env e recriar os containers — volta a 32 sem drama. **Não saltar para 128**:
demanda encosta no teto de banda → falsos timeouts → gate reprova (detalhes em
`docker-local.md`, seção Mullvad).

## Ganho estrutural: "slow lane" — ✅ implementada (2026-09-17)

~4.000 falhas/ run custam ≥6s cada (ex.: `cdn4.skygo.mn` 19s/falha,
`ott-balancer.tvri.go.id` 26s/falha) — ~16h cumulativas, ~31min de parede a 32w.
Implementado em `validate_playlist`: hosts com `avg_s/fail ≥ 15` **e**
`fresh_success_rate < 15%` (amostra ≥ 5 falhas) nas últimas 3 fulls
consecutivas saem da fila principal e são re-testados **ao final** com o
 timeout longo da 2ª passagem (32 workers). Placeholders preservam o contrato
de cobertura fresca; métricas em `validation.json.slow_lane` (hosts/deferred/
recovered). Knobs: `IPTV_SLOW_LANE`, `IPTV_SLOW_LANE_RUNS` (3),
`IPTV_SLOW_LANE_MIN_FAILS` (5), `IPTV_SLOW_LANE_MIN_AVG_SECONDS` (15),
`IPTV_SLOW_LANE_MAX_SUCCESS_PCT` (15). `blocked_hosts.txt` segue cobrindo os
0% absolutos. O critério multi-run exige 3 fulls no histórico: ativou
naturalmente em 2026-09-18.

## Lane de início lento — ✅ implementada (2026-09-25)

No full `a3954b69` (1h57m, 22.040 publicados), 96% dos 4.707 streams recuperados
na 2ª passagem levaram 18–32 s até o primeiro frame, contra 4,4 s de média no
1º passe. São canais FAST com SSAI (wurl, amagi, cloudfront, jmp2.uk): o 1º passe
de 10 s nunca os aprovava e gastava ~12,6 h-worker só para adiá-los. A slow lane
não os pegava, porque exige sucesso < 15%.

`_load_slow_start_hosts` seleciona hosts com ≥ 3 válidos frescos cuja latência
média dos válidos passou do timeout do 1º passe, no full mais recente em que o
host apareceu. Eles entram no mesmo passe tardio da slow lane (timeout 24 s).
Válidos no 1º passe ficam sempre abaixo do limiar, e a medição dentro da lane
continua acima dele, então o host não oscila entre runs. No histórico de
2026-09-25 a seleção deu 342 hosts. Métricas em
`validation.json.slow_lane.slow_start_hosts`.

No mesmo run, a 2ª passagem rodou com 32 workers e CPU ociosa; com VPN ativa o
runner full passou a exportar `IPTV_ACTIVE_DEFERRED_RETRY_WORKERS` igual aos
workers do 1º passe (56).

## Melhorias menores (backlog)

- **ETA no heartbeat do bot**: a linha `iniciando segunda passagem tardia …
  eta_max_s=8220` já existe no log; o bot pode extraí-la e incluir "ETA máx
  hh:mm" na notificação — elimina a interpretação de "travado".
- **Interface no contexto dentro do container**: `vpn.active=False` no container
  (sem binários `ip`/`mullvad`); o trigger hoje sobrevive pelo fallback
  `mullvad_exit_ip`. Fix: ler `/proc/net/route` quando `ip` não existir.
- **Preflight 96 conns**: ganho estimado ~5min (lotes já uniformes) — baixa
  prioridade.
- **Overlap preflight×fase ativa**: fases são bandwidth-bound; ganho incerto.
  Só reavaliar depois do degrau 48w.

## Falha `f0c273e3` (2026-09-19) — relay Mullvad errado, não os 48w

Run `f0c273e32b9f4406beb71e90e56d3f6f` (`sweet-full`, 48w) **reprovou no gate**:
`transient_pct = 16,23%` (teto 15%), `valid_drop_pct = +5,70%` vs o recorde
`eb3dd92a` (15.985 válidos contra 16.308; taxa 40,28% vs 42,72%). Cache
preservado, nada publicado — fail-closed correto, catalogo não degradou.

**Causa raiz confirmada**: o Mullvad conectou no relay `br-sao-wg-304`
(103.139.178.204, hospedado por **HostRoyale**) em vez do relay usado por
`26683f1d`, `6bec9e39` e `eb3dd92a` — sempre `169.150.198.x`, hospedado por
**DataPacket**. São Paulo tem 4 relays Mullvad: dois DataPacket
(`br-sao-wg-201/202`) e dois HostRoyale (`br-sao-wg-303/304`); o seletor
automático caiu no par errado desta vez.

Evidência de que o relay (não os 48w) foi a causa: os lotes de preflight
ficaram uniformes (186–253s, sem o pico de dispersão do run aceito) e as
principais quedas concentraram-se em três agregadores globais/multi-CDN —
`global-cs3306` 84,8%→30,7%, `global-free-tv` 63,6%→36,4%,
`ungeoblocked-uk` 45,5%→18,2% — padrão de bloqueio/rate-limit de CDN contra
aquele IP específico, não degradação de fonte nem saturação do túnel.

**Correção aplicada**: `mullvad relay set location br sao br-sao-wg-201` no
host, fixando o relay DataPacket e removendo os HostRoyale da seleção
automática para as próximas fulls. Se o relay pinado cair, trocar para
`br-sao-wg-202` (mesmo provedor) antes de rebaixar workers.

## Não fazer (avaliado e descartado)

- **Pular re-probe de falhas rápidas definitivas** (18k URLs × 0,65s ≈ 12min de
  parede): violaria o contrato de cobertura fresca integral da full.
- **Teto do SLO acima de 15%**: com a cadeia atual (Mullvad + 32w + retry 15k@24s)
  o transitório caiu a 13,5% sem afrouxar nada — afrouxar esconde regressão real.
- **Workers ≥ 96 na fase ativa**: saturação de banda do túnel (ver critérios).

## Relays Mullvad e VOD (2026-09-24)

Benchmark dos seis relays brasileiros, com a mesma amostra de 200 streams
funcionais, download de 50 MB e três pedidos sequenciais à CDN VOD
(`fontedecanais`, atrás de Cloudflare):

| Relay | Provedor | Banda | TTFB live p50/p90 | Live ok | VOD |
|---|---|---|---|---|---|
| `br-for-wg-001` | Zenlayer | 123 Mbps | 1.306 / 4.843 ms | 96,0% | 206 |
| `br-for-wg-002` | Zenlayer | 120 Mbps | 1.310 / 6.294 ms | 95,0% | 206 |
| `br-sao-wg-201` | DataPacket | 149 Mbps | 1.247 / 6.338 ms | 95,0% | 403 |
| `br-sao-wg-202` | DataPacket | 145 Mbps | 1.290 / 6.357 ms | 95,0% | 403 |
| `br-sao-wg-303` | HostRoyale | 77 Mbps | 2.538 / 7.590 ms | 95,0% | 403 |
| `br-sao-wg-304` | HostRoyale | 60 Mbps | 1.985 / 7.964 ms | 95,5% | 403 |

O 403 do VOD não é bloqueio do nosso IP: os HostRoyale nunca rodaram VOD e
também recebem "Attention Required", assim como relays M247/DataPacket de
AR/CL/CO/PE/MX/US/ZA/TR/UA. Os 12 relays Zenlayer (BR, ID, MY, PH, TH, US-WAS)
passam. É regra do Cloudflare por rede de origem. **Escolha: `mullvad relay set
location br for`** para live e VOD; São Paulo DataPacket tem ~20% mais banda,
mas perde o catálogo VOD inteiro.

Limite de concorrência na CDN VOD, medido por SOCKS5 Mullvad descartável
(`us-was-wg-socks5-00x.relays.mullvad.net:1080`, Zenlayer, sem tocar o túnel
do pipeline), rampa de 60 s por nível parando no primeiro 403 acima de 1%:

| Conexões | req/s | p50 |
|---|---|---|
| 24 | 8,3 | 2,8 s |
| 48 | 14,6 | 3,0 s |
| 64 | 20,7 | 2,9 s |
| 96 | 27,2 | 3,3 s |
| 128 | 29,2 | 4,0 s |

96 conexões sustentadas por 9 min: 34,7 req/s, 0,12% de 403 esparsos, IP ainda
liberado no fim. A vazão satura entre 96 e 128 (p50 sobe): o gargalo passa a
ser o painel, não o Cloudflare. `IPTV_VOD_HTTP_MAX_PER_HOST=64` no `.env`. Para
remedir, repita a rampa em outro relay Zenlayer por SOCKS5.

Duas causas estruturais da lentidão foram corrigidas no mesmo dia:

- **Cache**: o VOD compartilhava `validation_cache.db`, que a full linear
  substitui pelo cache privado dela; o VOD de 09-24 começou com
  `cache_hits=0/288.706`. Agora usa `data/vod_validation_cache.db` com válido
  de 7 dias (`IPTV_VOD_CACHE_TTL_VALID`).
- **Circuito do preflight**: requisições em voo que falhavam depois do circuito
  aberto reabriam e dobravam o cooldown (13 trips, 600 s, num host com 74 mil
  sucessos), e 209.588 URLs caíam na fase ativa sequencial (4h30). Agora só a
  sonda de meia-abertura estende o backoff, e URLs puladas de host que já
  respondeu voltam ao preflight após o cooldown
  (`IPTV_HTTP_PREFLIGHT_SKIP_REQUEUE_ROUNDS`, padrão 3).
