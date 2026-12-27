# Observabilidade e diagnóstico operacional

StreamWorks separa três sinais: sucesso técnico da execução, saúde do catálogo
e saúde da infraestrutura. Uma publicação pode terminar corretamente e ainda
ser classificada como degradada quando fontes ou hosts perdem muitos streams.

## Mensagens Telegram

| Mensagem | Significado | Ação |
| --- | --- | --- |
| `Pipeline iniciado` | Lock adquirido e execução criada | Aguarde a conclusão; `/status` mostra o estágio atual. |
| `Pipeline publicado e saudável/degradado` | Snapshot publicado atomicamente; a severidade representa qualidade, não falha técnica | Compare funcionais, taxa e duração com a mediana. |
| `Publicação segurada: queda grande do catálogo` | O daily terminou, mas o catálogo publicado cairia mais que `IPTV_PUBLISH_MAX_DROP_PCT` (30%). O ponteiro não mudou e o snapshot ficou gravado (AUD-52) | Veja as fontes que mais perderam na mensagem. Se a queda for esperada, rode `streamworks cli publish-held --run-id <run>`; se não, corrija e rode o daily de novo. |
| `Full-validation concluída` | Todas as fontes/streams foram testados, gate e hashes passaram, sem OOM | Nenhuma ação; confira as métricas resumidas. |
| `Backup semanal concluído` | SQLite passou em `quick_check` e o arquivo de playlists/snapshots foi verificado | Nenhuma ação. |
| `... falhou` / `... adiado` | Job retornou erro ou não obteve o lock dentro da janela | Consulte o log indicado; jobs críticos retornam exit não zero. |
| `Watchdog: fonte QUEBROU` | Streak mínimo de falhas atingido | Verifique fetch, DNS e amostra antes de quarentenar. |
| `fonte voltou ao normal` | Streak de recuperação confirmado | Nenhuma ação se a fonte continua ativa. |
| `fonte em quarentena REVIVEU` | Sonda repetida passou | Revise e reative manualmente em `sources.txt`. |
| `host ... caiu` | Queda relevante de streams funcionais do host | Investigue origem, DNS, token e circuit breaker. |
| `Andamento do run` | Etapa, contadores e estimativa do run em curso. É uma mensagem só, editada a cada 10 min, com a hora da última atualização | Nenhuma; `/status` traz os atalhos. |
| `Processo ativo sem novo avanço confirmado` | 30 min sem mudança nos contadores. Mensagem nova, com som | Veja `/logs` antes de intervir. |
| `... interrompido` | O run morreu sem gravar o estado final (queda de energia, disco removido, `docker kill`). O bot o fecha como `interrupted` | Nada foi publicado por ele; rode de novo ou espere o próximo agendado (`/agenda`). |

O catálogo aparece como "degradado" por falha de fetch quando 3% ou mais das
fontes falham, e como crítico com pelo menos 3 falhas e 10%. O número absoluto
sozinho não avisa: com milhares de fontes descobertas automaticamente, sempre
há algumas fora do ar.

O notificador usa HTML escapado, confirma HTTP 2xx e `ok: true` da Bot API
antes de registrar `logs/telegram-sent.log`; falhas de entrega retornam exit não
zero. A trilha e seus arquivos rotacionados usam permissão restrita.

O `telegram-sent.log` guarda uma linha-resumo por entrega (na outbox, 240
caracteres), e o texto completo fica em `logs/telegram-messages.jsonl`
(AUD-48): sem ele, a revisão de 2026-12-11 não conseguiu ler o watchdog de 11
pontos nem o corpo das conclusões. A outbox (`tools/ci/telegram_outbox.py`) e
os envios e edições diretos do bot (`tools/ci/telegram_bot.py`) gravam uma
linha JSON por mensagem aceita:

```json
{"at": "2026-12-11T12:00:00+00:00", "id": "<id da outbox ou message_id>", "event_key": "<run_id:evento ou null>", "kind": "texto", "text": "<texto completo>"}
```

