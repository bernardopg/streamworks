# TODO.md — Streamworks

Itens pendentes apenas. Histórico concluído em [DONE.md](DONE.md). Backlog exploratório e dependências em [PLAN.md](PLAN.md).

Estado verificado em 2026-05-31:

- Testes Python: `314 passed`
- Testes Electron: `36 passed` após typecheck
- Backlog P0/P1/P2/P3: concluído
- P4 implementado nesta rodada: predição determinística de falhas de streams
- Pendências restantes: cobertura mensurada/80%, rewrite Rust/Go condicionado, auditoria externa condicionada

---

## Pendências Ativas

| ID | Área | Prioridade | Status | Critério de conclusão |
| --- | --- | --- | --- | --- |
| P2-TEST-011 | Tests | Média | Aberto | Instalar/rodar `coverage`, publicar percentual real por módulo e elevar cobertura total para 80%+ sem mascarar linhas críticas. |
| P4-IMP-015 | Performance | Baixa / condicionada | Adiado por evidência | Só iniciar rewrite Rust/Go se validações recorrentes de 100k+ streams provarem gargalo estrutural do Python via benchmark/cProfile. |
| P4-AUDIT-003 | Segurança | Condicionada | Depende de distribuição pública | Contratar auditoria externa antes de distribuição pública/produção com terceiros. |

---

## Próximo Trabalho Técnico Recomendado

1. P2-TEST-011 — medir cobertura real.
   - Pré-requisito: ambiente dev com `coverage` instalado (`python3 -m pip install -e '.[dev]'` ou pacote distro equivalente).
   - Comando alvo: `python3 -m coverage run -m pytest tests/ -q && python3 -m coverage report -m`.
   - Depois: atacar módulos abaixo de 80% por comportamento público, não por teste frágil de implementação.

2. P4-IMP-015 — manter como decisão arquitetural, não tarefa imediata.
   - Gate: benchmark real mostrar Python insuficiente para 100k+ streams.
   - Sem gate atingido, manter pipeline Python stdlib-first.

3. P4-AUDIT-003 — preparar quando houver distribuição pública.
   - Gate: release público/produção com terceiros.
   - Entregáveis: escopo, threat model, artefatos de build, relatório externo.

---

## Métricas

| Métrica | Alvo | Status |
| --- | --- | --- |
| Testes automatizados | Verde | ✅ 314 testes Python + 36 testes Electron passando |
| Cobertura de testes | 80%+ | ⚠️ Pendente de medição real; `coverage` não está instalado no ambiente atual |
| Bugs P0 abertos | 0 | ✅ 0 |
| Bugs P1 abertos | 0-2 | ✅ 0 |
| Backlog P2/P3 | 0 aberto | ✅ concluído |
| P4-FEAT-018 ML/predição | Implementado | ✅ modelo determinístico auditável em `src/iptv_predictive.py` |
| P4-FEAT-019 QoS | Implementado | ✅ `src/iptv_qos.py` |
| P4-FEAT-020 Live guide | Implementado | ✅ `src/iptv_live.py` |
| P4-FEAT-021 Cloud sync | Implementado | ✅ comandos cloud-sync |
| P4-FEAT-022 Mobile web | Implementado | ✅ Streamworks responsivo |
| Performance validate 10k | <10 min | ⚠️ ~15 min em preset `moderate`; rewrite só se benchmark justificar |
| Segurança high+ aberta | 0 | ✅ 0 conhecido; auditoria externa ainda condicionada |
| Documentação de comandos | 100% subcomandos | ✅ 37/37 documentados |

---

## Critérios para Não Reabrir Tarefa

- Não reabrir P4-IMP-015 sem benchmark reproduzível.
- Não reabrir P4-AUDIT-003 como tarefa interna: auditoria externa depende de fornecedor/escopo.
- Não marcar cobertura 80% por estimativa; somente `coverage report` real vale.
- Todo novo item funcional deve entrar com teste de regressão antes de produção.
