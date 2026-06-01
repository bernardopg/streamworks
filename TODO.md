# TODO.md — Streamworks

Itens pendentes apenas. Histórico concluído em [DONE.md](DONE.md). Backlog exploratório e dependências em [PLAN.md](PLAN.md).

Estado verificado em 2026-06-01:

- Testes Python: `314 passed`
- Testes Electron: `36 passed` após typecheck
- Build Electron: `npm --prefix app run build` concluído com sucesso
- Backlog P0/P1/P2/P3: concluído
- P4 implementado nesta rodada: predição determinística de falhas de streams
- Pendências restantes: cobertura mensurada/80%, melhorias de UI auditadas, rewrite Rust/Go condicionado, auditoria externa condicionada

---

## Pendências Ativas

| ID | Área | Prioridade | Status | Critério de conclusão |
| --- | --- | --- | --- | --- |
| P2-TEST-011 | Tests | Média | Aberto | Instalar/rodar `coverage`, publicar percentual real por módulo e elevar cobertura total para 80%+ sem mascarar linhas críticas. |
| P2-UI-001 | UI / Acessibilidade | Alta | Aberto | Ajustar alvos de toque para pelo menos 44x44px nos controles mobile, sidebar, hero, player e cards, mantendo densidade operacional no desktop. |
| P2-UI-002 | UI / Acessibilidade | Alta | Aberto | Reestruturar a busca global com semântica acessível completa (`combobox`/`listbox`, `aria-activedescendant`, opção ativa anunciável) e manter navegação por teclado coberta por testes. |
| P2-UI-003 | UI / Responsividade | Alta | Aberto | Reorganizar controles do player para telas estreitas sem overflow, com agrupamento/wrap responsivo e botões de qualidade/fonte usáveis por toque. |
| P3-UI-004 | UI / Layout | Média | Aberto | Reduzir/adaptar a hero em viewports baixos para preservar o cockpit operacional e deixar mais canais/métricas visíveis no primeiro viewport. |
| P3-UI-005 | Design System | Média | Aberto | Consolidar cores, fundos, blur, sombras e gradientes hardcoded em tokens reutilizáveis, preservando a identidade Streamworks. |
| P3-UI-006 | UI / Contraste | Média | Aberto | Revisar textos `text-ink-600/700` em superfícies escuras e garantir contraste adequado para metadados, estados secundários e labels. |
| P3-UI-007 | UI / Touch | Média | Aberto | Tornar ações de cards mais descobríveis em dispositivos touch, sem depender apenas de hover/focus para copiar, MPV, favorito e troca de fonte. |
| P4-UI-008 | Identidade Visual | Baixa | Aberto | Definir/aplicar uma tipografia de UI mais distintiva que a pilha de sistema genérica, com fallback local seguro para Electron. |
| P4-UI-009 | UX Writing | Baixa | Aberto | Padronizar microcopy em português, removendo ou traduzindo termos isolados em inglês como `local control`. |
| P4-UI-010 | UX / Diagnóstico | Baixa | Aberto | Melhorar estado de backend offline com ação direta de reconexão/diagnóstico além de comando manual e recarregar. |
| P4-IMP-015 | Performance | Baixa / condicionada | Adiado por evidência | Só iniciar rewrite Rust/Go se validações recorrentes de 100k+ streams provarem gargalo estrutural do Python via benchmark/cProfile. |
| P4-AUDIT-003 | Segurança | Condicionada | Depende de distribuição pública | Contratar auditoria externa antes de distribuição pública/produção com terceiros. |

---

## Auditoria de UI — 2026-06-01

Escopo: revisão estática do frontend Electron/React, com foco em acessibilidade, responsividade, design system, consistência visual e operação em telas densas.

Verificação técnica executada:

- `npm --prefix app run test`: 36 testes Electron passando após typecheck.
- `npm --prefix app run build`: build Electron concluído com sucesso.
- Nenhum arquivo de UI foi alterado durante a auditoria; esta seção registra apenas backlog e critérios.

### Achados de Alta Prioridade

1. Alvos de toque abaixo de 44x44px em controles importantes.
   - Locais observados: menu mobile, botões de expandir categoria, indicadores da hero, qualidade/fonte do player, ações menores dos cards.
   - Risco: operação ruim em touch, maior taxa de erro e menor acessibilidade motora.
   - Arquivos de referência: `TitleBar.tsx`, `Sidebar.tsx`, `Hero.tsx`, `VideoPlayer.tsx`, `ChannelCard.tsx`.

