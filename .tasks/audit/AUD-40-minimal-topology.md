---
id: AUD-40
title: "Topologia mínima: runner único, bot no host e pacote por run"
status: To Do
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
- [ ] Runner com agenda e fila; timers só enfileiram (transição).
- [ ] Herdado da AUD-12: imagem montada no laptop e levada ao host por
      `docker save | ssh docker load`, para o host parar de compilar (mediana de 52 s e
      máximo de 212 s por deploy entre 2026-12-10 e 12-15).
- [ ] Herdado da AUD-12: deploy do host em timer e lock próprios, fora do publish.
- [ ] Pacote por run com playlists, índice, derivados, metadados enxutos, `run-summary.json` e `schedule.json`.
- [ ] Bot no host, respondendo com o laptop desligado.
- [ ] Remover `scheduler`, `pipeline-runner`, as instâncias de `laptop_job` e o `job_cadence.py` quando o runner cobrir tudo.

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [ ] Teste do runner: agenda sintética dispara jobs na ordem, sem sobreposição.
- [ ] Teste de integração com diretórios locais: run → pacote → ponteiro.

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Peças móveis | 30+ | ~5 | inventário |
| Disponibilidade do bot com o laptop desligado | 0% | 100% | teste manual |

- [ ] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui.
- [ ] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [ ] Merge no `main` com o `CI ok` verde.

## Notas

- Fase 3 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
- 2026-12-27: o ADR, [minimal-topology.md](../../docs/architecture/minimal-topology.md),
  propõe **não** fazer o runner único, a imagem levada pronta, o deploy em timer próprio
  nem o bot no host: nove dos onze defeitos que os justificavam foram corrigidos sem
  trocar a topologia, e a implantação caiu de 52 s para 30 s de mediana. Feita a parte de
  remover o que não roda: saíram oito arquivos do droplet. Os passos restantes dependem de
  o dono aceitar ou recusar a proposta.
