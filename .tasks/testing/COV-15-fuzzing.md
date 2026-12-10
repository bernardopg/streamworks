---
id: COV-15
title: "Ampliar fuzzing para EPG, HLS, URLs do proxy e configuração"
status: To Do
assignee: bernardopg
parent: COV-00
priority: Low
milestone: M3
sprint: S12
tags: [testing, fuzzing, security]
related_tasks: [COV-04]
last_updated: 2026-12-09
---
## Descrição

O `fuzz.yml` roda Atheris só no parser M3U (`tools/fuzz/fuzz_m3u.py`). Outros
parsers recebem entrada de terceiros: EPG/XMLTV, manifestos HLS reescritos
pelo proxy, URLs e cabeçalhos do relay e JSON de configuração.

## Passos de implementação

- [ ] Harness Atheris para o parser de EPG/XMLTV, o reescritor de manifesto HLS, a validação de URL do proxy e a carga de configuração.
- [ ] Corpus inicial a partir das fixtures dos testes, sem dado real de fonte.
- [ ] Adicionar os harnesses ao `fuzz.yml` com tempo por alvo.
- [ ] Crash novo vira caso no corpus e teste de regressão no `pytest`.
- [ ] Registrar todo defeito achado em [BUGS.md](BUGS.md), corrigir a causa e manter o teste que o reproduz.

## Critérios de aceite

- [ ] Cada parser que recebe entrada externa tem harness no `fuzz.yml`.
- [ ] Nenhum crash conhecido sem teste de regressão.
