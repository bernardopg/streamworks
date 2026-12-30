# Como contribuir

Obrigado por contribuir com o StreamWorks. Mudanças pequenas, testáveis e
documentadas são mais fáceis de revisar e manter.

Ao participar, siga o [Código de Conduta](CODE_OF_CONDUCT.md) e não inclua
playlists, credenciais, URLs privadas, keystores ou dados pessoais no Git.
Vulnerabilidades devem seguir a [Política de Segurança](SECURITY.md).

Issues, discussões e pull requests em inglês são bem-vindos (*English is
welcome*); a documentação é mantida em português do Brasil.

## Antes de começar

1. Pesquise as [issues existentes](https://github.com/bernardopg/streamworks/issues).
2. Para mudanças relevantes, abra uma issue com problema, escopo e proposta.
3. Crie uma branch curta a partir do `main` (membros) ou um fork
   (contribuições externas) e abra um pull request.

Use [Conventional Commits](https://www.conventionalcommits.org/), por exemplo:
`fix(hub): restaurar comunicação com o backend`. Prefira commits assinados
quando sua conta GitHub estiver configurada para verificá-los. O `main` exige
commits assinados; contribuição externa sem assinatura entra por squash feito
pelo mantenedor, com a autoria preservada.

O CI de um pull request de fork só roda depois que o mantenedor libera a
execução. O auto-merge vale apenas para PRs do mantenedor e do Dependabot.

## Ambiente de desenvolvimento

Requisitos: Python 3.11+, Node.js 22, 24 ou 26, Bun (versão do `packageManager` de
`apps/hub/package.json`) e JDK 27 para o Android.

```bash
python -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[dev]'

cd apps/hub
bun install --frozen-lockfile
```

Consulte a [documentação por plataforma](docs/README.md) para dependências
adicionais.

## Verificações locais

Execute as verificações afetadas pela mudança antes de abrir o pull request:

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

### Samsung TV

Com o Hub compilado, instale o Chromium com
`(cd apps/hub && ./node_modules/.bin/playwright install chromium)`.
Na raiz, rode `tools/tizen_device.sh test` com FFmpeg, zip, unzip e Caddy
ou Docker. Os testes usam catálogo e mídia sintéticos. Para alterar uma
distribuição, confira o conteúdo de ambos os arquivos em
`build/tizen/release/` e os contratos em `tests/test_ci_workflows.py`.
O [guia de Tizen](docs/platforms/samsung-tizen.md) separa o diagnóstico
local da validação física. Nunca anexe perfil, DUID ou credencial à PR.

## Pull requests

- Explique o problema, a solução, os riscos e como a mudança foi testada.
- Funcionalidade nova entra com testes automatizados no mesmo pull request;
  correção de bug entra com o teste que reproduz a falha. O gate de cobertura
  (93% no Python) reprova código novo sem teste. A cobertura de todos os
  componentes, os pisos e como medir localmente estão em
  [COVERAGE.md](COVERAGE.md); o plano de testes e as tarefas, em
  [`.tasks/`](.tasks/PLANNING.md).
- Relacione a issue correspondente e atualize documentação e changelog quando
  houver impacto para usuários.
- Inclua capturas somente quando ajudarem a revisar uma mudança visual.
- Mantenha o escopo focado; refatorações não relacionadas devem ficar em outro
  pull request.
- Aguarde o check `CI ok` do GitHub Actions, que agrega todos os jobs
  obrigatórios. `tools/ci/preflight.sh --all` reproduz os gates localmente.

Contribuições são licenciadas sob a [licença MIT](LICENSE) do projeto.
