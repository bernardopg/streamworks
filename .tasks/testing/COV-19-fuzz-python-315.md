---
id: COV-19
title: "Fuzzing no Python 3.15 quando o atheris publicar wheel cp315"
status: To Do
assignee: bernardopg
parent: COV-00
priority: Low
milestone: M3
sprint: S12
tags: [testing, fuzzing, deps]
related_tasks: [COV-15]
last_updated: 2026-12-14
---
## Descrição

Desde o PR #182 o topo da matriz Python é a 3.15 (`pytest-versions`,
`docker-deps`, `pip-audit` e a imagem Docker). O workflow
`.github/workflows/fuzz.yml` ficou na 3.14 porque o atheris 3.1.0 só publica
wheels até cp314 e não tem sdist, então não instala na 3.15. O fuzzing deixa
de exercitar a versão que roda em produção.

## Passos de implementação

- [ ] Acompanhar o atheris no PyPI até sair wheel `cp315` para Linux x86_64.
- [ ] Regenerar `.github/ci-tools/requirements-fuzz.txt` com
      `uv pip compile --python-version 3.15 --generate-hashes` e trocar o
      comando do cabeçalho.
- [ ] Subir o `python-version` do `fuzz.yml` para 3.15 e tirar o comentário
      que explica a exceção.
- [ ] Rodar os quatro alvos (`m3u`, `epg`, `hls`, `config`) localmente na
      3.15.

## Critérios de aceite

- [ ] Workflow `Fuzzing` verde na 3.15 nos quatro alvos.
- [ ] Merge no `main` com o `CI ok` verde.

## Notas

- Aberta em 2026-12-14, no bump geral do PR #182. Em 2026-12-14 o PyPI tinha
  o atheris 3.1.0 com wheels cp312, cp313 e cp314 e nenhuma sdist.
