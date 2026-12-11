---
id: AUD-01
title: "Host-prefilter do VOD decide 62% do pool por amostra fixa"
status: Done
assignee: bernardopg
parent: AUD-00
priority: High
milestone: M13
sprint: S00
tags: [audit, critico, vod, fase-1]
related_tasks: [PIPE-05, AUD-04]
last_updated: 2026-12-11
---
## Descrição

**Nível: Crítico.** É a maior perda de todo o sistema: 79.814 filmes distintos somem por semana.

O host-prefilter testa uma amostra de cada host e, se ela passa de menos de 2%, descarta todas as URLs do host sem testar. A amostra é `host_entries[:sample_size]`: as primeiras 25 a 100 URLs na ordem da playlist, quase sempre da mesma fonte, da mesma conta Xtream e da mesma categoria. O timeout do prefilter é de 5 s, contra 12 s na validação normal. O veredito se repete toda semana sobre a mesma amostra, então um host cujo começo de lista está morto nunca é reavaliado.

### Evidência

Auditoria de 2026-12-10 no SHA `7490c22`. [M] é medido e [I] é inferido.

- `src/iptv_pipeline.py:8826` amostra `host_entries[:sample_size]`; `:8795` limita o timeout a 5 s [M].
- Run `38c9ec76`: 1.526.844 URLs puladas pelo prefilter, 62% das 2.472.189 normalizadas [M].
- Dois hosts com 311.952 e 290.610 URLs reprovados com 0/100 na amostra [M].
- Das 82.200 chaves de filme perdidas, 79.814 estavam só em hosts prefiltrados [M].

### Impacto

Até 79.814 filmes e 3.277 séries a menos no Cinema por semana. O número real de vivos é desconhecido: o host pode estar de fato morto, mas a amostra atual não prova isso.

### Abordagem correta

A amostra precisa representar o host. Ela deve ser aleatória com semente por run, estratificada por fonte e por credencial (usuário e senha do caminho Xtream), com o mesmo timeout da validação. O corte só vale quando todos os estratos falham. Uma fonte com histórico bom ganha uma re-amostra de resgate antes do corte.

## Passos de implementação

- [x] Extrair a escolha da amostra para uma função pura `prefilter_sample(entries, size, seed)` que agrupa por (fonte, credencial) e sorteia de cada estrato. Feito com `prefilter_strata` e `prefilter_credential`; a semente é o `run_id` mais o host.
- [x] Usar o timeout da validação normal no prefilter e registrar a duração da amostra no relatório (`IPTV_HOST_PREFILTER_TIMEOUT=0`; `sample_seconds` e `probe_timeout` por host).
- [x] Cortar o host só quando nenhum estrato aprova; um estrato que aprova libera as URLs dele para a validação normal. `prefilter_verdict` devolve `cut`, `partial` ou `keep`; um estrato só cai sozinho com 3 amostras ou mais sem sucesso.
- [x] Re-amostra de resgate para fontes com uptime acima de 50% em `source_reliability`, só com URLs ainda não sondadas.
- [x] Gravar no relatório do run, por host: estratos, amostra, aprovadas e decisão (`host_prefilter_hosts`: `strata`, `strata_sampled`, `strata_approved`, `strata_cut`, `rescue_success`, `decision`), sem a credencial.

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [x] Teste unitário: host sintético com 3 fontes em que só a primeira está morta; a versão atual corta o host inteiro, a corrigida aprova as outras duas (`tests/test_host_prefilter_sample.py::test_host_with_dead_first_source_keeps_the_live_ones`).
- [x] Teste de estratificação: a amostra contém ao menos uma URL de cada (fonte, credencial) quando o tamanho permite.
- [x] Teste de determinismo: mesma semente gera a mesma amostra; sementes diferentes geram amostras diferentes.
- [x] Teste de timeout: o prefilter usa o mesmo timeout da validação. O teste grava o timeout que cada sondagem recebe, em vez de um servidor lento, para não somar 12 s à suíte.

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Filmes distintos publicados | 30.929 (27,3% de 113.129) | ≥ 50% da entrada | `funnel.json` do VOD (AUD-19) |
| URLs puladas pelo prefilter | 1.526.844 | < 500 mil, com cada corte justificado por estrato | `stages.validate.not_tested_reasons` |
| Duração do VOD | 6h46 | ≤ 8h | run-state do VOD |

- [x] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui (ver Notas).
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [x] Merge no `main` com o `CI ok` verde.

## Notas

- Medição de 2026-12-11, VOD `ef729713` (2026-12-11, disparado à mão) contra o VOD `38c9ec76` (2026-12-06), mesmo método (resumo final do `vod-runner-*.log`). A entrada caiu de 2.472.189 para 921.095 URLs porque as fontes estrangeiras foram arquivadas em 2026-12-10, então os números absolutos não se comparam um a um:
  - Hosts cortados: 22 (1.526.844 URLs) → 13 (330.158 URLs), de 19 avaliados; os 6 mantidos tinham ao menos um estrato aprovado.
  - Todo host cortado teve 0% em todos os estratos; nenhum corte parcial (`partial`) e nenhum resgate (`rescue_success` 0) neste run.
  - Um host com 8 estratos teve 5 aprovados e ficou inteiro na validação normal; com a amostra antiga (primeiras URLs da lista) ele dependia da primeira fonte.
  - Amostra com o timeout da validação (12 s), cerca de 105 s somados nos 19 hosts.
  - PR #113 (`1f8f1f4`), `CI ok` verde.
- 2026-12-11: código e testes no branch `fix/aud-01-prefilter-sample`. O status fica em `To Do` até AUD-41 sair de `In Progress` (WIP 2); o benchmark sai do VOD de domingo, 2026-12-13.
- Fase 1 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
- Os nomes dos dois hosts grandes ficam no `TODO.md` local, fora do repositório público.
