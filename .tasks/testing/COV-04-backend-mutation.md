---
id: COV-04
title: "Backend Python: manter 100% e medir força das asserções com mutação"
status: Done
assignee: bernardopg
parent: COV-00
priority: Medium
milestone: M2
sprint: S04
tags: [coverage, testing, python, mutation]
related_tasks: [COV-05]
last_updated: 2026-12-27
---
## Descrição

`src/` está em 100% de linhas e branches desde o PR #33, mas cobertura não
mede se o teste confere o resultado. Rodar teste de mutação (`mutmut`) nos
módulos críticos — dedup/merge do catálogo, filtros, playlists, transcode,
jobs — e fortalecer as asserções onde mutantes sobrevivem.

## Passos de implementação

- [x] Adicionar `mutmut` às dependências de desenvolvimento (com hash, conforme AGENTS.md) e um script `tools/coverage/mutation_python.sh`.
- [x] Rodar nos módulos de catálogo e pipeline e listar mutantes sobreviventes por arquivo.
- [x] Escrever asserções que matem os mutantes relevantes; mutante equivalente fica justificado na tarefa.
- [x] Agendar a mutação como job manual/semanal (não no PR) com o relatório como artifact.
- [x] Registrar todo defeito achado em [BUGS.md](BUGS.md), corrigir a causa e manter o teste que o reproduz.

## Critérios de aceite

- [x] `src/` continua em 100% de linhas e branches no workflow `Coverage`.
- [x] Taxa de mutantes mortos de pelo menos 85% nos módulos de catálogo e pipeline, com os sobreviventes justificados.
- [x] Cada defeito achado tem teste de regressão que falha sem a correção.

## Notas de regressão

- 2026-12-21 — O teste de JSON colorido passou com TERM=dumb e com
  xterm-256color após isolar o console do Rich. Ver BUGS.md.

- 2026-12-26: `tools/coverage/mutation_python.sh` e o workflow semanal `mutation.yml`. O recorte são nove funções puras de identidade de URL, escolha de origem no merge e chave do Cinema: 180 de 187 mutantes mortos (pipeline 81/85, catálogo 86/89, VOD 13/13). Os sete restantes são equivalentes: quatro em `_first_url` (capitalização do SQL e do codec, ordem de bytes) e três em `canonicalize_stream_url` (limite do `split` e colchetes que `hostname` já tirou). Falta estender o recorte a filtros, playlists, transcode e jobs.

- 2026-12-27: recorte ampliado para jobs, ajustes, filtros, playlists e transcode, com piso de 85% por arquivo. 388 de 407 mutantes mortos (95,3%): pipeline 118/124, catálogo 86/89, VOD 13/13, ajustes 17/19, Control Room 154/162. Os 19 restantes foram lidos e são equivalentes. A mutação não achou defeito novo.

- 2026-12-27: o workflow `mutation.yml` no `main` repetiu 388 de 407 (95,3%). O critério de 100% continua aberto: o workflow `Coverage` mede 99,12% em `src/` (180 linhas e 153 ramos sem teste).

- 2026-12-27: `src/` de volta a 100% de linhas e ramos na suíte local (28.141 linhas, 9.738 ramos). Seis ramos inalcançáveis saíram do código em vez de ganhar teste artificial. Defeito achado: envio de lista cortado no meio era aceito (ver BUGS.md). Pisos do pipeline e do Control Room em 99,5%. O critério fecha com a medição do workflow `Coverage`.

- 2026-12-27: o workflow `Coverage` mediu `src/` em 100% (28.141 linhas e 9.738 ramos, run 52074654361) no código do PR #265. A primeira medição, no #264, achou três linhas que só passavam na máquina local; os casos agora são montados pelo teste.
