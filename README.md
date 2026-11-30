<div align="center">
  <img src="assets/streamworks.png" alt="StreamWorks" width="250" />

# StreamWorks

  <p>
    <a href="https://github.com/bernardopg/streamworks/actions/workflows/ci.yml"><img src="https://github.com/bernardopg/streamworks/actions/workflows/ci.yml/badge.svg?branch=main" alt="CI" /></a>
    <a href="https://github.com/bernardopg/streamworks/actions/workflows/codeql.yml"><img src="https://github.com/bernardopg/streamworks/actions/workflows/codeql.yml/badge.svg?branch=main" alt="CodeQL" /></a>
    <a href="https://github.com/bernardopg/streamworks/releases/latest"><img src="https://img.shields.io/github/v/release/bernardopg/streamworks?sort=semver" alt="release" /></a>
    <a href="https://securityscorecards.dev/viewer/?uri=github.com/bernardopg/streamworks"><img src="https://api.securityscorecards.dev/projects/github.com/bernardopg/streamworks/badge" alt="OpenSSF Scorecard" /></a>
  </p>
</div>

StreamWorks é uma plataforma local-first para descobrir, organizar, validar e
reproduzir canais ao vivo e conteúdo sob demanda. Um único **StreamWorks Hub**
atende desktop, browser/PWA e operações; **Ao vivo** e **Cinema** têm catálogos
e publicações independentes. O Android usa o mesmo catálogo linear e a mesma
identidade em um app nativo.

## Comece aqui

Para desenvolver pelo checkout, use Python 3.11+, Node.js 26 e o Bun do
`packageManager` de `apps/hub/package.json`.
Instale as dependências do Hub com `cd apps/hub && bun install --frozen-lockfile`;
os scripts (`npm run ...`) continuam em Node. Os pacotes
Linux já incluem o runtime Python do backend. FFmpeg é necessário para
transcode no Safari; mpv é um fallback opcional no desktop.

```bash
git clone https://github.com/bernardopg/streamworks.git
cd streamworks
python -m pip install -e .

streamworks doctor   # verifica o ambiente
streamworks          # abre o Hub
```

Binários, checksums assinados e SBOM ficam nas
[releases do GitHub](https://github.com/bernardopg/streamworks/releases).

O primeiro início instala as dependências do renderer e gera o build local.

## Um launcher, quatro ambientes

| Plataforma   | Como abrir                                   | Ambiente                       |
| ------------ | -------------------------------------------- | ------------------------------ |
| Hub desktop  | `streamworks`                                | Electron · Linux/Windows/macOS |
| Web e iOS    | `streamworks web`                            | PWA · Safari/Chromium · LAN    |
| Android e TV | `cd apps/android && ./gradlew assembleDebug` | Kotlin · Compose · Media3      |
| Operações    | `streamworks <comando>`                      | Python · CLI local             |

Exemplos operacionais:

```bash
streamworks update
streamworks validate --preset moderate
streamworks vod       # valida filmes/séries e publica vod.m3u + vod.db
streamworks daily
streamworks web --local --port 9000
```

## Estrutura

```text
apps/
  hub/                 Electron + React + PWA
  android/             Android/Android TV nativo
src/                   pipeline, servidor e CLI Python
  reporting/dashboard/ relatório HTML gerado pelo pipeline
config/                fontes, filtros e perfis versionados
assets/                identidade visual e ícones de distribuição
docs/                  documentação por plataforma e responsabilidade
packaging/             integração dos sistemas operacionais
tests/                 regressões Python e contratos de integração
tools/                 geração de assets e smoke tests
streamworks            único entrypoint do checkout
```

Builds, caches, playlists, logs e análises locais não são versionados.

## Desktop Linux

Instale ou atualize a entrada XDG, todos os tamanhos do ícone e o launcher:

```bash
streamworks install
```

Isso mantém somente `StreamWorks Hub` no menu, atualiza os caches de ícones e
remove entradas antigas como `IPTV Control Room` e `IPTV Manager`.

## Distribuição

| Destino        | Artefatos                      | Disponibilidade                   |
| -------------- | ------------------------------ | --------------------------------- |
| Linux portátil | `.AppImage`, `.tar.xz`, `.zip` | GitHub Releases                   |
| Linux nativo   | `.deb`, `.rpm`, `.pacman`      | GitHub Releases                   |
| Arch Linux/AUR | `PKGBUILD`, `.SRCINFO`         | Publicação automática em releases |
| Android        | `.apk`, `.aab`                 | GitHub Releases                   |
| Verificação    | `SHA256SUMS`, SBOM CycloneDX   | GitHub Releases + atestação SLSA  |

Build Linux local: `cd apps/hub && npm run package:linux`. Para Android, veja
[Android](docs/platforms/android.md); para browser/iPhone/iPad, veja
[Web e iOS](docs/platforms/web-ios.md).

A instalação no Arch Linux após a publicação da release é:

```bash
yay -S streamworks-bin
```

O pacote AUR só é atualizado após a release pública e a validação real do
pacote em um ambiente Arch limpo.

## Documentação

O índice completo está em [docs/README.md](docs/README.md).

- [Arquitetura](docs/architecture/overview.md)
- [Hub desktop](docs/platforms/hub.md)
- [Playback e fallbacks](docs/architecture/playback.md)
- [Comandos](docs/reference/commands.md)
- [Configuração](docs/reference/configuration.md)
- [Operação do catálogo, snapshots e recuperação](docs/operations/catalog.md)
- [Observabilidade, watchdog e Telegram](docs/operations/observability.md)
- [Kodi](docs/integrations/kodi.md)
- [CI/CD e releases](docs/ci-cd-release.md)
- [Como contribuir](CONTRIBUTING.md)
- [Política de segurança](SECURITY.md)
- [Changelog](CHANGELOG.md)

## Qualidade

```bash
pytest tests -q -W error --ignore=tests/test_benchmarks.py \
  --cov=src --cov-branch --cov-fail-under=93
ruff check src/ tests/
mypy src/

cd apps/hub
npm run lint
npm run typecheck
npm run test:coverage
npm run build

cd ../android
./gradlew testDebugUnitTest lintDebug assembleDebug --no-daemon
```

O [GitHub Actions](docs/ci-cd-release.md) executa essas validações em cada PR
e publica artefatos de release em tags. `tools/ci/preflight.sh --all` reproduz
os gates rápidos localmente. Credenciais, keystores, playlists e URLs privadas permanecem fora do Git.
