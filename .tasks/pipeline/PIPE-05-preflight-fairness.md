---
id: PIPE-05
title: "Preflight em janela deslizante e justiça por host"
status: To Do
assignee: bernardopg
parent: PIPE-00
priority: Low
milestone: M5
tags: [pipeline, performance, validation]
related_tasks: [PIPE-06]
last_updated: 2026-12-27
---
## Descrição

O preflight HTTP roda em lotes com barreira: hosts lentos seguram o lote e o
ffmpeg espera. Medido ~2h10 de preflight numa full. Objetivo: alimentar o
ffmpeg com resultados vivos com backpressure, intercalando hosts, sem perder
positivos nem aumentar 429.

## Passos de implementação

- [x] Distribuir hosts entre lotes para evitar caudas concentradas.
- [x] Janela deslizante HTTP → ffmpeg com backpressure.
- [x] Simulação com hosts rápidos/lentos/429/403/timeout/DNS, cancelamento e recovery; respeitar `Retry-After` e circuit breaker.
- [ ] Benchmark 48/56/64 workers no mesmo snapshot, medindo duração, válidos, 429, RSS e FDs.

## Critérios de aceite

- [ ] Ganho de tempo no mesmo input sem perda de válidos únicos/frescos e sem piora de 429/RSS.
- [x] Configuração reversível por flag e rollout gradual.

## Notas

- 2026-12-26: `IPTV_HTTP_PREFLIGHT_STREAM=1` manda cada resposta viva ao
  FFmpeg assim que chega; desligada por padrão. Os hosts já eram espalhados
  entre os lotes. Na simulação de 133 URLs, com 48, 56 e 64 workers, o tempo
  caiu de 10% a 11%, com os mesmos 129 válidos, as mesmas causas de falha e um
  429 nos dois modos.
- 2026-12-27: ensaio com 2.500 canais reais, sem cache, 56 workers, em
  contêiner separado da produção, na ordem sem, com, com, sem janela:

  | Rodada | Janela | Duração | Válidos | FFmpeg, pico de RSS | Pico de FDs |
  | ------ | ------ | ------- | ------- | ------------------- | ----------- |
  | 1      | não    | 1.025 s | 767     | 2,75 GiB            | 122         |
  | 2      | sim    | 822 s   | 768     | 2,73 GiB            | 122         |
  | 3      | sim    | 863 s   | 861     | 2,71 GiB            | 121         |
  | 4      | não    | 840 s   | 851     | 2,79 GiB            | 123         |

  Não há ganho provado. A rodada 1 esperou 90 s por um host com circuito
  aberto e dividiu a máquina com outros testes. As rodadas 3 e 4, vizinhas,
  empatam. Válidos e memória ficam iguais. Os 429 não foram contados de forma
  confiável, e 48 e 64 workers não foram medidos.
- O motivo da tarefa quase sumiu: o preflight, que levava cerca de 2h10 numa
  full, levou 14 min na de 26/12 (15.389 endereços) e 3 min no daily de 27/12
  (7.258). Isso é o máximo que a janela poderia economizar.
- Decisão: a flag continua desligada e a prioridade cai para baixa. Só vale
  repetir o ensaio se o preflight voltar a passar de 30 min numa full.
