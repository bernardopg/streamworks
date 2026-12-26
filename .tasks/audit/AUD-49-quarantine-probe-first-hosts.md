---
id: AUD-49
title: "Vigia de quarentena julga a fonte pelos três primeiros hosts da lista"
status: Done
assignee: bernardopg
parent: AUD-00
priority: Medium
milestone: M13
sprint: S00
tags: [audit, médio, ops, fontes]
related_tasks: [AUD-43]
last_updated: 2026-12-26
---
## Descrição

**Nível: Médio.** O watchdog de 2026-12-12 avisou que uma fonte em quarentena "perdeu estabilidade (9 hosts resolvem mas amostra não responde)". A fonte estava viva: a playlist respondia com 197 canais e, numa amostra aleatória de 12 streams, 6 respondiam.

`probe_quarantined` (`tools/ci/check_sources.py`) monta a lista de hosts na ordem do arquivo e testa só os `MAX_SAMPLES = 3` primeiros que resolvem DNS. Se esses três estão mortos, a fonte inteira é dada como morta; se um deles responde, é dada como viva. O veredito depende da ordem do arquivo, não da saúde da fonte.

### Evidência

- Watchdog de 2026-12-12 09h04: "perdeu estabilidade" para uma fonte com 6/12 da amostra aleatória respondendo [M].
- Os três primeiros hosts da playlist: um redireciona (301) e dois não respondem [M].

### Impacto

Alerta falso de perda de estabilidade e, no sentido contrário, sugestão de reativar uma fonte por um único host vivo no topo. A decisão de quarentena e revive fica com ruído.

### Abordagem correta

Amostra espalhada pela lista (sorteio com semente estável por fonte e dia, para o resultado ser reproduzível), com mais de três hosts e veredito por proporção, no mesmo critério do revive (`amostra N/M ok`).

## Passos de implementação

- [x] Amostra de hosts sorteada com semente estável, não os primeiros da lista. `_sample_hosts`: até 400 hosts da playlist, 8 sorteados com `random.Random` e semente `URL|data` (a sonda recebe a URL, não o nome).
- [x] Veredito por proporção de respostas na amostra, com o detalhe "N/M hosts da amostra respondem" na mensagem. Viva com 25% ou mais (`MIN_ALIVE_RATIO`); host que não resolve DNS conta como sem resposta.
- [x] Redirecionamento (301/302) seguido antes de contar como falha. O `urllib` do vigia já segue; o 301 da conferência manual veio de um `curl` sem `-L`. Nada a mudar.

## Critérios de aceite

### Testes

- [x] Teste: playlist com os três primeiros hosts mortos e o resto vivo é dada como viva (falha sem a correção). `test_probe_does_not_judge_the_source_by_its_first_hosts`.
- [x] Teste: playlist com só o primeiro host vivo e o resto morto não é dada como estável. `test_probe_needs_more_than_one_live_host_at_the_top`.
- [x] Teste: mesma fonte e mesma data dão a mesma amostra. `test_probe_sample_is_stable_within_a_day_and_changes_after`; e `test_probe_counts_only_hosts_that_resolve` para o DNS.

### Verificação em produção

- [x] O watchdog seguinte ao deploy traz "N/M hosts respondem" para fontes em quarentena, sem o aviso falso da fonte de 2026-12-12.
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto. `ruff check`, `ruff format --check`, `mypy src`, pytest 3.11 com cobertura (3.690 passed, TOTAL 99%), site `npm test`/`build`, `tasks_check`, `check_release_metadata`.
- [x] Merge no `main` com o `CI ok` verde.

## Notas

- Achado na conferência manual dos alertas do watchdog de 2026-12-12.
- Nomes e URLs das fontes ficam fora do repositório.
- 2026-12-12: com a correção, a sonda da mesma fonte do alarme falso deu "4/8 hosts da amostra respondem" (viva), a partir da máquina de cálculo.
- 2026-12-26: conferido em produção. Os watchdogs de 2026-12-25 e 2026-12-26 trazem "N/8 hosts da amostra respondem" em todos os avisos de quarentena.
