# Progresso e perfil de runs locais

## Sincronização terminal do runner

No esgotamento de retry, histórico, ponteiro da fila e run-state recebem
`status=interrupted`, `exit_code=137`, `reason=retry_limit_exhausted`, o mesmo
`finished_at` e o mesmo ordinal `attempt`. O ordinal é incrementado na
recuperação: `attempt=2` no terminal indica limite esgotado, **não** uma terceira
execução do wrapper. Apenas a execução inicial e um retry são permitidos.

O fallback do runner usa o timestamp e a tentativa da fila quando o wrapper
retorna sem terminar seu run-state. Um terminal já persistido pelo wrapper é
preservado e arquivado sem reexecução. `record_finish` aceita `attempt` opcional;
chamadores antigos mantêm o valor previamente registrado quando omitem o campo.

O runner persiste o resultado no próprio `running/<id>.json` antes de terminar
run-state, atualizar ponteiros e remover o journal. Recovery desse journal é
idempotente mesmo após crash entre essas escritas e sem run-state do wrapper.
Finalizações e retries antigos não substituem um `latest-<kind>.json` ou
`current.json` que já pertence a outro request. Não há transação entre arquivos:
crash antes do primeiro resultado durável continua sujeito ao retry do wrapper.

Esses contratos foram exercitados em diretórios temporários, incluindo exits
0/75/erro/OSError. Não equivalem a validação de restart no Docker de produção.

## Contratos

- `data/run-state/run-<id>.json` e a fila durável definem o lifecycle.
  Um resultado terminal impede que bot/publisher mostrem o job como `running`.
  O ponteiro da fila é reconciliado sob `.queue.lock`; o arquivo em `running/`
  é mantido durante interrupção para o runner recuperar a tentativa.
- Na recuperação, o runner reenfileira uma única vez, marca `pending`, incrementa
  a tentativa e registra novo início. Se o wrapper já registrou um resultado
  terminal, arquiva esse resultado sem executar novamente.
- Cada workspace tem staging exclusivo `<run_id>-<uuid>/current`. Uma tentativa
  nova copia apenas a geração publicada, nunca intermediários da anterior.
  O staging abandonado permanece para diagnóstico/retenção; o novo é removido
  ao sair. Isso não é retomada incremental: a tentativa reexecuta o pipeline.
- `data/run-progress/<id>.json` contém etapa/subetapa, `phase_id`, tentativa,
  `heartbeat_at`, contadores e `last_progress_at`. Há uma thread por operação
  externa; checkpoints são atômicos, a cada 30 segundos e nas transições.
  Sem run ativo, a instrumentação não cria arquivos nem threads.
- Heartbeat confirma atividade do código de instrumentação, **não avanço**.
  Inicializar em zero ou reduzir/resetar o contador não atualiza o timestamp de
  avanço funcional; o reset limpa o timestamp anterior. Alterar somente o total
  também não representa avanço. Inicialização/reset publica um checkpoint
  imediato, sem escrita por resultado individual.
  Contadores só avançam no processamento de itens. Ordenação, por exemplo, pode
  ter heartbeat sem contador. Telegram mostra essa diferença, não inventa ETA
  ou percentual e ignora checkpoints de outra tentativa ou com mais de 120s.
- Nomes de operação são fixos; checkpoints não contêm URLs, títulos, tokens ou
  caminhos de streams. Falha de gravação da telemetria não derruba o pipeline.

## Notificações do Telegram

A fila ativa determina título, run e tentativa, não o arquivo com mtime mais
recente. O bot só usa o log indicado pelo run-state correspondente, ainda
`running` e com a mesma tentativa, dentro de `logs/` (inclusive após resolver
symlinks). Sem essa correlação, mantém identidade e checkpoint válido da fila,
sem herdar o log diário de um cron ignorado pelo lock. O fallback legado para
VOD/execuções sem fila permanece disponível.

Polling lê no máximo a cauda de 128 KiB, descartando a primeira linha parcial;
não relê o log inteiro a cada consulta. Se evidência antiga saiu dessa janela,
não inventa contadores. Durante preflight, mostra o acumulado processado e lotes
concluídos do último registro disponível, separado dos resultados retornados
no lote atual. A próxima numeração é inferida somente enquanto o último lote
concluído é menor que o total registrado; no fim da rodada, sinaliza que a
numeração do reprocessamento/transição ainda não está confirmada. Esses valores
não são aprovações nem percentual global do pipeline, e skips/reenfileiradas
não são sucesso. Zero é inicialização/ausência de resultados confirmados;
na transição aguarda o primeiro checkpoint, sem chamar o lote de “sem contadores”.
Cooldown é espera deliberada. Não há ETA inventada nem instrumentação por URL.

As regressões usam arquivos e diretórios temporários, sem envio ao Telegram,
rede, execução pesada ou alteração de containers.

## Perfil e comparação

Subfases instrumentadas: merge/ordenação/identidade/persistência do catálogo,
normalização/ordenação/persistência, serialização M3U e registro da estrutura
serializada, além de validação/fingerprint/preflight/cooldown/probes/retests e
slow-lane. `phase_timings` retém até 256 registros por tentativa; a contagem total
e o truncamento são explícitos. Guarda duração, CPU, pico RSS do processo e deltas
I/O quando `/proc/self/io` estiver disponível. As métricas são **inclusivas**:
Não somar o pai com suas subfases. RSS é pico acumulado do processo, não RAM
alocada exclusivamente por uma fase; não representa consumo dos containers.

```bash
python tools/ci/compare_run_profiles.py data/run-progress/<id>.json
python tools/ci/compare_run_profiles.py data/run-progress/<candidato>.json \
  --baseline data/run-progress/<baseline>.json
```

Os consumidores descartam atividade terminal, stale (>120s), futura ou de outro
run/attempt. O publisher exporta apenas campos do contrato, não URLs ou headers.
Heartbeat sem contador continua sem avanço confirmado. Updates de contadores
não escrevem arquivo por item; a thread é encerrada também na exceção da fase.

A CLI rejeita schema/coleções/durações/métricas inválidas com exit 2, sem traceback;
expõe attempts e fases exclusivas de cada perfil e ignora fases não concluídas.

A ferramenta apenas lê os perfis e escreve JSON em stdout. Agrupa ocorrências
por nome de subfase e compara suas medianas. Contador conhecido e equivalente
é requisito mínimo para comparar cargas; sozinho não comprova equivalência.
Antes de promover uma otimização, usar mesmas fontes/configuração/egress,
comparar artefatos e estados terminais e preservar fallbacks de playback.
Aumentar workers não é uma solução presumida para trabalho CPU-bound local.

O modo `--require-comparable` cruza perfis com manifestos de run e recusa lacunas
ou divergências com exit 3. Consulte [baseline de validação](validation-baseline.md)
para fingerprints, escopo, cache, limitações e a ordem D3–D8; passar esse gate
mínimo não comprova equivalência funcional ou causalidade.

## Segurança operacional deste rollout

O run protegido `5b1d664df4b445c788cfb8af5e9f5080` terminou com exit 0 em
01/10/2026 às 06:43 BRT. Qualquer deploy/restart exige autorização e nova inspeção
de jobs (inclusive VOD), locks, mounts e UID; preservar digest/config/estado e
snapshot para rollback. Testes usam diretórios temporários, nunca a configuração
operacional. Smoke de recovery isolado não substitui a observação de um run
instrumentado equivalente nem autoriza iniciar uma execução pesada.
Esta implementação não instala serviço que reinicie containers por conta própria.
