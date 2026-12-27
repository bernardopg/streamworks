---
name: streamworks-test-coverage
description: Medir e aumentar a cobertura de testes de qualquer componente do StreamWorks (pipeline, Control Room, tools, Hub React, Electron, Android, relatório estático) e testar o app completo de verdade. Use para metas ou regressões de cobertura, para tarefas COV-*, e para defeitos e diagnósticos achados ao escrever testes.
---

# Cobertura de testes do StreamWorks

Leia [COVERAGE.md](../../../COVERAGE.md) (estado medido e como medir), o
[plano de cobertura](../../../.tasks/testing/README.md) (metas, ordem e técnicas
para achar bugs reais) e a tarefa `COV-*` do componente. Use as
[regras de planejamento](../../../.tasks/PLANNING.md) para status, WIP e
evidência, e os gates do [AGENTS.md](../../../AGENTS.md) antes de declarar
qualquer coisa pronta.

1. **Baseline em um SHA conhecido.** Registre plataforma, versões (Python,
   Node, JDK), coletor, filtros e contagens cobertas/instrumentadas. Prefira
   o relatório completo do workflow `Coverage` no mesmo SHA (artifact
   `coverage-site`) ou rode os coletores oficiais de `tools/coverage/`.
   Relatório antigo leva o SHA dele. Compare contagens exatas, não só
   porcentagem. 100% só vale com cobertas igual a instrumentadas, declarando
   o que ficou sem instrumentação (shell, `androidTest/`, Playwright, fuzz).
2. **Escolha a lacuna pelo risco e afirme efeito real.** Ordene arquivos e
   branches descobertos pelo LCOV/JaCoCo (`files.json`,
   [INVENTORY.md](../../../.tasks/testing/INVENTORY.md)). Prefira
   comportamento que importa, entrando pelo ponto de entrada normal (rota
   HTTP, comando da CLI, IPC, ViewModel, componente React). Afirme retorno,
   arquivo gravado, linha no SQLite, status e cabeçalho HTTP, evento,
   texto visível ou exit code. Teste que só executa a linha não conta. Use
   diretórios temporários, portas efêmeras, SQLite descartável e fontes,
   EPG e streams sintéticos; nunca o backend de produção, nunca credencial
   real. Registre suíte nova no runner normal (gate do PR) e no coletor.
   Para achar bugs que a cobertura não vê, use as técnicas da seção "Como
   encontrar bugs reais" do plano: E2E contra backend real, pipeline em
   container com escala, mutação, fuzzing, contratos e dispositivos.
3. **Capture diagnósticos.** Guarde comando, exit code, contagem de testes e
   stdout/stderr completos em `coverage/` (ignorado pelo git). Leia todo
   warning, erro, log inesperado e falha: com `-W error`, warning é falha.
   Registre na tarefa ou no PR cada diagnóstico distinto, quantas vezes
   apareceu e o destino dele (log esperado de caminho de erro, falha de
   ferramenta, defeito de produto). Antes de copiar trecho, remova URL de
   fonte, IP, token e caminho pessoal: o repositório é público.
4. **Defeito vira registro e teste.** Quando um teste expõe defeito,
   reproduza com o menor caso determinístico. Registre caminho e símbolo,
   ambiente, esperado e observado, impacto e causa confirmada em
   [BUGS.md](../../../.tasks/testing/BUGS.md), na tarefa dona e na memória
   Headroom do repositório (`memory_save`). Corrija a causa, mantenha o
   teste de regressão e confirme que ele falha sem a correção. Rode o mesmo
   reprodutor, casos vizinhos e a suíte da área. Atualize os três registros
   com a correção, o resultado dos testes e os limites que sobram. Teste que
   depende de versão (o piso é Python 3.11) é defeito de teste e também vai
   para o `BUGS.md`.
5. **PR por lote concluído**, quando autorizado. Inclua contagens brutas
   antes/depois, escopo da medição, destino dos diagnósticos e a tarefa
   `COV-*` ligada. Suba o piso do componente em
   `tools/coverage/floors.json` para 0,5 ponto abaixo da nova medição do CI
   (workflow `Coverage` por `workflow_dispatch` no branch) e `min_lines`
   para as linhas medidas. Descer piso, ou tirar componente da regra das
   linhas alteradas, só com `lowered_reason` no `floors.json`: o job
   "Cobertura das linhas alteradas" do PR roda `coverage_ratchet.py guard`
   e reprova sem ele (receita em `COVERAGE.md`, "Quando e como mexer num
   piso"). Atualize checklist e `status` da
   tarefa e rode `python tools/tasks_check.py sync` e `check`. Siga os gates
   do `AGENTS.md` e a preferência do usuário sobre acompanhar o CI. Enquanto
   o PR anda, puxe a próxima lacuna independente.
6. **Repita até um relatório completo e comparável no commit final provar as
   metas** do componente. Medição parcial é reportada como parcial. Para
   toda meta não atingida, cite o SHA medido, o LCOV e a lacuna restante.

## Coletores

```bash
tools/coverage/coverage_python.sh coverage/python     # src/ e tools/, LCOV + JSON
tools/coverage/coverage_hub.sh coverage/hub           # renderer, main e preload
tools/coverage/coverage_android.sh coverage/android   # JaCoCo dos testes JVM
tools/coverage/coverage_android_instrumented.sh coverage/android-instrumented  # emulador ligado
python3 tools/coverage/coverage_report.py coverage/site \
  coverage/python/python.lcov coverage/hub/lcov.info@apps/hub \
  coverage/android/android-unit.xml \
  coverage/android-instrumented/android-instrumented.xml
python3 tools/coverage/coverage_ratchet.py check --floors tools/coverage/floors.json \
  --summary coverage/site/summary.json --lcov coverage/site/merged.lcov --diff-base origin/main
```

O Android precisa de `JAVA_HOME` com JDK 27 (o 17 padrão falha). Teste de tela
vai em `apps/android/app/src/sharedTest/`: roda na JVM com Robolectric, conta na
cobertura e serve também no aparelho (`docs/platforms/android.md`, "Testes de
tela na JVM"). Relatório
focado (um arquivo, um teste) serve para diagnóstico; só o relatório completo
comprova piso de componente.