Anexos têm `"kind": "arquivo"` e `filename` no lugar de `text`; edições do bot
levam `"edited": true`. O arquivo é criado com permissão 0600. Antes de uma
escrita que o levaria acima de `STREAMWORKS_TELEGRAM_MESSAGES_MAX_BYTES`
(padrão 5 MiB), ele vira `telegram-messages.jsonl.1`, e só esse antigo é
mantido; por isso fica fora da rotação gzip do `retention_remote.sh`. O bot
(envio e edição) e a outbox escrevem no mesmo arquivo, então tamanho, rotação
e escrita ficam sob `flock` em `telegram-messages.jsonl.lock` (0600): sem ele,
dois processos perto do limite rotacionavam juntos e o segundo sobrescrevia o
`.1`. Lock indisponível, ou ocupado por mais de 5 s, só avisa no stderr e a
escrita segue sem ele. Erro de
disco nesse registro, ou no `telegram-sent.log`, só gera aviso no stderr: a
entrega e o ledger `.delivered.json` seguem, para o retry não duplicar uma
mensagem já aceita. O caminho legado do `notify_telegram.sh` (sem
`STREAMWORKS_TELEGRAM_EVENT_KEY`) já registra a mensagem inteira, numa linha,
no `telegram-sent.log`.

O watchdog só anuncia transições. Uma fonte não deve oscilar entre quebrada e
saudável por uma única amostra: `IPTV_SOURCE_FAILURE_STREAK`,
`IPTV_SOURCE_RECOVERY_STREAK` e os streaks de quarentena controlam a histerese.

Uma full-validation concluída no dia também satisfaz a checagem de execução:
ela publica o mesmo snapshot atômico do `daily`, porém registra o sucesso em
`full-validation-runner-*.log`. O watchdog só aceita esse marcador se ele for
mais recente que `pipeline-<data>.log`, portanto não mascara uma falha de daily
ocorrida depois da full.

### Formato dos números

As mensagens usam o formato pt-BR: milhar com ponto (`73.475`) e decimal com
vírgula (`98,2%`, `+2,5pp`). Até 2026-12 o canal misturava três formatos
(`33647 de 230884` no daily, `73,475` no VOD e no andamento, `98.24%` no
watchdog), o que dificultava a leitura (AUD-47). Todo gerador de mensagem usa
o formatador único `src/iptv_number_format.py` (`fmt_int`, `fmt_pct`,
`fmt_decimal`, `fmt_num`, `fmt_duration`; valor ausente vira `?`):

- em Python: `telegram_bot.py`, `check_performance.py`, `evidence_guard.py`,
  `check_sources.py` e os resumos de `iptv_source_triage.py`,
  `iptv_source_policy.py` e dos alertas de saúde e de host do
  `iptv_pipeline.py`;
- em shell: os blocos Python de `run_pipeline_remote.sh`,
  `run_full_validation_remote.sh`, `run_vod_remote.sh`,
  `source_health_remote.sh` e `host_block_remote.sh` importam o mesmo módulo,
  e o `watchdog.sh` chama `python src/iptv_number_format.py int N`. Nada usa
  `printf "%'d"`, que depende do locale do cron.

Os logs não mudam de formato. `validate: 880573/921095 (95.6%) valid=...`,
`validate: concluido total=...` e o rodapé `fim: ... | status: ok` seguem com
dígitos crus e ponto decimal, porque `run_state.py`, o bot e
`publish_status.py` fazem parse deles. Só o texto para pessoas muda.

O VOD omite a linha `🎙️ Programas` quando não há gravações.

Duração sai por `fmt_duration` (`45s`, `38m04s`, `1h19m`), nunca em segundos
com ponto de milhar: "2.284s" se lê como 2,3 segundos. O texto das mensagens
é escapado para HTML sem trocar aspas nem apóstrofo (`quote=False`); só `<`,
`>` e `&` viram entidade (AUD-50).

### Indisponibilidade do próprio Telegram

O bot grava `data/run-state/telegram-health.json` com o estado agregado do
polling: `ok`, `degraded` ou `outage` (a partir de
`STREAMWORKS_TELEGRAM_RETRY_ALERT_FAILURES`, padrão 6), falhas consecutivas,
total de tentativas, classe fechada do último erro (`http_429`, `http_5xx`,
`http_4xx`, `timeout`, `network`, `invalid_json`) e início da queda. Cada falha
gera uma linha agregada no log, não um incidente.

