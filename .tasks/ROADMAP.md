# Roadmap do StreamWorks

Atualizado em 2026-12-03. Método e regras em [PLANNING.md](PLANNING.md).

Foco: provar com testes reais que o app completo (pipeline, Control Room, Hub
desktop/PWA e Android) funciona, e achar bugs antes do usuário. A cobertura é o
instrumento de medida, não a meta em si: cada tarefa pede asserções sobre efeito
observável, e defeito achado vira teste de regressão.

O backlog operacional (deploy no homelab, fontes, memória do pipeline em
produção) fica no `TODO.md` local, fora do repositório público.

## Calendário de sprints

| Sprint | Datas | Milestone | Foco |
|---|---|---|---|
| [S01](sprints/S01.md) | 2026-12-03 a 2026-12-16 | M1 | Baseline publicado, workflow de cobertura e pisos ativos |

Sprints futuros são abertos no planning, puxando do backlog do milestone atual.

<!-- board:begin progress -->
## Progresso

_Gerado do front matter por `python tools/tasks_check.py sync`. Não edite à mão._

| Milestone | Done | In Progress | To Do | Progresso |
|---|---|---|---|---|
| M1 — Cobertura medida e publicada | 0 | 3 | 1 | 0% |
| M2 — Lacunas de unidade fechadas | 0 | 0 | 8 | 0% |
| M3 — App completo testado de verdade | 0 | 0 | 5 | 0% |

| Sprint | Datas | Done | In Progress | Progresso |
|---|---|---|---|---|
| [S01](sprints/S01.md) | 2026-12-03 a 2026-12-16 | 0/4 | 3 | 0% |
<!-- board:end progress -->

## M1 — Cobertura medida e publicada

**Agora.** Medir todos os componentes no mesmo SHA, publicar relatório e
badges, e travar regressões com pisos e com a catraca de linhas alteradas.
Tarefas: [COV-01](testing/COV-01-baseline-and-inventory.md),
[COV-02](testing/COV-02-coverage-workflow.md),
[COV-03](testing/COV-03-floors-and-ratchet.md).

## M2 — Lacunas de unidade fechadas

**Depois.** Levar cada componente à meta do [plano](testing/README.md):
backend mantido em 100% com teste de mutação, `tools/` a 90%, Hub React a 95%,
Electron main a 80%, Android unitário a 60%, dashboard estático instrumentado.
Tarefas: COV-04 a COV-11.

## M3 — App completo testado de verdade

**Mais tarde.** Testes ponta a ponta contra backend real, pipeline completo em
container com fixtures de escala, dispositivos e simuladores reais, fuzzing
ampliado e validação final do épico. Tarefas: COV-12 a COV-16.
