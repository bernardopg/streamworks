# Baseline de validação e próximos cortes de desenvolvimento

## Ordem e gates de decisão

1. **D3 — Observação operacional:** confirmar o CI de `2b0aa80`, acompanhar
   serviços, fila/locks e Telegram. O ensaio sintético de stop/start já executado
   não prova comportamento de um full real nem equivale a rollback da produção.
2. **D4 — Baseline:** implantar a instrumentação somente em janela autorizada;
   congelar entrada/configuração, registrar imagem, preset, egress e attempt e
   observar uma execução representativa com limites atuais. Full pesado exige
   janela e escopo explícitos; nunca iniciar automaticamente como consequência
   de rodar esta CLI ou os testes.
3. **D5 — Preflight:** usar D4 para separar espera/cooldown, lote HTTP e probes;
   só então propor um canário reversível de fairness/backpressure. Preservar
   limites por host, retries, circuit-breaker, segunda passagem e slow-lane.
4. **D6 — Fontes:** combinar custo com contribuição válida **única**, frescor e
   recuperação em janelas de 7/30 dias. Começar por recomendação shadow/dry-run;
   não remover uma fonte cara que fornece canais únicos nem vender amostragem
   como validação integral.
5. **D7 — Merge/normalize:** comparar inputs brutos equivalentes antes de cache,
   streaming ou índices. Mudanças precisam preservar identidade, dedup,
   metadados, headers e partição linear/VOD, em cenários cold e warm separados.
6. **D8 — Consumo:** medir startup/buffering/fallback em Hub/Android; depois
   cobertura de logos e EPG **por canal/slot** e lifecycle independente de VOD.
   Feed válido não significa programação disponível; VOD normalizado não
   significa VOD publicado. Não alterar os fallbacks documentados de playback.

Não há promoção automática por ganho de tempo. Cada corte exige regressões,
artefatos/decisões equivalentes, preservação de válidos únicos/frescos e dos
recuperados, métricas de recursos e rollback. Gates e validação por componente
seguem `AGENTS.md`. O `TODO.md` operacional permanece local/Git-ignored; este
contrato documenta a ordem de trabalho no repositório, sem publicar o TODO.

## Ingestão incremental e fila por host

`IPTV_INCREMENTAL_INGEST=1` é o padrão. O cache privado em
`data/cache/ingest/` reutiliza inventário VOD e origens equivalentes de runs
concluídos, com SQL em lote. Nunca reutiliza aprovação de playback, cache de
validação ou grace. A coleta, seleção e partição continuam integrais; nenhuma
fonte ou entrada positiva é retirada para reduzir tempo.

No merge o cache é por entrada, em `data/cache/ingest/origins.db`. Ele guarda
só o cálculo (HMAC da URL, hash do payload e resolução do canal), nunca a URL;
os IDs e a ordem de gravação são sempre os do run atual, então o resultado é
igual ao do processamento integral. Uma entrada é recalculada quando mudam a
URL, os headers, os metadados, o código ou o schema do catálogo, a curadoria de
país, o sal das URLs, ou quando o `tvg-id` dela passa a ser ambíguo ou deixa de
ser. `blocked_hosts.txt` e os limites ficam de fora: o próprio daily reescreve a
lista, e com a configuração inteira na assinatura os dailies de 20 a 27/12/2026
não reaproveitaram nada.

Na normalização, no inventário VOD e na estrutura renderizada o reuso é do lote
inteiro: conteúdo completo, tokens, headers, configuração efetiva, curadoria de
país e código determinam invalidação. Normalização e estrutura renderizada
separam lineares de VOD: alterar canais não obriga a reingerir o mesmo VOD.
Headers da playlist e da primeira origem renderizada recebem data/run atual.
Cache ausente, corrompido, sem permissão, podado ou associado a run incompleto
retorna ao processamento integral. `IPTV_INCREMENTAL_INGEST=0` desativa a
reutilização para comparação ou rollback, sem mudar as decisões de validação.

Retentativas e slow-lane intercalam os hosts dos candidatos já selecionados,
preservando prioridade dentro de cada host, workers, concorrência por host,
timeouts, limites, retries e headers. Isso reduz threads esperando o mesmo
semáforo; não aumenta o número de probes nem reduz cobertura.

