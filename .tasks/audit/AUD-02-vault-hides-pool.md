---
id: AUD-02
title: "Cofre esconde um terço do pool linear, até na full"
status: To Do
assignee: bernardopg
parent: AUD-00
priority: High
milestone: M13
sprint: S00
tags: [audit, critico, pipeline, fase-1]
related_tasks: [AUD-21, AUD-22]
last_updated: 2026-12-10
---
## Descrição

**Nível: Crítico.** Um terço das URLs lineares nunca é testado, e a full, que deveria ser a verdade de campo, herda o mesmo ponto cego.

O cofre (`StreamVault`) põe URLs reprovadas em descanso de 3 a 56 dias por classe de falha, e elas não são testadas nesse período. O gate da full trata esse pulo como intencional (`iptv_quality.py:9`), então a full também não testa um terço do pool. A liberação parcial (probation) retesta só uma fatia, e classes soft (transitório, 403, geo) entram no mesmo descanso longo das definitivas.

### Evidência

Auditoria de 2026-12-10 no SHA `7490c22`. [M] é medido e [I] é inferido.

- Daily `48dc5477`: 80.384 URLs não testadas por estarem no cofre (34,8% do normalizado) [M].
- Full `2057cb55`: 84.466 URLs no cofre (34,2%) [M].
- A probation do daily recuperou 303 de 4.367 retestadas (6,9%) [M].
- Comentário em `src/iptv_pipeline.py:656-661`: 30% de uma amostra de 200 URLs do cofre respondia [M].
- Classes soft descansam de 3 a 56 dias (`src/iptv_vault.py:57-89`) [M].

### Impacto

De ~5,5 mil (6,9%) a ~24 mil (30%) URLs vivas escondidas por run [I].

### Abordagem correta

A full é o único run sem cache e deve testar tudo, inclusive o cofre. Ela passa a recalibrar o cofre: quem respondeu sai, e a taxa de recuperação por classe ajusta o tempo de descanso. Classes soft não ganham descanso longo.

## Passos de implementação

- [ ] Flag `ignore_vault` ligada na full; o gate da full deixa de aceitar o pulo do cofre como intencional.
- [ ] Ao fim da full, liberar do cofre toda URL que respondeu e gravar a taxa de recuperação por classe.
- [ ] Limitar o descanso das classes soft (transitório, 403, geo) a no máximo 3 dias.
- [ ] Descanso por classe passa a ser derivado da taxa medida na full anterior, com teto configurável.
- [ ] Relatório do cofre por classe: entradas, saídas, recuperadas na full.

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [ ] Teste: com `ignore_vault`, uma URL em descanso é testada; sem a flag, é pulada.
- [ ] Teste: URL do cofre aprovada na full sai do cofre e o descanso da classe é recalculado.
- [ ] Teste: classe soft nunca recebe descanso acima do teto.
- [ ] Teste do gate da full: pulo do cofre deixa de contar como cobertura.

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| URLs no cofre sem teste na full | 84.466 | 0 | `not_tested_reasons` da full |
| URLs recuperadas do cofre na full | não medido | medido por classe | relatório do cofre |
| Canais com variante ok no daily seguinte | 75.035 | > 75.035 | `funnel.json` (AUD-19) |
| Duração da full | 7h16 | ≤ 9h | run-state da full |

- [ ] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui.
- [ ] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [ ] Merge no `main` com o `CI ok` verde.

## Notas

- Fase 1 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
