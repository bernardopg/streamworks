---
id: AUD-05
title: "Preflight HLS resolve a URL filha contra a base errada"
status: To Do
assignee: bernardopg
parent: AUD-00
priority: High
milestone: M13
sprint: S00
tags: [audit, critico, pipeline, fase-1]
related_tasks: [PIPE-05, AUD-21]
last_updated: 2026-12-10
---
## Descrição

**Nível: Crítico.** Quase um terço das reprovações do daily vem de URL montada errada pelo próprio validador.

Quando o master playlist redireciona, `get_limited` segue o redirect mas descarta a URL final. O `urljoin` resolve a playlist filha e os segmentos contra a URL original, e o token de query do master não é propagado. Uma falha de segmento vira veredito `[http]` direto, sem passar pelo ffmpeg, e a classe `dead_http` leva ao descanso definitivo após 3 falhas.

### Evidência

Auditoria de 2026-12-10 no SHA `7490c22`. [M] é medido e [I] é inferido.

- `src/iptv_http.py:530-539` descarta `response.url`; `:706` faz `urljoin(url, ref)` com a URL original [M].
- `src/iptv_pipeline.py:9093-9126`: falha de segmento vira veredito sem probe ativo [M].
- Daily `48dc5477`: `segment_http=404` em 2.599, `=400` em 685 e `=414` em 456; somam 3.740, ou 29,6% das inválidas [M].
- Full `2057cb55`: 3.444 só de `segment_http=404` [M].
- O 414 (URI longa demais) indica URL construída pelo validador [I].

### Impacto

Até 3.740 URLs por daily reprovadas sem chance de defesa; a fração falsa só será conhecida com a correção [I].

### Abordagem correta

Resolver referências como um player faz: contra a URL final do redirect, levando a query de autenticação quando o servidor exige. Falha só no segmento é sinal fraco e vai ao ffmpeg.

## Passos de implementação

- [ ] `get_limited` devolve a URL final; o parser HLS usa essa URL como base.
- [ ] Propagar a query do master para a filha e para os segmentos quando a referência é relativa e não traz query.
- [ ] Falha só de segmento (4xx) vai para o probe ativo em vez de reprovar direto.
- [ ] Classe `segment_4xx` como soft no cofre.
- [ ] Contar no relatório: reprovadas por segmento antes e depois do probe.

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [ ] Servidor HTTP local sintético: master em `/a` redireciona para `/b/master.m3u8` com filha relativa; a versão atual pede `/a/...` e falha, a corrigida pede `/b/...`.
- [ ] Teste de token: master com `?token=x` e segmentos relativos sem query recebem o token.
- [ ] Teste: falha de segmento chama o probe ativo (mock do ffmpeg) em vez de devolver `[http]`.
- [ ] Fuzz do resolvedor de URL no harness da COV-15 sem gerar URL acima de 8 KB.

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Reprovações por `segment_http` 4xx no daily | 3.740 | < 1.000 | `validation_stages` do daily |
| `segment_http=414` | 456 | 0 | idem |
| URLs válidas frescas no daily | 20.993 de 33.647 (62,4%) | > 66% | relatório do validate |

- [ ] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui.
- [ ] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [ ] Merge no `main` com o `CI ok` verde.

## Notas

- Fase 1 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
