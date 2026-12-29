---
id: AUD-29
title: "Cadência semanal do VOD e acoplamento ao daily"
status: To Do
assignee: bernardopg
parent: AUD-00
priority: Medium
milestone: M13
sprint: S00
tags: [audit, medio, vod, fase-3]
related_tasks: [PIPE-03, AUD-01]
last_updated: 2026-12-29
---
## Descrição

**Nível: Médio.** Um título morto fica até duas semanas no Cinema, e o volume do VOD depende do que o daily trouxe.

O VOD é semanal, o TTL de válido é de 7 dias e o gate pode reter um run. O VOD normaliza a entrada do último daily, cujo volume oscila, e o gate compara URLs, não títulos.

### Evidência

Auditoria de 2026-12-10 no SHA `7490c22`. [M] é medido e [I] é inferido.

- Entrada VOD do daily: 3,53 M em 2026-12-03, 2,47 M em 2026-12-06, 0,97 M em 2026-12-10 [M].
- O gate retém o run com queda acima de 50% em URLs [M].

### Impacto

O VOD de 2026-12-13 pode ser retido por queda de entrada, não de conteúdo [I].

### Abordagem correta

O job VOD busca as próprias fontes VOD (PIPE-03), e o gate compara títulos distintos.

## Passos de implementação

- [x] Gate do VOD por títulos distintos (do `funnel.json`).
- [x] Fetch próprio das fontes VOD, desacoplado do daily (PIPE-03).
- [x] Revalidação incremental diária dos títulos publicados mais vistos.
- [ ] Tirar por inteiro a origem (host e conta) que caiu, sem esperar o run semanal.

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [x] Teste: entrada com metade das URLs e os mesmos títulos não retém o run.
- [x] Teste: conta que cai cede a vez às fontes vivas no primeiro dia e sai no segundo; episódio exige prova própria (`tests/test_vod_recheck.py`).
- [x] Teste: queda real de títulos acima do limiar retém.

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Runs VOD retidos por queda de URLs | risco em 2026-12-13 | 0 sem queda de títulos | run-state do VOD |
| Idade máxima de título morto no Cinema | ~14 dias [I] | ≤ 2 dias | `funnel.json` + revalidação |

- [ ] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui.
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [x] Merge no `main` com o `CI ok` verde. PR #262, `6541f0ca`.

## Notas

- Fase 3 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
- 2026-12-26: a trava compara filmes e séries distintos, cada um com o limite de
  `IPTV_VOD_MAX_DROP_PCT`. Sem a contagem no ponteiro, ela sai do banco
  publicado; sem banco legível, vale a regra por endereços.

- 2026-12-27: o job de VOD coleta a própria lista (`sources-vod.txt`, PIPE-03) quando ela existe. Falta ativar em produção, medir e revalidar todo dia os títulos mais vistos.

- 2026-12-27: `streamworks vod-recheck` fecha o daily. Testa as fontes dos 1.000 filmes mais votados no TMDB, as reproduções que falharam e o que já falhava. Quem falha em dois dias diferentes sai do Cinema por `vod-dead.json`, sem republicar o banco. O histórico assistido fica no servidor, por isso a procura vem dos votos. Ensaio com 100 filmes do catálogo publicado: 1.009 endereços em 48 s, 3,6% fora do ar. Falta medir dois dias de produção. Séries só entram por falha relatada.

- 2026-12-27, primeiro reteste em produção: 8.781 endereços dos 1.000 filmes mais votados em 7 min 30 s, 238 fora do ar (2,7%). Nada saiu do Cinema, porque é preciso falhar em dois dias. O VOD das 12:00 testa os 238 um a um. O daily roda o próximo em 28/12.

- 2026-12-27, run VOD `3c53e556`: os 238 endereços fora do ar foram testados um a
  um. 15 voltaram e continuam no Cinema; 223 falharam de novo e saíram do
  catálogo. Filmes e séries distintos: 28.870 e 9.826, contra 28.850 e 9.827 no
  run anterior; a trava não reteve o run. Falta o segundo daily com o reteste
  para medir a idade máxima de um título morto.

- 2026-12-28, segundo reteste em produção: 1.506 de 9.596 endereços fora do ar
  (15,7%), contra 2,7% na véspera. Uma única conta responde por 1.391: ela caiu
  depois do run semanal e devolve 404 a tudo, inclusive à própria API. Ela tem
  289.091 das 962.286 fontes do Cinema e é a primeira opção em 104 mil. O
  reteste só esconderia os endereços testados; o resto ficaria até 03/01.
- Correção: a origem que falha em 95% ou mais de pelo menos 20 testes sai
  inteira. No ensaio com o catálogo publicado (9 s, sem rede), 273.756 fontes
  cedem a vez no primeiro dia, sem esconder título. No segundo saem 289.091
  fontes, 145 filmes (141 adultos) e 658 séries que só tinham essa conta. Tudo
  volta no teste em que a conta responder.
- Falta medir o segundo dia em produção (daily de 29/12).
- 2026-12-28, primeiro reteste por origem em produção: 1.000 títulos e 9.596
  endereços em 7 min 37 s. 1.505 falharam, e 2 origens inteiras estavam fora:
  273.756 fontes delas passaram a ceder a vez. Nenhum título sumiu, porque isso
  exige falhar em dois dias. O arquivo chegou inteiro ao servidor (16,5 MB). Não
  houve daily em 2026-12-29, com a máquina desligada; o segundo dia segue sem
  medida.
