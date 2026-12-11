---
id: AUD-42
title: "Execuções do host paradas desde a migração do cálculo"
status: Done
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

- [x] `publish_to_host.sh` leva `run-*.json` e grava `data/run-state/publish-source.json` no host. O teste usa `rsync` de verdade e confere a lista exata de arquivos; temporários `.run-*` e `vod-bootstrap.pid` ficam no laptop.
- [x] `run_state.py finish` grava `results` lidos do log do run, a partir de `log_offset`. O offset é medido no `start` e de novo quando o lock vem; run `skipped` nunca recebe `results` (achado da revisão: o daily que esperava o lock herdava o resumo de quem o segurava).
- [x] `full_run_history` usa `results` do estado quando houver e mostra como `interrupted` o run "running" além de `IPTV_RUN_STALE_HOURS` (padrão 24), sem mudar o arquivo.
- [x] `/api/run-history` diz se o host pode ativar run (`can_activate`, `activate_hint`); a ativação num host alimentado pela publicação responde 409 com a explicação, depois da autenticação. A dica aponta o comando do contêiner `scheduler`, conferido em dry-run no laptop.
- [x] Hub: sem botão "Ativar" quando não pode, com o motivo uma vez (também com histórico vazio); status "interrompido" em âmbar; motivos `orphaned_after_restart` e `signal_TERM` traduzidos.

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [x] Teste: run "running" além do prazo aparece como `interrupted`, com motivo (`tests/test_run_history_publish_target.py`).
- [x] Teste: `results` do estado aparecem sem o log.
- [x] Teste: `finish` grava `results` a partir do log, inclusive com outro run escrevendo no mesmo log durante a espera do lock.
- [x] Teste: ativação em host alimentado pela publicação responde 409 e o Hub esconde o botão (`RunHistoryPanel.test.tsx`). Sem a correção: 17 testes Python e 3 do Hub falham.
- [x] E2E da aba Execuções contra o servidor real (COV-12): `apps/hub/e2e/runHistory.spec.ts`, host de publicação e backend local, com o 409 sem mudar `current.json`.

### Verificação em produção

- [x] Depois do deploy, a aba Execuções do host mostra o daily mais recente do laptop até 1 h depois do publish. Em 2026-12-11, às 19h30 (-03), o host em `63d7324` listava `ef729713` (VOD), `d58fad7c` e `22af809b` (daily) e `2057cb55` (full), todos da máquina de cálculo. O publish das 19h18 caiu antes por arquivo de root no host (ver `.tasks/testing/BUGS.md`), corrigido no PR seguinte.
- [x] Nenhum run aparece "em execução" sem processo: `d7841063` chegou do laptop como `interrupted` (`orphaned_after_restart`), e `/api/run-history` devolve `can_activate: false` com a dica.
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto (lista no PR #137).
- [x] Merge no `main` com o `CI ok` verde: PR #137 (`63d7324`).

## Notas

- Achado na revisão visual do Hub de 2026-12-11 (PR #129).
- Os runs encerrados antes do PR #137 chegam ao host sem `results` e aparecem sem números; não houve preenchimento retroativo, porque o log do dia mistura mais de um run.
- O Atheris (hls) do PR #137 reprovou por um invariante do harness, não do relay; corrigido no PR #138.
