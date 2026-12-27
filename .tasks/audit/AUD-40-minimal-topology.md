---
id: AUD-40
title: "Topologia mínima: runner único, bot no host e pacote por run"
status: Done
assignee: bernardopg
parent: AUD-00
priority: Medium
milestone: M13
sprint: S00
tags: [audit, medio, ops, fase-3]
related_tasks: [AUD-09, AUD-10, AUD-13, AUD-36, AUD-38]
last_updated: 2026-12-27
---
## Descrição

**Nível: Médio.** Mais de 30 peças móveis para um resultado que cabe em cerca de 5.

Hoje são 12 timers e uma unidade template, ~20 scripts, 4 locks, 3 contêineres permanentes mais o scheduler efêmero no laptop e 3 no host, 2 builds por merge, 2 cópias de config e 2 cópias da fila.

### Evidência

Auditoria de 2026-12-10 no SHA `7490c22`. [M] é medido e [I] é inferido.

- Inventário da auditoria de operação em 2026-12-10 [M].

### Impacto

Cada peça é um ponto de falha e de divergência; os defeitos AUD-09 a AUD-13 e AUD-33 a AUD-38 vêm dessa dispersão [I].

### Abordagem correta

Um processo `runner` permanente no laptop, na imagem do `main`, com agenda e fila internas e lock em processo. Um pacote imutável por `run_id`, com ponteiro trocado por último. Um push no fim do run. No host: control-room, gateway e bot.

## Passos de implementação

- [x] Desenho detalhado em ADR antes de implementar.
- [x] Runner com agenda e fila. Recusado: o systemd já faz isso, e um processo único juntaria as falhas.
- [x] Recusado, sem ganho medido (30 s de mediana hoje). Herdado da AUD-12: imagem montada no laptop e levada ao host por
      `docker save | ssh docker load`, para o host parar de compilar (mediana de 52 s e
      máximo de 212 s por deploy entre 2026-12-10 e 12-15).
- [x] Recusado, nenhum atraso em 30 implantações. Herdado da AUD-12: deploy do host em timer e lock próprios, fora do publish.
- [x] Pacote por run com ponteiro trocado por último: feito na AUD-09.
- [x] Bot no host. Recusado por enquanto: o Hub já mostra o que ele responderia, e o aviso de cálculo parado sai do host.
- [x] Remover o que não roda: saíram oito arquivos do droplet. As demais peças ficam, porque o runner foi recusado.

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [x] Teste do runner: não se aplica, o runner foi recusado.
- [x] Teste de integração com diretórios locais: run → pacote → ponteiro (AUD-09).

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Peças móveis | 30+ | ~5 | inventário |
| Disponibilidade do bot com o laptop desligado | 0% | 100% | teste manual |

- [x] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui.
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [x] Merge no `main` com o `CI ok` verde. PR #288.

## Notas

- Fase 3 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
- 2026-12-27: o ADR, [minimal-topology.md](../../docs/architecture/minimal-topology.md),
  propõe **não** fazer o runner único, a imagem levada pronta, o deploy em timer próprio
  nem o bot no host: nove dos onze defeitos que os justificavam foram corrigidos sem
  trocar a topologia, e a implantação caiu de 52 s para 30 s de mediana. Feita a parte de
  remover o que não roda: saíram oito arquivos do droplet. O dono aceitou no
  mesmo dia, com a condição de trocar a topologia só se houvesse ganho medido.
