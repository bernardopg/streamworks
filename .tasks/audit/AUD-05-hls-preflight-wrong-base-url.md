---
id: AUD-05
title: "Preflight HLS resolve a URL filha contra a base errada"
status: Done
assignee: bernardopg
parent: AUD-00
priority: High
milestone: M13
sprint: S00
tags: [audit, critico, pipeline, fase-1]
related_tasks: [PIPE-05, AUD-21]
last_updated: 2026-12-11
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

- [x] `get_limited` devolve a URL final; o parser HLS usa essa URL como base (ContextVar `_RESPONSE_URL`, sem mudar a assinatura usada pelos retries).
- [x] Propagar a query do master para a filha e para os segmentos quando a referência é relativa e não traz query (`resolve_hls_reference`, teto de 8 KB).
- [x] Falha só de segmento (4xx) vai para o probe ativo em vez de reprovar direto (`HttpValidationResult.segment_only_failure`).
- [x] Classe `segment_4xx` como soft no cofre. Antes, `segment_http=404` caía em `dead_http`, porque contém `http=404`.
- [x] Contar no relatório: reprovadas por segmento antes e depois do probe (`segment_deferred_to_probe`, `segment_deferred_recovered`).

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [x] Servidor HTTP local sintético: master em `/a` redireciona para `/b/master.m3u8` com filha relativa; a versão atual pede `/a/...` e falha, a corrigida pede `/b/...` (`tests/test_hls_reference_resolution.py`; falha com a resolução antiga).
- [x] Teste de token: master com `?token=x` e segmentos relativos sem query recebem o token (falha com a resolução antiga).
- [x] Teste: falha de segmento chama o probe ativo (mock do ffmpeg) em vez de devolver `[http]`.
- [x] Fuzz do resolvedor de URL no harness da COV-15 sem gerar URL acima de 8 KB (ramo novo em `tools/fuzz/fuzz_hls.py`; o mesmo invariante roda sem Atheris em 3.000 casos aleatórios no pytest).

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Reprovações por `segment_http` 4xx no daily | 3.740 | < 1.000 | `validation_stages` do daily |
| `segment_http=414` | 456 | 0 | idem |
| URLs válidas frescas no daily | 20.993 de 33.647 (62,4%) | > 66% | relatório do validate |

- [x] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui (ver Notas).
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [x] Merge no `main` com o `CI ok` verde.

## Notas

- Medição de 2026-12-11, `validation_results` do `catalog.db` por run, mesma consulta (`detail_sanitized` com `segment_http=4xx` e `=414`): daily `48dc5477` (antes) 3.831 e 456; `22af809b` (imagem sem a correção) 271 e 107; `d58fad7c` (com a correção) 1 e 0. O relatório de `d58fad7c` mostra 74 segmentos 4xx mandados ao probe ativo, 62 recuperados, e 11 na classe nova `segment_4xx`.
- URLs válidas frescas: 62,4% (20.993 de 33.647) → 77,9% (3.461 de 4.443). O daily `d58fad7c` reaproveitou o cache do run anterior, então o denominador é menor.
- PR #117 (`a02998a`), `CI ok` verde.
- 2026-12-11: código e testes no branch `fix/aud-05-hls-base-url`. O benchmark sai do primeiro daily depois do merge.
- Fase 1 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
