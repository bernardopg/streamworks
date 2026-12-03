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
