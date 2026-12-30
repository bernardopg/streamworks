---
id: UX-10
title: "Baseline Profile, Macrobenchmark e orçamento de desempenho"
status: To Do
assignee: bernardopg
parent: UX-00
priority: High
milestone: M4
sprint: S06
tags: [android, performance]
related_tasks: [ATV-09, UX-01]
last_updated: 2026-12-29
---
## Descrição

Compose em aparelho modesto precisa de Baseline Profile para abrir e rolar
sem engasgar. Criar o módulo de benchmark, o perfil e o orçamento conferido
na execução noturna, sem prolongar os checks obrigatórios dos PRs. Metas no [design](../../docs/platforms/android-design.md).

## Passos de implementação

- [x] Módulo `:baselineprofile` com jornadas de abertura, rolagem da tela inicial, abertura de detalhes e player.
- [x] `androidx.profileinstaller` no app; perfil gerado em emulador API 33+ e válido do API 24 ao 37.
- [x] Macrobenchmark de abertura e rolagem no CI (emulador) com limite de regressão.
- [x] Remover `androidx.leanback` se o R8 confirmar que nada o usa.

## Critérios de aceite

- [ ] Metas de celular do documento de design atingidas em release no Moto G7.
- [x] Job de benchmark no CI com histórico. `tools/ci/android_benchmark_history.py`, provado no ramo do PR #341; a primeira noite no `main` vem depois do merge.

## Notas

- 2026-12-28 — O gerador passou nas duas jornadas em AVD API 37 em
  190,4 s. A TV usa apenas o D-pad no modo de TV do Compose. O catálogo
  offline e o vídeo local ficam nas variantes de desempenho. As cinco
  rodadas de cada jornada produziram 26.828 regras após a união, a
  deduplicação por classe e método e a exclusão da atividade de teste.
- O [workflow noturno e manual](../../.github/workflows/android-benchmark.yml)
  verifica a mediana de abertura e o p90 de CPU durante a rolagem. Histórico
  remoto e metas no Moto G7 aguardam evidência. Veja o
  [procedimento](../../docs/platforms/android-benchmarks.md).
- O release sem assinatura passou pelo R8, com 804 testes unitários e
  `lintDebug` verdes. O APK contém `baseline.prof` (15.919 bytes) e
  `baseline.profm` (2.140 bytes). O `aapt dump badging` confirmou mínimo
  24, alvo 37, banner, feature opcional e launcher da TV. Nenhuma classe
  `androidx.leanback` no mapeamento do R8. A execução foi na API 37.
- O Macrobenchmark local com perfil obrigatório passou nos dois cenários
  da API 37. O verificador do workflow aceitou o JSON real (mediana de
  1.616,1 ms até o primeiro quadro e p90 de CPU de 130,2 ms na rolagem).
- 2026-12-28 — Medição física. Moto G7: abertura 484 → 362 ms, tela completa
  617 → 493 ms e PSS 131 → 113 MB com o perfil. Caixa: 1.825 ms recém-instalada
  → 996 ms. Tabelas em [android-benchmarks.md](../../docs/platforms/android-benchmarks.md).
- 2026-12-29 — O workflow noturno passou sozinho em 2026-12-28 (run
  52342514121) e 2026-12-29 (run 52550139684). Cada execução agora continua o
  histórico da anterior, mostra a tabela no resumo e reprova contra a mediana das
  últimas dez aceitas e das cinco primeiras, com tolerância de 65% na abertura e
  90% na rolagem (o dobro do pior desvio em oito execuções do mesmo app). Medição
  reprovada fica guardada e não vira referência; mudar de patamar pede
  `reset_reference` no disparo manual. Tabela e regras em
  [android-benchmarks.md](../../docs/platforms/android-benchmarks.md), "Histórico
  e regressão".
- 2026-12-29 — Falta para fechar: as metas de celular no Moto G7 (abertura já
  medida em 362 ms; o critério inteiro depende do aparelho).
