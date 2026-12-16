---
id: AUD-10
title: "Laptop e um disco são ponto único de falha, sem alarme"
status: Done
assignee: bernardopg
parent: AUD-00
priority: High
milestone: M13
sprint: S00
tags: [audit, alto, ops, fase-0]
related_tasks: [OPS-02, AUD-40]
last_updated: 2026-12-16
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

- [x] `GET /api/freshness` (`src/freshness.py`): idade do `pipeline-status.json` (publicação,
      1 h), do `current.json` (30 h), do guia (12 h) e do `vod-current.json` (8 dias), com 200 ou
      503. Limites por variável de ambiente.
- [x] Alarme no próprio host: thread do control-room (só `docker-local` com Telegram) confere a
      cada 10 min e avisa pelo `notify_telegram.sh` com chave por incidente, deduplicada na
      outbox. O monitor HTTP no uptime-kuma do host fica como passo manual (a ferramenta não
      tem API de criação): URL `/api/freshness`, alerta em status diferente de 200.
- [x] Aviso do lado do laptop descartado: a falha que importa é justamente o laptop ou o disco
      fora do ar, quando ele não consegue avisar. O limite de 1 h do status de publicação cobre
      publish e deploy parados.

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [x] `tests/test_freshness.py` (12 testes, `src/freshness.py` com 100% de linhas e ramos):
      rota 200/503, limites e valores inválidos, um aviso por incidente, falha do notificador,
      chave passada ao script, ativação só no host e o laço.
- [x] `test_alert_once_per_incident`: a mesma chave se repete enquanto o arquivo não muda e
      muda quando ele volta a ser atualizado.

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Tempo até alguém saber de uma falha de publicação | nunca (44 falhas em 06/12) | ≤ 10 min | teste de falha provocada |

- [x] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui.
      Falha provocada em 2026-12-16: timer `streamworks-job@publish` parado às 00:59:53. O job
      do guia (01:30) também publica no host e renovou o status às 01:32; sem outro envio, o
      host marcou a publicação como velha às 02:32:03 (`/api/freshness` com
      `publicacao.ok=false`) e o aviso "Host servindo publicação velho" foi entregue no
      Telegram às 02:32:46 (chave `freshness:publicacao:…` na outbox). Tempo até alguém
      saber: 43 s depois do limite de 1 h (meta: até 10 min; o laço confere a cada 10 min,
      então o pior caso é 10 min). Linha de base: nunca (44 falhas em 2026-12-06 sem aviso).
      Timer religado às 02:33 e status de volta a `ok`.
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto. No PR #108.
- [x] Merge no `main` com o `CI ok` verde. PR #108 (`014db37`).

## Notas

- 2026-12-10: implementada no branch `feat/aud-10-freshness-alarm`. O alarme passa a valer
  no primeiro deploy do host depois do merge.
- Fase 0 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
- 2026-12-16: o monitor HTTP no uptime-kuma do host segue como passo manual (fora do
  repositório). Uma queda do próprio host (como a de 2026-12-15 às 16:47) não é coberta
  por este alarme, que roda nele; isso fica com a AUD-54 e o backlog local.
- 2026-12-16, depois da falha provocada: o alarme não se repetiu nem disparou à toa. A
  única entrega `freshness:*` na outbox é a das 02:32:46; durante o daily `46d08b0f`
  (04:00–04:58) o job de publicação rodou a cada 5–7 min, e às 10:41 os quatro artefatos
  estavam dentro do limite (publicação 0,05 h de 1 h, canais 5,8 h de 30 h, guia 3,2 h
  de 12 h, VOD 69 h de 192 h). O alarme não manda aviso de volta ao normal; o fim do
  incidente aparece só em `/api/freshness`.