- 429: o `retry_after` do Telegram (corpo ou header `Retry-After`) vence o
  backoff exponencial com jitter, limitado por
  `STREAMWORKS_TELEGRAM_RETRY_AFTER_MAX` (padrão 3600 s).
- Canal alternativo: o status remoto (`pipeline-status.json`, painel do Hub)
  mostra "Telegram indisponível/instável". Com
  `STREAMWORKS_ALERT_WEBHOOK_URL` definido, a queda e a recuperação também
  saem por POST JSON `{"text", "source", "status"}` (ntfy, Discord, Slack
  compatível), uma vez por incidente.

## Trilha de eventos e relatório ponta a ponta

Hub (Electron), backend e pipeline gravam a mesma trilha JSONL diária em
`logs/events/events-<data>.jsonl`, uma linha por evento. Cada linha carrega
`boot_id` — o Hub exporta `IPTV_BOOT_ID` ao subir o backend, então os dois
processos aparecem no mesmo boot — e, nas requisições de catálogo,
`correlation_id`, que reconstrói um sync inteiro (manifesto + chunks) a partir
do cabeçalho `X-Streamworks-Correlation-ID`.

Os eventos são agrupados em estágios na ordem de propagação da falha:
`process`, `api`, `contract`, `network`, `cache`, `renderer` e `pipeline`.

```bash
streamworks diagnostics-report                     # texto, janela de 1 dia
streamworks diagnostics-report --days 7 --format json
streamworks diagnostics-report --strict            # sai com código 2 se degradado
streamworks diagnostics-report --save relatorio.json
```

O relatório aponta **o primeiro** estágio com problema, não todos: um backend
que não conseguiu abrir a porta explica os erros de API que explicam os erros
do renderer, e apontar os três esconderia a causa. Dentro de um mesmo estágio,
SLO violado tem precedência sobre evento de falha.

| SLO | Estágio | Origem da medição |
| --- | --- | --- |
| `boot_ready_ms_p95` | process | `boot_ready` do Hub (até a janela visível) e do backend |
| `backend_rss_mib_max` | process | `ru_maxrss` do backend no boot e na saída |
| `api_latency_ms_p95` | api | duração de cada request `/api/**` |
| `api_error_rate_pct` | api | respostas 5xx sobre o total |
| `snapshot_bytes_max` | contract | `Content-Length` real das respostas de catálogo |
| `android_sync_ms_p95` | network | soma das requisições de um mesmo `correlation_id` |
| `renderer_error_rate_pct` | renderer | `console-message` de erro, `did-fail-load`, `preload-error` |
| `pipeline_duration_ms_p95` | pipeline | `run-<uuid>.json` dentro da janela |
| `pipeline_success_rate_pct` | pipeline | `tested_success_rate` da última execução |

Em `GET /api/operations/overview`, cada entrada de `latency.routes` traz
`count_304` e `count` na mesma janela das últimas 512 requisições da rota.
A porcentagem de respostas 304 é `100 × count_304 / count`. O denominador
inclui todos os status e filtros. Para medir só leituras repetidas, isole
essa carga. Reiniciar o Control Room zera a janela.

Os orçamentos ficam em `config/slo.json` e podem ser apertados sem editar
arquivo com `IPTV_SLO_<NOME>` (ex.: `IPTV_SLO_API_LATENCY_MS_P95=800`) — é o
gancho usado pelo canário de release junto com `--strict`.

Regras da trilha, todas verificadas por teste:

