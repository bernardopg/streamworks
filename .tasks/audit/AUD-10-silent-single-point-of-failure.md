---
id: AUD-10
title: "Laptop e um disco são ponto único de falha, sem alarme"
status: To Do
assignee: bernardopg
parent: AUD-00
priority: High
milestone: M13
sprint: S00
tags: [audit, alto, ops, fase-0]
related_tasks: [OPS-02, AUD-40]
last_updated: 2026-12-10
---
## Descrição

**Nível: Alto.** O catálogo pode ficar velho por horas ou dias sem que ninguém saiba.

Cálculo, bot, fila, watchdog, publicação e deploy dependem do laptop ligado e do `/mnt/devcache`. `publish_to_host.sh` e `deploy_host.sh` não notificam falhas, e o bot também vive no devcache.

### Evidência

Auditoria de 2026-12-10 no SHA `7490c22`. [M] é medido e [I] é inferido.

- 2026-12-06 15:32: `OSError: [Errno 5] Input/output error` em `/mnt/devcache/streamworks/data/dashboard`; o VOD parou e a retention saiu com rc=1 [M].
- 44 publicações falharam entre 15:3x e 19:10 sem nenhum alerta [M].
- O índice do guia expira no host com o laptop desligado por mais de 12 h (comentário do `guide.timer`) [M].

### Impacto

Catálogo velho em silêncio; o dono só descobre usando o app [M].

### Abordagem correta

O frescor é vigiado de fora do laptop: o uptime-kuma do host alarma pela idade do ponteiro e do guia. Falha de publicação notifica no mesmo ciclo.

## Passos de implementação

- [ ] Endpoint de frescor no Control Room: idade de `current.json`, do guia e do VOD.
- [ ] Monitor no uptime-kuma do host com limiar (ponteiro > 30 h, guia > 12 h).
- [ ] `publish_to_host.sh` e `deploy_host.sh` notificam falha pelo outbox do bot, com deduplicação.

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [ ] Teste do endpoint de frescor com snapshot sintético antigo e novo.
- [ ] Teste: falha simulada no publish grava uma notificação no outbox e não duplica no ciclo seguinte.

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Tempo até alguém saber de uma falha de publicação | nunca (44 falhas em 06/12) | ≤ 10 min | teste de falha provocada |

- [ ] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui.
- [ ] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [ ] Merge no `main` com o `CI ok` verde.

## Notas

- Fase 0 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