2. Busca global precisa expor melhor a navegação por teclado para tecnologias assistivas.
   - O overlay já tem foco, dialog e navegação por setas, mas os resultados não seguem um padrão semântico completo de `combobox`/`listbox`.
   - Risco: usuário de leitor de tela pode não receber anúncio correto do item ativo.
   - Arquivo de referência: `SearchOverlay.tsx`.

3. Player pode ficar apertado ou sofrer overflow em telas estreitas.
   - A barra inferior concentra muitos controles fixos na mesma linha.
   - Risco: controles comprimidos, difíceis de tocar ou parcialmente fora da área visível.
   - Arquivo de referência: `VideoPlayer.tsx`.

### Achados de Média Prioridade

1. Hero ocupa espaço excessivo para um cockpit operacional.
   - `min-h-[330px]` valoriza a identidade visual, mas reduz área útil para canais e métricas em notebooks e viewports baixos.
   - Arquivo de referência: `Hero.tsx`.

2. Tokens visuais ainda não cobrem todas as superfícies.
   - Existem cores, fundos, gradientes e blurs hardcoded em componentes.
   - Risco: inconsistência futura e manutenção mais cara da identidade Streamworks.
   - Arquivos de referência: `App.tsx`, `ChannelCard.tsx`, `StatusOverview.tsx`, `SettingsPanel.tsx`, `StatsPanel.tsx`, `index.css`.

3. Contraste de textos secundários deve ser revisado.
   - Usos de `text-ink-600/700` em fundos muito escuros podem ficar fracos para labels, metadados e estados auxiliares.
   - Arquivos de referência: `TitleBar.tsx`, `Sidebar.tsx`, `SearchOverlay.tsx`, `VideoPlayer.tsx`.

4. Ações dos cards dependem demais de hover/focus.
   - No desktop funciona bem; em touch, copiar URL, abrir no MPV, favoritar e trocar fonte ficam menos óbvios.
   - Arquivo de referência: `ChannelCard.tsx`.

### Achados de Baixa Prioridade

1. Tipografia ainda usa pilha de sistema genérica.
   - A identidade Streamworks se beneficiaria de uma fonte de UI mais própria, desde que leve e empacotada de forma segura no Electron.
   - Arquivo de referência: `index.css`.

2. Microcopy mistura português e inglês.
   - Exemplo observado: `local control`.
   - Arquivo de referência: `Sidebar.tsx`.

3. Estado de backend offline pode ser mais acionável.
   - Hoje a tela informa comando manual e recarregar; pode oferecer reconexão, diagnóstico ou abertura de log.
   - Arquivo de referência: `App.tsx`.

### Ordem Recomendada de Execução

1. Resolver `P2-UI-001`, `P2-UI-002` e `P2-UI-003` primeiro, pois impactam uso real, acessibilidade e mobile.
2. Depois executar `P3-UI-004`, `P3-UI-005`, `P3-UI-006` e `P3-UI-007` para fortalecer layout, tokens e consistência visual.
3. Por fim tratar `P4-UI-008`, `P4-UI-009` e `P4-UI-010` como polimento de identidade e experiência.

---

## Próximo Trabalho Técnico Recomendado

1. P2-TEST-011 — medir cobertura real.
   - Pré-requisito: ambiente dev com `coverage` instalado (`python3 -m pip install -e '.[dev]'` ou pacote distro equivalente).
   - Comando alvo: `python3 -m coverage run -m pytest tests/ -q && python3 -m coverage report -m`.
   - Depois: atacar módulos abaixo de 80% por comportamento público, não por teste frágil de implementação.

2. P2-UI-001/P2-UI-002/P2-UI-003 — corrigir pontos críticos da auditoria de UI.
   - Pré-requisito: validar em desktop e viewport mobile no Electron.
   - Depois: adicionar/atualizar testes de teclado e responsividade quando aplicável.

3. P4-IMP-015 — manter como decisão arquitetural, não tarefa imediata.
   - Gate: benchmark real mostrar Python insuficiente para 100k+ streams.
   - Sem gate atingido, manter pipeline Python stdlib-first.

4. P4-AUDIT-003 — preparar quando houver distribuição pública.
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
| Backlog P2/P3 | 0 aberto | ⚠️ reaberto por auditoria de UI em 2026-06-01 |
| Auditoria UI Electron | Documentada | ⚠️ 10 itens abertos em `P2-UI-*`, `P3-UI-*` e `P4-UI-*` |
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
