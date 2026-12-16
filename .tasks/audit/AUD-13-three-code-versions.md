---
id: AUD-13
title: "Três versões de código rodando ao mesmo tempo"
status: Done
assignee: bernardopg
parent: AUD-00
priority: High
milestone: M13
sprint: S00
tags: [audit, alto, ops, fase-0]
related_tasks: [OPS-01, AUD-12]
last_updated: 2026-12-16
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

- [x] Scripts dos jobs saem da exportação do `main`: o `laptop_job.sh` do checkout só chama
      `tools/ci/run_from_main.sh`, que exporta o `origin/main` (prazo de 60 s, lock da
      exportação), liga o `.env` do checkout e executa o `laptop_job.sh` exportado. Git vem do
      checkout (`STREAMWORKS_REPO`). As unidades systemd seguem apontando para o checkout, sem
      reinstalação: só o lançador roda de lá.
- [x] `recreate_services` recria `pipeline-runner` e `telegram-bot` depois do rebuild, só com
      `data/pipeline-queue/running/` vazio, para não matar um run da fila.
- [x] Uma imagem só: runner, bot e jobs usam a mesma tag, e o rebuild grava a revisão no label
      (já existia). Rodando da exportação, a imagem é reconstruída na revisão dela, sem
      depender do GitHub; o alerta de divergência fica com o card de versões (AUD-33).

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [x] Testes em `tests/test_deploy_host.py`: `test_jobs_run_the_main_export_not_the_working_branch`
      (o branch nunca roda; revisão nova chega no job seguinte; o `.env` sobrevive à
      reexportação), `test_unreachable_origin_keeps_the_previous_export`,
      `test_without_any_export_the_checkout_runs_and_warns` e
      `test_laptop_job_delegates_to_the_launcher_and_recreates_idle_services`.

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Revisões distintas em produção | 3 | 1 | `docker inspect` + `compute-versions.json` |

- [x] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui.
      Em 2026-12-16 01:00, `docker inspect` e `compute-versions.json`: na máquina de cálculo,
      uma revisão só (`7a26f62`) no `pipeline-runner`, no `telegram-bot`, na imagem
      `streamworks-local` e nos jobs (checkout, imagem e `main` iguais no
      `compute-versions.json`, sem alterações locais). Antes eram 3. O host de publicação
      roda a revisão do último deploy (`d24da69`), que muda só quando o `main` toca arquivo do
      host (AUD-12); as duas são ancestrais do `main` e a máquina de cálculo acompanha o
      `main` no começo de cada job.
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto. No PR #105.
- [x] Merge no `main` com o `CI ok` verde. PR #105.

## Notas

- 2026-12-10: implementada no branch `fix/aud-13-jobs-from-main`. Motivação concreta no
  mesmo dia: com o checkout no branch da AUD-07, o timer de publicação rodou o script do
  branch na produção antes do merge. E com o GitHub inacessível desta máquina, o
  `refresh_image` não reconstruía a imagem; da exportação ele usa a revisão local.
- Fase 0 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
