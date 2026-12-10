---
id: AUD-19
title: "Funil não mede canais, títulos nem fases do validate"
status: To Do
assignee: bernardopg
parent: AUD-00
priority: High
milestone: M13
sprint: S00
tags: [audit, alto, pipeline, fase-0]
related_tasks: [AUD-20, COV-15]
last_updated: 2026-12-10
---
## Descrição

**Nível: Alto.** Sem esse funil nenhuma outra correção do S00 pode ser provada: ele é a régua dos benchmarks.

O funil conta URLs. Não existe contagem de canais ou títulos por estágio, nem preflight aprovado por URL, nem tempo de parede de cada fase do validate, nem descarte por host, nem sucesso de playback de VOD. Os títulos distintos do VOD só foram contados por script.

### Evidência

Auditoria de 2026-12-10 no SHA `7490c22`. [M] é medido e [I] é inferido.

- `validation_stages` traz contagens de estágio (http_preflight 29.762, manifest 25.459, active_probe 25.865), não degraus [M].
- `normalize.json` só traz o total da blocklist [M].
- `data/playback-diagnostics` tem uma entrada de VOD [M].

### Impacto

Toda decisão sobre o pipeline é feita sem a métrica que importa ao usuário [M].

### Abordagem correta

Um `funnel.json` por run, em canais (chave do índice) e títulos (`match_key` + ano), com tempo de parede por fase e perdas por motivo. Ele é a fonte dos benchmarks.

## Passos de implementação

- [ ] `funnel.json` por run: para cada estágio, URLs, canais e títulos que entram, saem e o motivo.
- [ ] Tempo de parede por fase do validate (preflight, probe, 2ª passagem, cofre, catálogo).
- [ ] Descarte por host no normalize.
- [ ] Sucesso de playback de VOD no diagnóstico dos clientes.
- [ ] CLI `streamworks cli funnel <run_id>` e card na aba Operações.
- [ ] Gerar o funil do daily `48dc5477`, da full `2057cb55` e do VOD `38c9ec76` como linha de base registrada.

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [ ] Teste com pipeline sintético de ponta a ponta: o `funnel.json` fecha (entrada = saída + perdas) em URLs, canais e títulos.
- [ ] Teste: cada motivo de perda conhecido aparece no funil.

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Métricas do funil em canais e títulos | inexistentes | em todo run | `funnel.json` |
| Custo do funil no run | — | < 30 s | tempo do estágio |

- [ ] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui.
- [ ] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [ ] Merge no `main` com o `CI ok` verde.

## Notas

- Fase 0 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
