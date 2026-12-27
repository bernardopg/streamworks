---
id: AUD-38
title: "Publicação por polling a cada 5 minutos"
status: To Do
assignee: bernardopg
parent: AUD-00
priority: Low
milestone: M13
sprint: S00
tags: [audit, baixo, ops, fase-3]
related_tasks: [AUD-40]
last_updated: 2026-12-27
---
## Descrição

**Nível: Baixo.** Custo sem efeito visível: 288 ciclos por dia, quase todos sem mudança.

O publish roda a cada 5 min com cerca de 8 handshakes SSH e um `git ls-remote` por ciclo. Todo job faz `ls-remote` e `compose config`. Pedido de run feito no host espera até 5 min.

### Evidência

Auditoria de 2026-12-10 no SHA `7490c22`. [M] é medido e [I] é inferido.

- Timer de 5 min; 2–3 s por ciclo ocioso [M].

### Impacto

~2.300 conexões SSH por dia e até 5 min de atraso em pedidos [I].

### Abordagem correta

Push no fim do run, heartbeat de 15 min só para status, e fila consultada por HTTP.

## Passos de implementação

- [x] Publicação disparada pelo fim do run.
- [x] Heartbeat leve de status a cada 15 min.
- [x] Runner consulta pedidos por HTTP no control-room.

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [x] Teste de script: fim do run dispara uma publicação; ciclo sem mudança não abre SSH.

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Conexões SSH por dia | ~2.300 [I] | < 100 | journal |
| Atraso de pedido de run | até 5 min | < 30 s; 0,58 s no ensaio sintético | teste ponta a ponta |

- [ ] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui.
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [x] Merge no `main` com o `CI ok` verde.

## Notas

- Fase 3 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).

- 2026-12-26: cada job com sucesso publica ao terminar, e um recibo local evita abrir SSH quando nada mudou. O batimento usa uma conexão SSH só e continua em 5 min, não 15: é ele que traz o run pedido no Hub do host, e 15 min triplicariam essa espera. A fila por HTTP e a meta de 30 s ficam abertas; com ela, o batimento pode ir a 15 min.

- 2026-12-26, depois da implantação: a publicação do daily gravou o recibo em 13 s,
  e os batimentos seguintes terminam em cerca de 3 s sem copiar nada.

- 2026-12-27: `GET /internal/pipeline-queue?wait=1` segura o pedido por até 20 s e responde assim que a fila muda. `tools/ci/pipeline_queue_watch.py`, unidade `streamworks-queue-watch.service`, espera nessa rota e dispara o batimento, que continua transportando os dados por SSH. Atraso de 0,58 s no ensaio com servidor real e fila sintética. A unidade é opcional; com ela ativa, o batimento pode ir a 15 min (`docs/operations/docker-local.md`). Falta medir as conexões SSH por dia com ela ligada.

- 2026-12-27: pedido real posto na fila do host chegou à máquina de cálculo em 2,1 s e o runner começou em 3,5 s; antes, até 5 min. Com isso o batimento passou a 15 min. O `sshd` do host aceitou 22.767 conexões em 24/12, 4.218 em 26/12 e 261 em 27/12 até as 05:35, contando acessos manuais. Falta um dia inteiro com o intervalo novo.

- 2026-12-27: o pedido real de `vod-enrich` (50 filmes) terminou com exit 0, 24 s
  depois de começar. O aviso por HTTP só perde a conexão quando o control-room
  reinicia ou publica, e volta sozinho em 2 a 6 s.
