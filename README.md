# StreamWorks

StreamWorks é uma plataforma local-first para descobrir, organizar, validar e
reproduzir canais ao vivo. Um único **StreamWorks Hub** atende desktop,
browser/PWA e operações; o Android usa o mesmo catálogo e a mesma identidade em
um app nativo.

![StreamWorks](assets/streamworks.png)

## Comece aqui

Requisitos principais: Python 3.11+, Node.js 22+ e npm. FFmpeg é necessário
para transcode no Safari; mpv é um fallback opcional no desktop.

```bash
git clone https://gitlab.com/bernardopg/streamworks.git
cd streamworks
python -m pip install -e .

streamworks doctor   # verifica o ambiente
streamworks          # abre o Hub
```

O primeiro início instala as dependências do renderer e gera o build local.

## Um launcher, quatro ambientes

| Plataforma | Como abrir | Ambiente |
| --- | --- | --- |
| Hub desktop | `streamworks` | Electron · Linux/Windows/macOS |
| Web e iOS | `streamworks web` | PWA · Safari/Chromium · LAN |
| Android e TV | `cd apps/android && ./gradlew assembleDebug` | Kotlin · Compose · Media3 |
| Operações | `streamworks <comando>` | Python · CLI local |

Exemplos operacionais:

```bash
streamworks update
streamworks validate --preset balanced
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

- Linux: `cd apps/hub && npm run package:linux`
- Android APK/AAB: veja [Android](docs/platforms/android.md)
- Browser/iPhone/iPad: veja [Web e iOS](docs/platforms/web-ios.md)
- Ícones: `tools/generate_brand_assets.sh`

## Documentação

O índice completo está em [docs/README.md](docs/README.md).

- [Arquitetura](docs/architecture/overview.md)
- [Hub desktop](docs/platforms/hub.md)
- [Playback e fallbacks](docs/architecture/playback.md)
- [Comandos](docs/reference/commands.md)
- [Configuração](docs/reference/configuration.md)
- [Kodi](docs/integrations/kodi.md)

## Qualidade

```bash
pytest tests/ -q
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

O pipeline GitLab executa essas validações e publica artefatos de release em
tags. Credenciais, keystores, playlists e URLs privadas permanecem fora do Git.
