---
id: AUD-49
title: "Vigia de quarentena julga a fonte pelos três primeiros hosts da lista"
status: To Do
assignee: bernardopg
parent: AUD-00
priority: Medium
milestone: M13
sprint: S00
tags: [audit, médio, ops, fontes]
related_tasks: [AUD-43]
last_updated: 2026-12-12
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

- [ ] Amostra de hosts sorteada com semente estável (nome da fonte + data), não os primeiros da lista.
- [ ] Veredito por proporção de respostas na amostra, com o detalhe "N/M hosts respondem" na mensagem.
- [ ] Redirecionamento (301/302) seguido antes de contar como falha.

## Critérios de aceite

### Testes

- [ ] Teste: playlist com os três primeiros hosts mortos e metade do resto viva é dada como viva (falha sem a correção).
- [ ] Teste: playlist com só o primeiro host vivo e o resto morto não é dada como estável.
- [ ] Teste: mesma fonte e mesma data dão a mesma amostra.

### Verificação em produção

- [ ] O watchdog seguinte ao deploy traz "N/M hosts respondem" para fontes em quarentena, sem o aviso falso da fonte de 2026-12-12.
- [ ] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [ ] Merge no `main` com o `CI ok` verde.

## Notas

- Achado na conferência manual dos alertas do watchdog de 2026-12-12.
- Nomes e URLs das fontes ficam fora do repositório.
