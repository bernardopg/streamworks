# Bugs encontrados na ampliação de cobertura

Registro de defeitos que os testes do épico [COV-00](COV-00-test-coverage.md)
expuseram. Cada entrada também fica na tarefa dona e na memória Headroom do
repositório. Formato:

```markdown
## <Sintoma visível em uma frase>

- Onde: `caminho/do/arquivo`, em `símbolo`.
- Ambiente: SO, versão do Python/Node/JDK, runner.
- Esperado x observado, com o impacto para o usuário.
- Causa confirmada.
- Correção (data, PR) e o teste de regressão que falha sem ela.
- Limites que continuam (plataforma não testada, caso adjacente aberto).
```

Não registre aqui credencial, URL de fonte real, IP ou caminho pessoal: o
repositório é público.

## Nenhum defeito de produto até 2026-12-03

A subida de `src/` para 100% (PR #33) não encontrou defeito de produto. Os
testes novos cobriram ramos de erro, fallbacks e bootstrap que funcionavam como
documentado.

## Daily morria por OOM no fim da etapa de logos

- Onde: `src/iptv_pipeline.py`, em `_apply_logo_overrides`.
- Ambiente: produção em Docker, runner com 7 GiB de RAM e 7 GiB de swap,
  Python 3.14. O daily de 2026-12-03 tinha 3,9 milhões de entradas entre
  canais e VOD, depois da inclusão de novas fontes.
- Esperado: a adoção de logos regravar as playlists correntes com memória
  limitada. Observado: o processo passou de 13 GiB e o kernel o matou
  (exit 137) depois de 31 h, sem publicar nada. O cliente seguiu com o
  catálogo anterior.
- Causa confirmada: cada `*.m3u` de `current/` era lido com `read_text`,
  quebrado com `splitlines` e regravado com `join`, o que mantinha três cópias
  do arquivo em memória. Uma reprodução com o `master.m3u` de produção
  (650 MB) levou a RSS de 968 MB a 4,4 GB dentro dessa função.
- Correção (2026-12-04): a função passou a ler em streaming. Uma primeira
  passagem procura uma adoção, e só os arquivos com adoção são reescritos via
  arquivo temporário e `os.replace`. Com o mesmo `master.m3u` e o
  `vod-normalized.m3u`, o pico ficou em 69 MB. O teste
  `test_apply_logo_overrides_streams_files_without_loading_them` falha sem a
  correção, porque proíbe a leitura integral da playlist.
- Limites: o preload de variantes do catálogo continua carregando todas as
  variantes em memória (cerca de 0,7 GB com 5,4 milhões). Isso cabe hoje, mas
  cresce com o catálogo.

## Teste de dedup dependia da versão do Python (defeito de teste)

- Onde: `tests/test_coverage_pipeline.py`, teste de dedup com arquivo ilegível.
- Ambiente: job `Pytest 3.11` do CI; passava no Python 3.14 local.
- No 3.11, `Path.is_file` e `Path.exists` passam por `Path.stat`, que o teste
  substituía para simular `PermissionError`; o teste falhava com
  `PermissionError: sem acesso` antes de chegar ao código medido.
- Correção em `65827c4`: o teste usa `os.path` para as próprias verificações.
  Validado com a suíte inteira no 3.11 (TOTAL 100%).
- Lição registrada na skill: rodar a suíte no piso (3.11) quando o teste
  substitui métodos de `pathlib`.
