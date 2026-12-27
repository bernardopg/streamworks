---
id: AUD-54
title: "Ronda do v2 esquece os países pedidos quando o control-room reinicia"
status: Done
assignee: bernardopg
parent: AUD-00
priority: Medium
milestone: M13
sprint: S00
tags: [audit, médio, control-room, catalogo-v2, ops]
related_tasks: [AUD-10, AUD-12, AUD-53]
last_updated: 2026-12-27
---
## Descrição

**Nível: Médio.** A ronda do v2 (`_catalog_v2_warm_loop`, PR #178) remonta a cada 30 s a geração do run vigente e os recortes dos últimos países pedidos. Ela só age se algum aparelho já pediu o v2 desde que o processo subiu: `_v2_requested` e `_v2_scope_recent` vivem só na memória.

Qualquer reinício do control-room apaga esse estado: implantação com mudança no host, queda de energia ou reboot do host de publicação. Depois disso, o primeiro aparelho de cada país volta a pagar a montagem do recorte, que é o que a ronda devia evitar.

### Evidência

- 2026-12-15: a caixa de TV pediu o recorte BR às 13:42, depois da implantação. O host de publicação reiniciou às 16:47, sem desligamento registrado, e o control-room subiu de novo sem o estado [M].
- Publicação de 18:34 (run `c208589e`): o log tem só `v2 montado pelo pedido: run c208589e, escopo completo, 4387 ms`, do aquecimento; nenhuma montagem `pela ronda` [M].
- Às 18:42 a caixa abriu e o recorte BR foi montado no pedido: `v2 montado pelo pedido: run c208589e, escopo BR, 1751 ms` [M].

### Impacto

A ronda deixa de funcionar depois de cada reinício até um aparelho de cada país pedir de novo. A medição da ronda ficou inconclusiva duas vezes no mesmo dia por isso.

### Abordagem correta

Gravar os países pedidos recentemente num arquivo pequeno no diretório de dados do control-room (escrita atômica, só a lista e o horário) e ler na subida. A ronda volta a agir sozinha depois do reinício. Países sem pedido há mais de N dias saem da lista.

## Passos de implementação

- [x] Persistir `_v2_requested` e `_v2_scope_recent` com escrita atômica a cada mudança.
- [x] Ler o estado na subida do `ChannelStore`; arquivo ausente ou corrompido vira estado vazio, sem erro.
- [x] Expirar países sem pedido há mais de N dias (padrão 7).

## Critérios de aceite

### Testes

- [x] Teste: um `ChannelStore` novo, sobre o mesmo diretório de dados, faz a ronda remontar o país pedido antes do reinício.
- [x] Teste: arquivo corrompido não derruba a subida.
- [x] Teste: país sem pedido há mais de N dias não é remontado.

### Verificação em produção

- [x] Depois de um reinício do control-room e de uma publicação, o log mostra `v2 montado pela ronda … escopo BR` sem nenhum aparelho ter pedido no meio.
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [x] Merge no `main` com o `CI ok` verde.

## Notas

- 2026-12-15: a causa do reinício do host de publicação fica no backlog operacional local (`TODO.md`), porque envolve dado do homelab.
- 2026-12-16: sem reinício no meio, a ronda funciona. No daily manual `a5bddcb1` a caixa
  pediu BR antes da publicação e o log mostrou `v2 montado pela ronda: run a5bddcb1,
  escopo BR, 1656 ms` 2 s depois do aquecimento, sem pedido de aparelho. Esta tarefa
  continua necessária só para o caso do reinício.
- 2026-12-26: estado em `data/catalog_v2_state.json`, gravado quando a lista de
  países muda ou quando o horário gravado passa de quatro horas. A ronda começa
  na partida, sem esperar o primeiro intervalo. Um aparelho que chegar durante
  a montagem ainda espera por ela. Testes em `tests/test_catalog_v2_restart.py`.

- 2026-12-26: a parte do reinício está provada em produção. O control-room subiu
  às 06:20 para a implantação de `6231cf32`, e o log mostrou `v2 montado pela
  ronda: run 271da673, escopo BR, 1055 ms` sem nenhum aparelho pedir. Falta ver
  o mesmo depois da próxima publicação.

- 2026-12-27: provado na publicação seguinte. O control-room reiniciou às 04:03 com a implantação, o run `aa2266cb` entrou às 04:38 e o log mostrou `v2 montado pela ronda: run aa2266cb, escopo BR, 1224 ms`. O recorte completo foi montado por um pedido; o do Brasil, pela ronda.
