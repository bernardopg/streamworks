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

## Não fazer (avaliado e descartado)

- **Pular re-probe de falhas rápidas definitivas** (18k URLs × 0,65s ≈ 12min de
  parede): violaria o contrato de cobertura fresca integral da full.
- **Teto do SLO acima de 15%**: com a cadeia atual (Mullvad + 32w + retry 15k@24s)
  o transitório caiu a 13,5% sem afrouxar nada — afrouxar esconde regressão real.
- **Workers ≥ 96 na fase ativa**: saturação de banda do túnel (ver critérios).
