---
id: AUD-22
title: "Cache de válido por 7 dias publica URL morta"
status: To Do
assignee: bernardopg
parent: AUD-00
priority: Medium
milestone: M13
sprint: S00
tags: [audit, medio, pipeline, fase-1]
related_tasks: [AUD-02]
last_updated: 2026-12-10
---
## Descrição

**Nível: Médio.** O usuário encontra milhares de canais que não tocam, e o mecanismo que deveria detectar isso nunca dispara.

84% do publicado vem do cache de válido, com TTL fixo de 7 dias. A revalidação de 5% achou 3,2% de mortas, mas o limiar de host degradado (30%) nunca é atingido, então o cache não se adapta.

### Evidência

Auditoria de 2026-12-10 no SHA `7490c22`. [M] é medido e [I] é inferido.

- Daily `48dc5477`: 114.790 das 135.783 válidas vieram do cache [M].
- Amostra de 5%: 348 de 10.726 mortas (3,2%) [M].
- `cache_adaptation.degraded_hosts` vazio [M].

### Impacto

~3,7 mil URLs mortas publicadas por dia [I].

### Abordagem correta

TTL por host proporcional à taxa de decaimento medida na revalidação, com piso e teto.

## Passos de implementação

- [ ] Registrar por host a taxa de decaimento da amostra revalidada.
- [ ] TTL do cache por host derivado dessa taxa (piso 1 dia, teto 7).
- [ ] Ampliar a amostra de revalidação nos hosts com decaimento acima da média.

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [ ] Teste: host com 20% de decaimento recebe TTL menor que host com 1%.
- [ ] Teste: TTL respeita piso e teto.

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Mortas na amostra revalidada | 3,2% | < 1,5% | relatório do validate |
| Duração do validate | 6.803 s | ≤ 7.500 s | relatório do daily |

- [ ] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui.
- [ ] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [ ] Merge no `main` com o `CI ok` verde.

## Notas

- Fase 1 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
