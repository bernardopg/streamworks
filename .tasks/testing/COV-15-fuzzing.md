---
id: COV-15
title: "Ampliar fuzzing para EPG, HLS, URLs do proxy e configuração"
status: Done
assignee: bernardopg
parent: COV-00
priority: Low
milestone: M3
sprint: S12
tags: [testing, fuzzing, security]
related_tasks: [COV-04]
last_updated: 2026-12-10
---
## Descrição

O `fuzz.yml` roda Atheris só no parser M3U (`tools/fuzz/fuzz_m3u.py`). Outros
parsers recebem entrada de terceiros: EPG/XMLTV, manifestos HLS reescritos
pelo proxy, URLs e cabeçalhos do relay e JSON de configuração.

## Passos de implementação

- [x] Harness Atheris para o parser de EPG/XMLTV, o reescritor de manifesto HLS, a validação de URL do proxy e a carga de configuração:
      `tools/fuzz/fuzz_epg.py`, `fuzz_hls.py` (relay, allowlist e
      `validate_playable_url`) e `fuzz_config.py` (arquivos de `config/` e
      `runtime_settings.json`).
- [x] Corpus inicial a partir das fixtures dos testes, sem dado real de fonte:
      `tools/fuzz/corpus/{epg,hls,config}/`, domínios `.test`.
- [x] Adicionar os harnesses ao `fuzz.yml` com tempo por alvo: matriz
      `m3u`, `epg`, `hls`, `config`, 2 min em PR e 20 min semanais por alvo.
- [x] Crash novo vira caso no corpus e teste de regressão no `pytest`:
      `tests/test_fuzz_regressions.py` (16 de 20 casos reprovam no código
      antigo).
- [x] Registrar todo defeito achado em [BUGS.md](BUGS.md), corrigir a causa e manter o teste que o reproduz:
      três entradas (quebra de linha na configuração, IPv6 malformado,
      número não finito).

## Critérios de aceite

- [x] Cada parser que recebe entrada externa tem harness no `fuzz.yml`
      (`test_every_external_parser_has_a_harness_in_the_fuzz_workflow`).
- [x] Nenhum crash conhecido sem teste de regressão: os cinco crashes
      achados viraram testes; depois das correções, 10 min por alvo sem
      crash (EPG 3,5 M execuções, HLS 1,8 M, M3U 3,7 M, config 16 M em
      7 min).

## Notas

- 2026-12-10: puxada do S12 para o S01. Os defeitos achados estão em
  `BUGS.md`; o mais grave era o filtro com `\r` gravado pela UI, que
  podia virar `.*` e descartar o catálogo.