- SLO sem amostra nunca reprova: uma janela vazia não gera violação. Quem trata
  a ausência de tráfego é o canário, com `--min-events` (ver
  [Canário de release](#canário-de-release)) — SLO verde por silêncio não vale
  como aprovação.
- Campos sensíveis (`url`, `token`, `authorization`, `cookie`, `secret`…) são
  substituídos por `[redacted]` e todo valor é cortado em 220 caracteres, então
  o relatório pode ser anexado a issue ou MR.
- Cada arquivo para de crescer em 16 MiB e a retenção é de 14 dias
  (`IPTV_EVENT_MAX_BYTES`, `IPTV_EVENT_RETENTION_DAYS`); o backend poda no boot.
- `IPTV_EVENT_LOG=0` desliga a trilha inteira.
- Falha de escrita nunca propaga para o caminho da requisição.

## Métricas comparativas

Use simultaneamente:

- `functional_entries`: volume publicado;
- `success_rate`: válidos sobre testados;
- `not_tested`: itens pulados por proteção/circuit breaker;
- mediana e execução anterior: tendência sem confundir outlier com regressão;
- duração por estágio: diferencia lentidão de fetch, normalize, validate e logos;
- ranking por fonte/host: localiza a origem da variação agregada;
- cobertura de logos: declaradas, acessíveis, fallback adotado e não testadas.

Uma queda de streams com aumento da taxa pode significar que um host inteiro
foi removido antes da validação. Por isso volume, taxa e `not_tested` nunca devem
ser avaliados isoladamente.

### Configuração de fontes nova (`config_changed`)

Uma mudança deliberada de fontes muda o `config_hash`. Até a configuração nova
juntar três runs, a mediana vem do escopo `compatible_kind` (tipo e preset),
que mistura dailies com o conjunto de fontes antigo. Em 2026-12-11 a decisão
de só fontes brasileiras (AUD-41) saiu no Telegram como "degradação crítica"
(válidos -59%, pool -74%, taxa +13,7 pp) e o watchdog mandou 🔴 com a queda da
playlist; o alarme repetiria até o terceiro daily.

O `config_hash` também muda sem decisão de ninguém: a quarentena e o revive
automáticos reescrevem `sources.txt`, e em 51 de 99 dailies a configuração
atual tinha até três runs no escopo `compatible_kind`. Só a configuração nova
não basta, senão a queda de uma fonte ou host grande com taxa estável sumiria.
Por isso a regra também exige que o número de fontes mude de verdade.

Quando o escopo é `compatible_kind`, a configuração atual tem menos de três
runs anteriores, o número de fontes do run (`fetch_total`) mudou pelo menos
`IPTV_HEALTH_CONFIG_SOURCES_SHIFT_PCT` (padrão 10%) contra a mediana do
`sources_total` do histórico (1.751 para 175 em 2026-12-11; as trocas
automáticas ficaram em até ~2%), o pool mudou pelo menos
`IPTV_HEALTH_CONFIG_POOL_SHIFT_PCT` (padrão 30%) no mesmo sentido dos válidos e
a taxa não caiu além de `IPTV_HEALTH_RATE_WARN_PP`, o pipeline marca
`performance.baseline.reason = "config_changed"`. Sem `sources_total` no
histórico ou `fetch_total` no run, a regra não dispara:

- o `functional_drop` vira um alerta `info` com as fontes, o tamanho da
  mudança e quantos runs a configuração nova já tem, contando o atual
  ("fontes 1.751 → 175, pool -74,0% e válidos -59,1% vs mediana; baseline nova
  em formação (2/3 runs)"); `baseline.current_config_runs` traz a contagem e
  `baseline.config_min_runs` o mínimo; `info` não muda o estado nem o score;
- o estado é `warming_up` ("Pipeline publicado; baseline em aquecimento"), ou
  `degraded`/`critical` se outro alerta (taxa, piso, fetch) pedir;
- a conclusão do daily troca a linha "📉 Vs. anterior" por "🧭 Fontes mudaram:
  pool -74,0% vs mediana; baseline nova em formação (2/3 runs)."; o mínimo vem
  de `config_min_runs`, e variação ou contagem ausentes saem do texto em vez de
  virar "?";
- o watchdog lê o motivo e a contagem no `latest.json` e manda a queda do
  `functional_count.history` como contexto (ℹ️, com "n/m runs"), não como
  ponto acionável;
- `check_performance.py` e o `/status` do bot não listam o `info` como motivo
  de degradação; o Hub mostra "Baseline nova em formação: as fontes mudaram
  (n/m runs)".

Pool estável, número de fontes estável ou taxa pior continuam alarmando: a
queda não é explicada pela mudança, como no egress do Mullvad de 2026-10 (taxa de 47% para 37%).

## Fonte com fetch morto

O fetch grava em `data/source_fetch_failures.json` a classe da falha de cada
fonte e há quantos dias seguidos ela se repete (`src/iptv_fetch_health.py`;
só o nome da fonte, nunca a URL):

- **permanente:** HTTP 404, 410 ou 451 e resposta 200 sem playlist dentro;
- **transitória:** timeout, DNS, 5xx, 403, 429 e o resto.

Sucesso apaga a linha; dois fetches no mesmo dia contam um dia; troca de
classe recomeça a contagem. A classe é registrada antes da recuperação por
cache ou espelho, que esconderia o erro de origem.

Fonte com falha permanente por `IPTV_FETCH_DEAD_MIN_DAYS` dias (padrão 5):

- sai do aviso `source_fetch_failures` do run e vira o alerta `info`
  `source_fetch_dead` (`source_health.fetch_failed_permanent` no
  `latest.json`), para a causa conhecida não deixar todo daily "degradado";
- aparece no source-health semanal como "🪦 Fetch morto, arquivar: N", com o
  motivo, os dias e, se o arquivo tem versão no nome (`…_v17.m3u`), a dica de
  conferir a versão seguinte;
- com `STREAMWORKS_SOURCE_FETCH_ARCHIVE=1`, é comentada no `sources.txt` com
  a etiqueta de operador da AUD-43.

Até 2026-12-12 isso era conferido à mão: 12 de 172 fontes davam 404 todo dia
(7%, acima do piso de 3%) e o status "degradado" virou ruído (AUD-51).

## Vigia de fontes em quarentena

O watchdog sonda cada fonte em quarentena (`tools/ci/check_sources.py`,
`probe_quarantined`) para avisar quando ela revive ou perde estabilidade. A
sonda baixa a playlist, junta os hosts de stream (até 400) e sorteia 8 deles,
com semente estável pela URL da fonte e pela data: dois vigias do mesmo dia
olham os mesmos hosts, e o do dia seguinte olha outros. A fonte conta como
viva quando ao menos 25% da amostra responde HTTP 2xx, e a mensagem traz o
placar ("4/8 hosts da amostra respondem").

Até 2026-12-12 a sonda testava só os três primeiros hosts do arquivo: uma
fonte com metade dos streams respondendo saía como "perdeu estabilidade"
porque os três do topo estavam mortos, e um único host vivo no topo bastava
para sugerir a reativação (AUD-49).

## Backoff de discovery

O estágio de fetch publica `backoff_enabled`, `backoff_skipped` e
`backoff_tracked` no resumo do run. Fontes versionadas em `sources.txt` nunca
entram — só as descobertas, após três falhas reais consecutivas.

Série medida em produção (dois runs por dia, `daily.json` do droplet):

| Dia        | `backoff_tracked` | `backoff_skipped` | `fail` |
| ---------- | ----------------- | ----------------- | ------ |
| 2026-07-30 | 10                | 0                 | 11     |
| 2026-07-31 | 10                | 10                | 1      |
| 2026-08-01 | 10                | 10                | 1      |
| 2026-08-02 | 8                 | 0                 | 9      |
| 2026-08-03 | 8                 | 8                 | 1      |
| 2026-08-04 | 8                 | 7                 | 2      |

Ler as duas colunas juntas: `skipped` alto com `fail` baixo é o backoff
funcionando; `skipped` zero é a rodada de reavaliação, quando as fontes são
tentadas de novo e as falhas reaparecem. `tracked` subindo de forma sustentada
indica fonte nova quebrando, não ruído.

Uma taxa de `tracked` estável e não nula merece investigação da causa, e não
só contenção: em 2026-08-04, as oito fontes contidas eram links de página do
GitHub (`blob/`) e um placeholder HTML não desescapado — URLs que nunca
poderiam responder com playlist. O crawler passou a normalizá-las.

## Jobs auxiliares e cadência do cron

Retenção, auto-block, source-health e backup disputam o mesmo flock do
pipeline. Cada um grava `data/run-state/aux-<job>.json` com as transições
`started`, `completed`, `failed` e `deferred_lock`, o tempo de espera pelo
lock e as últimas 30 ocorrências.

`deferred_lock` mantém `pending_reschedule: true` até a próxima conclusão. O
watchdog (09:00 e 21:00) avisa e relança o job em segundo plano, sob o mesmo
flock; `STREAMWORKS_WATCHDOG_RESCHEDULE=0` desliga o relançamento. Também
viram aviso: falha, `started` sem término por mais de 6 h e conclusão mais
antiga que 1,5x a cadência (1 dia para retenção e auto-block, 7 para
source-health e backup).

Grade em vigor desde 2026-11-14 (R4-CRON-CADENCE), medida contra a cauda do
daily das 00:00, que terminou entre 03:27 e 05:26 nos 30 dias anteriores:

| Job | Horário | Motivo |
| --- | --- | --- |
| retenção | diário 06:00 | fora da cauda do daily; termina antes da full de sábado 06:30 |
| source-health | sexta 06:15 | depois da retenção e da cauda do daily |
| auto-block | diário 20:00 | inalterado, sem colisão medida |
| backup | domingo 11:00 | inalterado, depois do VOD de domingo 07:00 |

Consulta rápida: `python tools/ci/run_state.py aux-health` imprime uma linha
TSV por problema (severidade, job, reagendar, script, mensagem).

## Artefatos úteis

```text
data/reports/<data>/daily.json
data/reports/<data>/validation.json
data/reports/<data>/ranking.csv
data/reports/<data>/epg_report.json
data/reports/<data>/logo_report.json
data/performance_history.json
data/source-health-state.json
data/host_counts.json
logs/events/events-<data>.jsonl
logs/pipeline-<data>.log
logs/telegram-sent.log
logs/telegram-messages.jsonl
playlists/current.json
playlists/snapshots/<run_id>/manifest.json
```

Relatórios e playlists podem conter metadados privados. Não os anexe a issues,
MRs ou releases sem sanitização.

`daily.json` e `run-<run_id>.json` guardam apenas o resumo de cada estágio: as
coleções por stream ficam no relatório do próprio estágio, e no lugar delas
aparece um marcador com `omitted`, `items` e `see` apontando o arquivo com o
conteúdo integral. `IPTV_DAILY_REPORT_MAX_INLINE_BYTES=0` desativa a poda.
`validation.json` segue o mesmo critério para `qos`, `predictions` e
`live_guide`, que já têm arquivo próprio no mesmo diretório.

## Diagnóstico seguro

0. Execute `streamworks diagnostics-report` para localizar o estágio antes de
   abrir qualquer arquivo: ele já é sanitizado e pode ser anexado ao chamado.
1. Execute `streamworks stats` e confirme o `run_id`, snapshot e frescor.
2. Compare `validation.json`, `ranking.csv`, `epg_report.json` e
   `logo_report.json` com as últimas execuções.
3. Use `streamworks catalog-verify` para validar SQLite e snapshot; para a
   full-validation, confirme também o JSON final de `validate_full_run.py`, que
   exige cobertura de fontes, EPGs, listas, streams, perfis, logos e hashes.
4. Consulte `streamworks catalog-cutover-status --required-runs 7` antes de
   qualquer promoção.
5. Se a execução falhou antes da publicação, mantenha o ponteiro anterior; não
   copie parcialmente arquivos de staging para `current/`.
6. Reative fontes em quarentena somente após streak de revival e revisão do
   domínio/URL configurado.

## Canário de release

Depois de publicar, a promoção é gradual e observada:

```bash
streamworks release-canary --save canario.json
streamworks release-canary --stages 5,10 --min-events 10 --auto-rollback
```

Cada estágio espera os minutos acumulados de `--stages` (padrão `5,15,30`), lê
a trilha do período e compara com os SLOs. Três desfechos:

| Desfecho              | Condição                                   | Código |
| --------------------- | ------------------------------------------- | ------ |
| Promovido             | Todos os estágios verdes                    | `0`    |
| Pausado por SLO       | Algum orçamento estourou                    | `2`    |
| Pausado sem amostra   | Menos de `--min-events` eventos no estágio  | `2`    |

`--auto-rollback` reaponta `current.json` para o snapshot anterior antes de
sair, equivalente a `snapshot-rollback` executado à mão. Ensaio medido em
2026-08-04: com 18 de 20 eventos o comando pausou por `trafego_insuficiente`;
repetido com `--min-events 10` promoveu os dois estágios.

Rollback do snapshot e downgrade dos clientes estão em
[Catálogo e snapshots](catalog.md).

## Critérios de release

Uma release só está pronta quando lint, tipos, testes Python/Hub/E2E,
auditorias, builds e pipeline da tag estão verdes. Tags publicadas são
imutáveis: uma correção posterior recebe nova versão patch.

Distribuição ampla exige, além disso, canário verde e rollback ensaiado.
