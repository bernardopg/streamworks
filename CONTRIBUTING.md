# Como contribuir

Obrigado por contribuir com o StreamWorks. Mudanças pequenas, testáveis e
documentadas são mais fáceis de revisar e manter.

Ao participar, siga o [Código de Conduta](CODE_OF_CONDUCT.md) e não inclua
playlists, credenciais, URLs privadas, keystores ou dados pessoais no Git.
Vulnerabilidades devem seguir a [Política de Segurança](SECURITY.md).

## Antes de começar

1. Pesquise as [issues existentes](https://gitlab.com/bernardopg/streamworks/-/issues).
2. Para mudanças relevantes, abra uma issue com problema, escopo e proposta.
3. Se for membro do projeto, crie uma branch curta a partir da branch padrão.
   Quando o projeto estiver público, contribuições externas devem usar fork e
   merge request.

Enquanto o repositório estiver privado, issues, branches e merge requests
exigem acesso concedido pelo mantenedor.

Use [Conventional Commits](https://www.conventionalcommits.org/), por exemplo:
`fix(hub): restaurar comunicação com o backend`. Prefira commits assinados
quando sua conta GitLab estiver configurada para verificá-los.

## Ambiente de desenvolvimento

Requisitos: Python 3.11+, Node.js 22+, npm e JDK 26 para o Android.

```bash
python -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[dev]'

cd apps/hub
npm ci
```

Consulte a [documentação por plataforma](docs/README.md) para dependências
adicionais.

## Verificações locais

Execute as verificações afetadas pela mudança antes de abrir o merge request:

```bash
pytest tests/ -q
ruff check src/ tests/
ruff format --check src/ tools/
mypy src/

cd apps/hub
npm run lint
npm run typecheck
npm run test:coverage
npm run build
npm run test:e2e

cd ../android
./gradlew testDebugUnitTest lintDebug assembleDebug --no-daemon
```

## Merge requests

- Explique o problema, a solução, os riscos e como a mudança foi testada.
- Relacione a issue correspondente e atualize documentação e changelog quando
  houver impacto para usuários.
- Inclua capturas somente quando ajudarem a revisar uma mudança visual.
- Mantenha o escopo focado; refatorações não relacionadas devem ficar em outro
  merge request.
- Aguarde todos os jobs obrigatórios do GitLab CI.

Contribuições são licenciadas sob a [licença MIT](LICENSE) do projeto.
