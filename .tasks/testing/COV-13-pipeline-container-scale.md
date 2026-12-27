---
id: COV-13
title: "Pipeline completo em container com fixtures de escala e limite de memória"
status: Done
assignee: bernardopg
parent: COV-00
priority: High
milestone: M3
sprint: S12
tags: [testing, integration, docker, pipeline, memory]
related_tasks: [COV-12]
last_updated: 2026-12-27
---
## Descrição

Os testes do pipeline rodam funções isoladas com dados pequenos. O OOM em
produção (2026-12) só aparece com centenas de milhares de entradas VOD e o
container com memória limitada. Rodar a imagem Docker real contra fontes
sintéticas servidas localmente, no tamanho de produção, medindo pico de RSS e
tempo, com limite que reprova regressão.

## Passos de implementação

- [x] Gerador de fontes sintéticas (M3U live e VOD, EPG XMLTV) com tamanho configurável e conteúdo determinístico.
- [x] Servidor HTTP local que serve as fontes com latência, erros 5xx e respostas truncadas configuráveis.
- [x] Rodar a imagem por `docker compose` com limite de memória igual ao do homelab e coletar pico de RSS (cgroup) e duração por etapa.
- [x] Conferir as saídas: playlists, banco, relatório e eventos batem com o esperado para a entrada sintética.
- [x] Exercitar os scripts shell do container (entrypoint, `tools/docker/*.sh`) nesse fluxo.
- [x] Job semanal/manual no GHA com o relatório de memória como artifact.
- [x] Registrar todo defeito achado em [BUGS.md](BUGS.md), corrigir a causa e manter o teste que o reproduz.

## Critérios de aceite

- [x] Run com fixture de escala de produção termina abaixo do limite de memória definido, e o teste reprova acima dele.
- [x] Fonte com erro ou truncada não derruba o run e aparece no relatório.
- [x] Cada defeito achado tem teste de regressão que falha sem a correção.

## Notas

Em 2026-12-23, os testes de regressão do catálogo misto e da escolha entre
origens duplicadas passaram junto com os testes de escopo e separação do VOD
(31 casos). Ver [BUGS.md](BUGS.md). A medição semanal com a fixture de
escala continua pendente.

Em 2026-12-23, os testes sintéticos de pressão reduziram a concorrência
de oito para quatro sem perder nenhum dos 24 candidatos. A mediana de
1.080 logos simulados em 12 hosts caiu de 1,065 s para 0,302 s. A coleta
por etapa distingue o máximo amostrado do pico acumulado do container.
Ver [BUGS.md](BUGS.md) para os casos de regressão. O ensaio não mede a
duração do diário em produção nem substitui a fixture semanal.

Em 2026-12-23, a reimportação de títulos esportivos passou em 126 casos de
escopo, famílias, índice e recuperação de fontes após a correção do sufixo
de categoria. A identificação de uma rede compartilhada ainda exige edição.

Em 2026-12-23, 85 casos de escopo, índice e recuperação passaram com
curadoria por variante. O caso de regressão cobre reuso do endereço,
edições homônimas, conflitos, dados inválidos e restrição esportiva dos EUA.

Em 2026-12-23, 20 testes de escopo passaram incluindo o falso positivo
geográfico em filmes. O ensaio de regressão inclui dez entradas e verifica
que apenas as duas versões revisadas sem conflito retornam à normalização.

Em 2026-12-23, o teste de normalização de UFs verificou quatro entradas
recuperadas e seis rejeitadas. Ver [BUGS.md](BUGS.md) sobre o conflito
entre códigos de país e siglas estaduais.

Em 2026-12-23, os testes de retenção, exclusão territorial e saúde da rede
passaram com fontes sintéticas. A prova de mídia usa também FFmpeg e um
servidor HTTP local. Ver os casos de regressão em [BUGS.md](BUGS.md).
A medição completa de escala da tarefa permanece pendente.

- 2026-12-23 — Regressão de classificação em test_vod_declared.py. Os 122
  testes de VOD passaram com o novo reconhecimento opcional e com a
  preservação da classificação anterior por padrão.

- 2026-12-23 — `tests/test_vod_sampling.py` reproduziu e cobriu a falha ao
  contar reservas VOD sem teste (ver BUGS.md). Os cinco testes passaram, inclusive o servidor HTTP local.
  A medição do container continua pendente.
- 2026-12-23 — Reproduzido aviso de SQLite aberto na PR #240 e conferido o
  fechamento explícito em Python 3.15.3 com `-W error` (ver BUGS.md).

- 2026-12-26: `tools/ci/pipeline_scale.sh` roda fetch, merge, normalize, VOD e validação com a imagem do pipeline, um cgroup por etapa, sem rede externa nem swap. Com 100 canais, 190 mil VOD e 1 GiB: 114 s somados, pico de 504 MiB no VOD, nenhum OOM. O workflow `pipeline-scale.yml` repete aos domingos com 1,24 milhão de VOD; a primeira execução nessa escala ainda não aconteceu. Usa `docker run` com o limite, não o `compose.yml`, e não passa pelo entrypoint nem pelos scripts de `tools/docker/`.

- 2026-12-26: primeiro ensaio com 1,24 milhão de itens de VOD no GitHub Actions, com limite de 1 GiB por etapa e sem nenhum OOM. Merge: 43 s e pico de 371 MiB. Normalize do VOD: 167 s; o cgroup encostou no limite por causa do cache de arquivos, com 186 MiB de RSS no processo. O kernel encerra a etapa que passar do limite, e o ensaio reprova. Falta o limite igual ao do host e o caminho pelos scripts do container.

- 2026-12-27: o ensaio passou a usar `docker compose` com `tools/ci/pipeline_scale.compose.yml`, o entrypoint da imagem e os scripts de `tools/docker/`. Com a fixture pequena e 512 MiB, sem OOM, o pico foi de 290 MiB, na validação. Falta repetir no GitHub com a escala grande e o limite do host.

- 2026-12-27: ensaio no GitHub com 1,24 milhão de itens de VOD e 7 GiB por etapa, o limite que o runner tinha no homelab, pelo entrypoint e pelos scripts do container. Nenhum OOM. Merge: 83 s e 371 MiB. VOD: 189 s e 2,65 GiB, dos quais 185 MiB são do processo e o resto é cache de arquivos. O ensaio semanal segue com 1 GiB, mais apertado.
