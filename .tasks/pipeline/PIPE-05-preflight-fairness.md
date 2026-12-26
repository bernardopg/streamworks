---
id: PIPE-05
title: "Preflight em janela deslizante e justiça por host"
status: To Do
assignee: bernardopg
parent: PIPE-00
priority: Medium
milestone: M5
sprint: S08
tags: [pipeline, performance, validation]
related_tasks: [PIPE-06]
last_updated: 2026-12-26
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
- Falta o ensaio numa validação completa real, que decide duração, 429, RSS
  dos processos e a ativação.