Um replay cold/warm com artefatos e metadados equivalentes mede ingestão local.
Um modelo com o limitador real mede distribuição dos workers. Ambos precisam
de confirmação em um ciclo completo para atribuir redução ao tempo total,
que também depende da rede, entrada e estado do cache de validação.

## Instrumentação preparada para D4

`validate` é pai inclusivo de:

- `validate.fingerprint`: hash SHA-256 dos bytes da entrada e da coorte
  selecionada, com ordem, URL, título, atributos, diretivas e identidade de
  fonte; só digests saem da função, nunca URLs/headers/tokens.
- `validate.preflight.batch`: lote inteiro, incluindo fila/retries internos.
  Contador indica resultados devolvidos, **inclusive skips**, não aprovações
  nem cobertura fresca. Ainda não decompõe fila/DNS/rede internamente.
- `validate.preflight.cooldown`: espera deliberada; heartbeat sem contador não
  vira avanço, percentual ou ETA.
- `validate.probes`, `validate.retests`, `validate.slow_lane`: processamento de
  resultados no coordenador, não uma thread/checkpoint por stream. Contador
  significa resultados concluídos, não recuperações/aprovações. Um total de
  probes pode incluir skips do circuito e não provar que todos foram executados.

A adição não muda workers, timeouts, limites, filtros, retry/cooldown ou política
por host. A identidade de entrada indisponível não derruba a validação: deixa
uma lacuna de evidência que bloqueia comparação estrita. Os hashes não dispensam
preservar a entrada/configuração original em armazenamento privado.

Tempos e CPU são inclusivos: **não somar pai e filhos**. RSS é pico do processo,
não alocação exclusiva da fase. Históricos retêm no máximo 256 timings por
attempt, com contagem total e flag de truncamento; mediana de amostra truncada
não é baseline completo. O limite evita crescimento de checkpoints por número
arbitrário de lotes. Attempts distintos não reutilizam o histórico anterior.

## Comparação auditável, read-only

```bash
python tools/ci/compare_run_profiles.py /dados/candidato-profile.json \
  --baseline /dados/baseline-profile.json \
  --baseline-run-report /dados/run-baseline.json \
  --candidate-run-report /dados/run-candidato.json \
  --require-comparable
```

A CLI nunca agenda um job, acessa rede, altera cache ou publica playlists.

- Exit **0**: leitura válida; com `--require-comparable`, passou o gate mínimo de
  identidade/contexto. **Não** certifica equivalência funcional ou causalidade.
- Exit **2**: argumentos/JSON/schema/métricas/contadores inválidos.
- Exit **3**: JSON de comparação emitido, mas evidência insuficiente/divergente;
  consultar `comparison_evidence.blocked_by`, sem inferir ganho de performance.

Os manifestos devem corresponder a run/attempt dos perfis, estar concluídos e
identificar imagem conhecida, preset, kind, config e egress. A seção
`stages.validate` deve registrar fingerprints de entrada/coorte, budgets
(workers/timeout/limit/max_inflight), modo auxiliar equivalente,
`cache_mode=refresh` e zero cache hits.
Imagem diferente é declarada e permitida: é precisamente o código que se quer
comparar. `cohort_key` legado inclui imagem/slot; não substitui identidade de
conteúdo. Preserve separadamente o ID OCI real de `docker inspect`, limites
CPU/memória, UID, mounts e configuração efetiva: o `image_digest` fornecido pelo
pipeline pode ser fingerprint de build (`.image-digest`), não o ID OCI. A CLI
não inspeciona containers nem certifica equivalência desses limites/ambiente.
Dados antigos sem fingerprints/attempt não são inventados ou
retroativamente certificados.

Cache reutilizado fica bloqueado até existir fingerprint do seu estado inicial.
Timings truncados, falhos/excluídos ou ausentes bloqueiam o gate. Sem manifestos,
a CLI antiga continua disponível como comparação **descritiva** de timings;
contadores iguais não provam inputs/configuração equivalentes.

`unverified` conserva lacunas mesmo quando o gate passa: variação temporal da
rede, histórico adaptativo, equivalência dos artefatos publicados e dos inputs
brutos de merge. A coorte de validação não certifica custo equivalente de fetch,
merge ou normalize. Não usar esta evidência para aumentar workers, remover
fontes ou declarar D3–D8 concluídas. Baseline real e decomposição interna de
fila/rede permanecem próximos cortes, condicionados às medições e à janela.
