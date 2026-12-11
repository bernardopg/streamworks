---
id: AUD-23
title: "Bloqueios manuais permanentes e sem custo medido"
status: Done
assignee: bernardopg
parent: AUD-00
priority: Medium
milestone: M13
sprint: S00
tags: [audit, medio, pipeline, fase-1]
related_tasks: [AUD-08, AUD-03]
last_updated: 2026-12-11
---
## Descrição

**Nível: Médio.** Quase 40 mil URLs saem no normalize sem que ninguém saiba quantos canais isso custa.

Hosts de serviços como Pluto, Plex, Tubi, YouTube, Jio e Hotstar estão bloqueados à mão, sem TTL. O critério "0 ok em 3 runs" pode refletir defeito do validador (headers, resolvedor) e não do host. O normalize só registra o total descartado.

### Evidência

Auditoria de 2026-12-10 no SHA `7490c22`. [M] é medido e [I] é inferido.

- Daily `48dc5477`: 39.973 URLs descartadas pela blocklist [M].
- Exemplos: Plex com 3.103 URLs, Jio com 1.107 e YouTube com 166 [M].
- `normalize.json` traz só o total, sem contagem por host [M].

### Impacto

Até 40 mil URLs por run fora do teste, com custo em canais desconhecido [I].

### Abordagem correta

Todo bloqueio tem TTL e motivo, e o custo de cada bloqueio é medido. Um canário mensal retesta uma amostra de cada host bloqueado.

## Passos de implementação

- [x] Formato da blocklist com `expires` e `reason` também nos manuais (`stamp_blocked_hosts_ttl`, comando `hosts-block-ttl`; a expiração já era aplicada por `expire_blocked_hosts`, mas só existia nos auto-bloqueios).
- [x] Contagem de descartes por host e por canal no relatório do normalize (`dropped_blocked_by_host`, `dropped_blocked_hosts_total`).
- [x] Canário mensal: amostra de cada host bloqueado passa pelo validador completo (`blocked_host_canary`, comando `hosts-block-canary`, dia 1 no job `host-block`).

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [x] Teste: bloqueio manual expirado deixa de filtrar (`tests/test_blocklist_ttl.py`).
- [x] Teste: o relatório do normalize traz a contagem por host.

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Descartes pela blocklist | 39.973 | medidos por host e por canal | `normalize.json` |
| Hosts bloqueados sem TTL | ≥ 6 serviços | 0 | `config/blocked_hosts.txt` |

- [x] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui (ver Notas).
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [x] Merge no `main` com o `CI ok` verde.

## Notas

- Medição de 2026-12-11: `normalize.json` do daily `d58fad7c` traz `dropped_blocked_by_host` (50 maiores, com URLs e canais) e `dropped_blocked_hosts_total`; 27.905 URLs descartadas pela blocklist.
- Hosts sem prazo: 35 → 0. Em 2026-12-11, 31 bloqueios manuais com motivo receberam prazo de 30 dias e os 4 sem motivo foram desbloqueados a pedido do dono (backup do arquivo no host de cálculo).
- PR #120 (`985f1e2`), `CI ok` verde.
- 2026-12-11: código e testes no branch `fix/aud-23-blocklist-ttl`. Depois do merge, aplicar `hosts-block-ttl --days 30 --apply` na produção para zerar os bloqueios sem prazo.
- Fase 1 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
