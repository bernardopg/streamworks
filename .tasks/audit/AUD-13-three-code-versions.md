---
id: AUD-13
title: "Três versões de código rodando ao mesmo tempo"
status: To Do
assignee: bernardopg
parent: AUD-00
priority: High
milestone: M13
sprint: S00
tags: [audit, alto, ops, fase-0]
related_tasks: [OPS-01, AUD-12]
last_updated: 2026-12-10
---
## Descrição

**Nível: Alto.** Um run pedido pelo bot usa código de dois dias atrás, e trocar de branch no checkout muda a produção.

As unidades systemd e os scripts de orquestração rodam do checkout de trabalho. Os jobs rodam na imagem do `origin/main`. O pipeline-runner e o bot ficam na imagem antiga, porque `refresh_image` só faz build do `scheduler` e nunca recria os serviços permanentes.

### Evidência

Auditoria de 2026-12-10 no SHA `7490c22`. [M] é medido e [I] é inferido.

- `compute-versions.json` com `dirty: true` [M].
- pipeline-runner e telegram-bot na imagem `0bce9e54`, sem label de revisão; scheduler em `fa558cb9` (rev `740acc4`) [M].
- `tools/ci/laptop_job.sh:113-117` só faz build do `scheduler` [M].

### Impacto

Runs pela UI ou pelo bot com código velho; um agente trocando de branch altera a produção [M].

### Abordagem correta

Tudo que roda em produção vem do export do `main`: unidades, scripts e imagens. Depois de um rebuild, os serviços permanentes são recriados.

## Passos de implementação

- [ ] Instalar unidades e scripts a partir do export do `main`, nunca do checkout de trabalho.
- [ ] `up -d --no-deps pipeline-runner telegram-bot` depois do rebuild.
- [ ] Label de revisão em todas as imagens e alerta quando divergirem.

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [ ] Teste de script: depois do refresh, todos os serviços têm a mesma label de revisão (compose sintético).

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Revisões distintas em produção | 3 | 1 | `docker inspect` + `compute-versions.json` |

- [ ] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui.
- [ ] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [ ] Merge no `main` com o `CI ok` verde.

## Notas

- Fase 0 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
