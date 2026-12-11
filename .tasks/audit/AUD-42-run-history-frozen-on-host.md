---
id: AUD-42
title: "Execuções do host paradas desde a migração do cálculo"
status: To Do
assignee: bernardopg
parent: AUD-00
priority: High
milestone: M13
sprint: S00
tags: [audit, alto, ops, hub]
related_tasks: [AUD-33, AUD-07, COV-12]
last_updated: 2026-12-11
---
## Descrição

**Nível: Alto.** A aba Operações → Execuções do host mostra um daily "em execução" desde 05/12 e nenhum run do laptop.

Desde 2026-12-05 o cálculo roda no laptop e o host só recebe a publicação. O `publish_to_host.sh` (bloco AUD-33) leva do `data/run-state/` só `latest-*`, `aux-*`, `schedule`, `compute-versions` e `host-deploy`. Os arquivos por run (`run-<id>.json`) ficam no laptop.

### Evidência

Medição de 2026-12-11 no host, `main` em `a0c9cb1`. [M] é medido e [I] é inferido.

- `/api/run-history?limit=3` devolve `d7841063` daily "running" desde 2026-12-05T03:00Z, `3194aa95` "skipped" de 04/12 e `8382f868` "failed" de 03/12 [M].
- O host tem 195 arquivos em `data/run-state/`, nenhum do daily `d58fad7c` de 11/12 [M].
- O laptop tem 208 arquivos (832 KB), com `run-d58fad7c…json` e `run-ef729713…json` completos [M].
- O `run-d7841063` do host nunca recebeu estado terminal: o daily foi interrompido na migração [I].
- Os resultados (`validate: concluido total=… valid=…`) vêm do log do run, que o host não tem [M].
- A ação "Ativar run" do host troca o `current.json` dele, e o próximo ciclo do `publish_to_host.sh` volta para o run do laptop [I].

### Impacto

A tela que orienta decisões sobre runs mostra um run fantasma, esconde os reais e oferece uma ação que é desfeita em minutos.

### Abordagem correta

Publicar o estado por run, gravar os resultados no próprio estado ao terminar, tratar run sem conclusão por tempo demais como interrompido e não oferecer no host uma ativação que a publicação desfaz.

## Passos de implementação

- [ ] `publish_to_host.sh` leva `run-*.json` e grava `data/run-state/publish-source.json` no host.
- [ ] `run_state.py finish` grava `results` lidos do log do run.
- [ ] `full_run_history` usa `results` do estado quando houver e mostra como `interrupted` o run "running" além do prazo.
- [ ] `/api/run-history` diz se o host pode ativar run; a ativação num host alimentado pela publicação responde 409 com a explicação.
- [ ] Hub: sem botão "Ativar" quando não pode, com o motivo; status "interrompido" legível.

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [ ] Teste: run "running" além do prazo aparece como `interrupted`, com motivo.
- [ ] Teste: `results` do estado aparecem sem o log.
- [ ] Teste: `finish` grava `results` a partir do log.
- [ ] Teste: ativação em host alimentado pela publicação responde 409 e o Hub esconde o botão.
- [ ] E2E da aba Execuções contra o servidor real (COV-12).

### Verificação em produção

- [ ] Depois do deploy, a aba Execuções do host mostra o daily mais recente do laptop até 1 h depois do publish.
- [ ] Nenhum run aparece "em execução" sem processo.
- [ ] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [ ] Merge no `main` com o `CI ok` verde.

## Notas

- Achado na revisão visual do Hub de 2026-12-11 (PR #129).
