---
id: AUD-52
title: "Daily publica queda grande do catálogo sem trava"
status: Done
assignee: bernardopg
parent: AUD-00
priority: High
milestone: M13
sprint: S00
tags: [audit, alto, pipeline, publicacao]
related_tasks: [AUD-51, AUD-20, AUD-19]
last_updated: 2026-12-17
---
## Descrição

**Nível: Alto.** O daily de 2026-12-15 publicou 8.261 streams, contra 54.761 na véspera (−85%), e nada segurou a publicação. A trava de qualidade (`iptv_quality.full_quality_gate`) só vale para a full; o daily publica qualquer resultado que termine sem erro.

A causa daquele dia foi uma fonte grande que passou a responder HTTP 200 só com o cabeçalho `#EXTM3U`. O fetch contava isso como sucesso, e o raw da véspera não foi reaproveitado. Isso foi corrigido no PR #197 (playlist sem entrada conta como falha e entra a recuperação por cache), e o daily manual da mesma tarde recuperou a fonte e publicou 54.486. A falta de trava continua: a próxima causa de queda vai passar do mesmo jeito.

### Evidência

- Run `909aa9a5` (daily de 2026-12-15 04:00): 15.299 no pool BR normalizado e 8.261 publicados; run `fd50a00d` (véspera): 63.716 e 54.761 [M].
- Uma fonte foi de 109.170 entradas para zero; o raw do dia tinha 8 bytes [M].
- `post_publish` terminou `ok` e o status do run não foi degradado [M].
- Run `c208589e` (daily manual de 2026-12-15 17:15, já com o #197): 54.486 publicados [M].

### Impacto

Os clientes trocam um catálogo bom por um ruim, e o Android e a caixa apagam do cache os pedaços do catálogo anterior. A queda fica no ar até o daily seguinte.

### Abordagem correta

O daily compara o conjunto a publicar com o último publicado. Queda acima de um limite (por exemplo 30% dos publicados ou do pool normalizado) não troca o snapshot no host: o run termina como `held`, mantém o snapshot anterior e avisa no Telegram com a contagem por fonte que mais caiu. O operador libera à mão, com uma flag, quando a queda for esperada.

## Passos de implementação

- [x] Medir a variação normal de publicados entre dailies seguidos (últimos 30 runs) para escolher o limite. 30 pares (2026-11-13 a 2026-12-16, `performance_history.json`): pior queda normal de publicados −5,4%; acima de 10% só −59,9% (escopo BR, pedido), −76,3% e −85,1% (falhas) [M]. O pool normalizado caiu 36–38% em duas mudanças de configuração sem perder publicados, então ele só informa. Limite: 30% dos publicados.
- [x] Trava no daily antes de publicar (`src/publish_guard.py`, `_publication_guard`): queda de publicados acima do limite grava o snapshot sem trocar o ponteiro nem o `current/` legado, pula `post_publish` e cutover, e o run termina `held` (exit 3; run-state `failed`, motivo `publication_held`).
- [x] Mensagem do Telegram com as fontes que mais perderam entradas em relação ao run anterior (`run_pipeline_remote.sh`, evento `held`, texto de `held-<run_id>.json`).
- [x] Liberação manual documentada (flag ou comando), sem editar arquivo à mão: `streamworks cli publish-held --run-id` e `IPTV_PUBLISH_ALLOW_DROP=1` ([catalog.md](../../docs/operations/catalog.md), "Publicação segurada pela trava de queda").

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real.

- [x] Teste: queda de 85% segura a publicação e mantém o snapshot anterior (`tests/test_publish_guard.py`, `test_daily_holds_a_large_drop_and_release_publishes_it`).
- [x] Teste: variação dentro do limite publica normalmente (`test_a_drop_within_the_limit_publishes`, `test_growth_is_never_held`).
- [x] Teste: a liberação manual publica um run segurado (mesmo teste de ponta a ponta; `test_allow_drop_publishes_the_drop`; `test_runner_reports_a_held_publication`).

### Verificação em produção

- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [x] Merge no `main` com o `CI ok` verde.

## Notas

- 2026-12-15: achado na análise do daily de `909aa9a5`. O registro do defeito da fonte vazia está em [BUGS.md](../testing/BUGS.md), "Fonte esvaziada derrubou 85% do catálogo publicado pelo daily".
- 2026-12-16: merge do PR #210 (`b14af11`) com o `CI ok` verde. Gates locais antes do merge: pytest completo com 4.050 testes e 99,40% de cobertura, ruff, mypy, ShellCheck 0.12.0, `tasks_check`, `check_release_metadata`, site e gitleaks, todos com exit 0. O primeiro daily com a trava é o de 2026-12-17.
- 2026-12-17, primeiro daily com a trava (`57be9149`): publicou sem segurar. `publication_guard`: `dentro_do_limite`, publicados 54.609 → 55.064 (−0,8% de queda, ou seja, alta) contra a full `38ab6dac`, pool 63.794 → 64.050, limite 30%.
