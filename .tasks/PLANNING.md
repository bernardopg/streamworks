# Planejamento do StreamWorks

Fonte única do que fazer, em que ordem e quanto falta. O que não está aqui ou em
uma tarefa de `.tasks/` não está planejado.

Tudo em `.tasks/` é escrito em pt-BR. Os valores de `status` e `priority`
ficam em inglês (`To Do`, `In Progress`, `Done`; `High`, `Medium`, `Low`)
porque o schema e o validador usam esses literais.

O repositório é público: nada de hostname, IP, caminho pessoal, credencial,
nome de fonte privada ou dado do homelab em `.tasks/`. O backlog operacional
(homelab, deploy, fontes reais) continua no `TODO.md` local, que não é
versionado (`tests/test_repo_hygiene.py`).

## Método

**Scrumban solo**: cadência de Scrum (sprints curtos com meta, review e retro)
com fluxo de Kanban (limite de WIP, puxar a próxima tarefa do topo do backlog).

- Sprints de **duas semanas**, cada um com uma **meta** de uma frase.
- **Limite de WIP: 2 tarefas** `In Progress` por sprint. Termine antes de começar outra.
- Roadmap em **Agora / Depois / Mais tarde** por milestone.
- **Toda tarefa aberta tem `milestone` e `sprint`** (desde 2026-12-09). Os
  sprints futuros são um plano de backlog, como no WingDrive: o planning de
  cada sprint revisa a lista e move para o seguinte o que não couber. Tarefa
  `In Progress` entra no sprint em que deve terminar, respeitando o WIP.
- Prioridade do backlog: risco de quebrar o playback ou perder o catálogo vem
  primeiro; depois, o que mais acha bug real por hora de trabalho.

## Hierarquia

```
Roadmap (ROADMAP.md)
└── Milestone  M1, M2, ...        resultado entregável ("cobertura medida e publicada")
    └── Épico  COV-00             tarefa com a tag `epic`; agrupa o trabalho de uma área
        └── Tarefa  COV-06        unidade de trabalho com critérios de aceite
Sprint (sprints/SNN.md)           caixa de tempo; puxa tarefas de um milestone
Backlog                           tarefas `To Do` de um milestone sem `sprint`
```

Cada tarefa registra a hierarquia no front matter:

```yaml
---
id: COV-06
title: "Ferramentas (tools/): de 73,5% para 90%"
status: To Do
assignee: bernardopg
parent: COV-00      # épico
priority: Medium
milestone: M2       # milestone do roadmap
sprint: S02         # só depois de comprometida com um sprint
tags: [coverage, testing, tools]
related_tasks: [COV-03]
last_updated: 2026-12-03
---
```

O schema está em [task.schema.json](task.schema.json). O corpo segue sempre as
seções `## Descrição`, `## Passos de implementação` (checklist),
`## Critérios de aceite` (checklist) e, se precisar, `## Notas`.

## Áreas

| Pasta | Prefixo | Conteúdo |
|---|---|---|
| `testing/` | `COV` | Plano de cobertura, testes reais do app, bugs achados e inventário |
| `site/` | `SITE` | Site público em `site/`: conteúdo, capturas e publicação |
| `android/` | `ATV`, `UX` | App Android: Android 7+ e TV (`ATV`); design e desempenho de celular e TV (`UX`) |
| `pipeline/` | `PIPE` | Pipeline: memória, tempo de validação, fontes e qualidade publicada |
| `config/` | `CFG` | Configuração ao vivo: catálogo, recarga, segredos e UI de Configurações |
| `hub/` | `HUB` | Hub desktop e PWA: player, iOS e distribuição |
| `addons/` | `ADD` | Addons, listas e contas do usuário, torrents e servidores remotos |
| `catalog/` | `CAT` | Catálogo único: classificação, famílias, referência, índice, playlists por país |
| `ops/` | `OPS` | Implantação contínua, imagens, host de publicação, alertas e versões |
| `ios/` | `IOS` | App nativo para iOS por sideload: build sem assinatura, SideStore, reassinatura |
| `tizen/` | `TZN` | App para TV Samsung (Tizen): `.wgt`, modo desenvolvedor, certificados, controle remoto |

Área nova ganha pasta e prefixo próprios (`hub/`, `HUB`; `android/`, `AND`;
`pipeline/`, `PIPE`) quando a primeira tarefa dela entrar.

## Definition of Ready (entra no sprint)

- Critérios de aceite verificáveis escritos na tarefa.
- `milestone` preenchido e dependências resolvidas.
- Para cobertura: baseline do componente com SHA e contagens
  (cobertas/instrumentadas) registrado na tarefa ou no [inventário](testing/INVENTORY.md).

## Definition of Done (sai do sprint)

- Todo critério de aceite marcado `[x]` com evidência (teste, comando ou verificação em runtime).
- Gates do `AGENTS.md` verdes para o que mudou (tabela "Quando cada gate é
  obrigatório"), com exit code 0 visto.
- Defeito achado registrado em [BUGS.md](testing/BUGS.md) com teste de regressão.
- Piso de cobertura subido em `tools/coverage/floors.json` quando a medição subiu.
- Tarefa em `status: Done` com `last_updated` atual; sprint atualizado;
  `python tools/tasks_check.py check` limpo.
- Merge no `main` com mensagem em Conventional Commits e o check `CI ok` verde.

## Rituais

| Quando | O quê | Onde registrar |
|---|---|---|
| Início do sprint | Planning: meta e tarefas puxadas do backlog | `sprints/SNN.md`, campo `sprint` das tarefas |
| Toda sessão | Atualizar checklists e status das tarefas tocadas | arquivo da tarefa e log do sprint |
| Toda noite (automático) | Workflow `Coverage` mede tudo e confere os pisos | resumo do run, artifact `coverage-site`, Pages |
| Fim do sprint | Review (o que entrou) e retro (o que muda) | última seção de `sprints/SNN.md` |
| Fim do sprint | Tarefas inacabadas voltam ao backlog ou vão ao próximo sprint | campo `sprint` |
| Fim de milestone | Atualizar `ROADMAP.md` (Agora/Depois/Mais tarde) | `ROADMAP.md` |

## Quadros gerados

O **Quadro** de cada sprint e o **Progresso** do roadmap são gerados do front
matter, entre marcadores `<!-- board:begin … -->` e `<!-- board:end … -->`.
Não edite essas tabelas à mão: `python tools/tasks_check.py sync` as refaz, e
o CI (job "Metadados de release") reprova quando estão desatualizadas. O resto
do sprint (meta, ordem de compromisso, log, review e retro) é escrito à mão.

Os checklists de épico (`- [ ] [COV-06](COV-06-tools.md): ...`) também são
conferidos: cada filho aparece no checklist do épico e fica `[x]` exatamente
quando está `Done`. O `sync` corrige a marcação.

## Comandos

```bash
python tools/tasks_check.py check                      # schema, referências, WIP, quadros
python tools/tasks_check.py sync                       # refaz quadros e checklists de épicos
python tools/tasks_check.py list --sprint S01          # quadro do sprint
python tools/tasks_check.py list --milestone M2 --status "To Do"   # backlog do milestone
```

Arquivos de planejamento (`PLANNING.md`, `ROADMAP.md`, `BACKLOG.md`,
`sprints/SNN.md`, `testing/README.md`, `testing/BUGS.md`,
`testing/INVENTORY.md`) não começam com `<ID>-`, então o validador não os
trata como tarefas.
