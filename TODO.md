# TODO.md — IPTV Workspace

Itens **pendentes** apenas. Ver [DONE.md](DONE.md) para histórico completo e [PLAN.md](PLAN.md) para backlog exploratório e dependências.

- **Tests** — testes unitários, integração, e2e
- **Improvements** — refatoração, performance, qualidade de código
- **Audit** — segurança, code review, docs

---

## P2 — Melhorias Importantes ✅ CONCLUÍDO (2026-05-28)

Todos os itens P2 foram concluídos. Ver DONE.md para histórico.

---

## Workflow Recomendado

Todo o backlog P0, P1 e P2 foi concluído em 2026-05-28. Ver DONE.md.

### Próximos passos

1. Continuar aumentando cobertura de testes (atual: 246 testes; cobertura estimada ainda abaixo de 80%)
2. P4 restante: ML preditivo, rewrite Rust/Go e auditoria externa — ver PLAN.md

---

## Métricas

| Métrica                    | Alvo                  | Status                                                                                                                                                                                                                |
| -------------------------- | --------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Cobertura de testes        | 80%+                  | ⚠️ 246 testes / ~65% estimado — `tests/test_pipeline_coverage.py` e `tests/test_live_guide.py` ampliam cobertura de pipeline/P4 (2026-05-29)                                                                                    |
| Type hints                 | 100%                  | ✅ 100% em `iptv_pipeline.py` e `iptv_ops.py`                                                                                                                                                                         |
| Bugs P0 abertos            | 0                     | ✅ 0 — P0-BUG-006/007/008 corrigidos em 2026-05-28                                                                                                                                                                    |
| Bugs P1 abertos            | 0-2                   | ✅ 0 — P1-BUG-010/011/012 e P1-AUDIT-010/011 corrigidos em 2026-05-28                                                                                                                                                 |
| Segurança aberta           | 0 high+               | ✅ 0 — P1-AUDIT-010/011 corrigidos em 2026-05-28                                                                                                                                                                      |
| Performance (discover)     | <2 min                | ✅ paralelo (8 workers + cache)                                                                                                                                                                                       |
| Performance (validate 10k) | <10 min               | ⚠️ ~15 min (preset `moderate` com cache)                                                                                                                                                                              |
| Uptime dashboard           | 99%+                  | ✅ rebuild automático em cada update                                                                                                                                                                                  |
| Documentação               | 100% funções públicas | ✅ 37/37 subcomandos documentados em COMMANDS.md; 4 env vars adicionadas em CONFIGURATION.md (2026-05-28)                                                                                                              |
| Perfis configurados        | —                     | ✅ 28 perfis (BR, LATAM, EU, US, temáticos)                                                                                                                                                                           |
| Dead code                  | 0                     | ✅ `_proxy_env_args()` removido                                                                                                                                                                                       |
| Electron prod audit        | 0 high/moderate       | ✅ `npm audit --omit=dev` limpo em 2026-05-27                                                                                                                                                                         |
| Electron dev/build audit   | 0 high/moderate       | ✅ `npm audit` limpo em 2026-05-27                                                                                                                                                                                    |

---

## Notas Gerais

- **Prioridade vs Dificuldade:** Alguns P1 são fáceis (P1-BUG-008), outros difíceis (P1-BUG-005). Considerar ordenar por ROI.
- **Testes:** P0-P1 bugs devem ter testes antes de close.
- **Documentação:** Cada feature P1+ deve ter docs.
- **Reviews:** Código crítico (validate, fetch) requer review por dois olhares antes de merge.
- **Performance:** Baseline antes de otimizar. Usar `cProfile` + benchmark fixtures.
