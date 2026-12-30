<div align="center">

<img src="assets/brand/png/readme-banner.png" alt="StreamWorks: streaming local-first, da fonte ao player" width="100%" />

<p>
  <a href="https://github.com/bernardopg/streamworks/releases/latest"><img src="https://img.shields.io/github/v/release/bernardopg/streamworks?sort=semver&label=release&color=7c3aed" alt="Última release" /></a>
  <a href="https://github.com/bernardopg/streamworks/actions/workflows/ci.yml"><img src="https://github.com/bernardopg/streamworks/actions/workflows/ci.yml/badge.svg?branch=main" alt="CI" /></a>
  <a href="COVERAGE.md"><img src="https://img.shields.io/endpoint?url=https%3A%2F%2Fbernardopg.github.io%2Fstreamworks%2Fbadges%2Fcoverage.json" alt="Cobertura de testes" /></a>
  <a href="https://github.com/bernardopg/streamworks/actions/workflows/codeql.yml"><img src="https://github.com/bernardopg/streamworks/actions/workflows/codeql.yml/badge.svg?branch=main" alt="CodeQL" /></a>
  <a href="https://securityscorecards.dev/viewer/?uri=github.com/bernardopg/streamworks"><img src="https://api.securityscorecards.dev/projects/github.com/bernardopg/streamworks/badge" alt="OpenSSF Scorecard" /></a>
  <a href="https://www.bestpractices.dev/projects/17369"><img src="https://www.bestpractices.dev/projects/17369/badge" alt="OpenSSF Best Practices" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/bernardopg/streamworks?color=34d399" alt="Licença MIT" /></a>
</p>

<p>
  <a href="docs/platforms/hub.md"><img src="https://img.shields.io/badge/Linux-Hub-7c3aed" alt="Linux · Hub" /></a>
  <a href="docs/platforms/flatpak.md"><img src="https://img.shields.io/badge/Flatpak-local-4a90d9" alt="Flatpak · build local" /></a>
  <a href="docs/platforms/web-ios.md"><img src="https://img.shields.io/badge/Web-PWA%20e%20iOS-0891b2" alt="Web · PWA e iOS" /></a>
  <a href="docs/platforms/android-distribution.md"><img src="https://img.shields.io/badge/Android%20e%20TV-APK-168443" alt="Android e Android TV · APK" /></a>
  <a href="docs/platforms/samsung-tizen.md"><img src="https://img.shields.io/badge/Samsung%20TV-Tizen%20em%20teste-1565c0" alt="Samsung TV · Tizen em teste" /></a>
  <a href="docs/platforms/samsung-tizen.md"><img src="https://img.shields.io/badge/TizenBrew-m%C3%B3dulo%20local-1565c0" alt="TizenBrew · módulo local" /></a>
  <a href="docs/integrations/kodi.md"><img src="https://img.shields.io/badge/Kodi-addon-087ea4" alt="Kodi · addon" /></a>
  <a href="docs/operations/docker-local.md"><img src="https://img.shields.io/badge/Servidor-Docker-2563eb" alt="Servidor · Docker" /></a>
</p>
<p>
  <a href="https://streamworks.bebitterbebetter.com.br"><b>Site</b></a> ·
  <a href="#instalação"><b>Instalar</b></a> ·
  <a href="#como-funciona"><b>Como funciona</b></a> ·
  <a href="docs/README.md"><b>Documentação</b></a> ·
  <a href="CHANGELOG.md"><b>Novidades</b></a> ·
  <a href="CONTRIBUTING.md"><b>Contribuir</b></a>
</p>

</div>

**StreamWorks** junta as suas listas de streaming, testa cada canal e entrega
só o que funciona, na TV, no computador, no celular e em qualquer player
externo. Tudo roda na sua máquina ou no seu servidor: sem conta, sem nuvem e
sem telemetria.

<div align="center">
  <img src="docs/assets/mockups/todas-as-telas.webp" alt="O player do StreamWorks no notebook tocando um filme, a PWA no iPhone e o app Android tocando um canal ao vivo" width="92%" />
</div>

<div align="center">
  <img src="docs/assets/mockups/cinema.webp" alt="Ficha de filme no Hub, ao lado do Cinema no Android e no iPhone" width="45%" />
  <img src="docs/assets/mockups/android.webp" alt="Cinco telas do app Android: início, esportes, player ao vivo, ficha de filme e canal" width="45%" />
</div>

## Por que usar

| | |
| --- | --- |
| **Só canais que tocam** | Cada stream passa por validação em estágios (HTTP, manifesto e decodificação real com FFmpeg). O que falha descansa e é retestado depois. |
| **Um catálogo, todas as telas** | Hub desktop (Electron), PWA para browser e iPhone, app Android e Android TV nativo, Samsung TV em teste, Kodi e qualquer player que leia `.m3u`. |
| **Organizado de verdade** | Deduplicação, identidade de canal, 150+ grupos normalizados, logos conferidos, guia de programação e playlists prontas por país, idioma e gênero. |
| **Ao vivo e Cinema** | Ative uma ou mais playlists no Hub. Busque canais e rádios em Ao vivo ou consulte filmes e séries por addon no Cinema. |
| **Sua biblioteca** | Personalize os atalhos, salve títulos em Minha lista e retome a reprodução pelo [Hub](docs/platforms/hub.md). |
| **Operação visível** | Control room com funil do catálogo, motivos de falha, ranking de fontes e histórico. Alertas e comandos pelo Telegram. |
| **Seu, do começo ao fim** | Local-first, código aberto (MIT), releases assinadas, SBOM e atestação SLSA. |

## Instalação

<table>
<tr>
<td width="50%" valign="top">

**Linux (desktop)**

Na raiz de uma cópia confiável do projeto, escolha **um** comando.
O instalador exige Bash, curl e GnuPG. Ele verifica a assinatura do manifesto
e o SHA-256 antes de instalar. Para só conferir, acrescente `--verify-only`.

```bash
tools/install_release.sh deb 1.29.0       # Debian e Ubuntu
tools/install_release.sh rpm 1.29.0       # Fedora
tools/install_release.sh pacman 1.29.0    # Arch Linux
tools/install_release.sh AppImage 1.29.0  # ~/.local/bin/streamworks-hub
```

No Arch, use o AUR. O pacote nativo da 1.26.0 pede `http-parser`, ausente nos
repositórios atuais. Importe a chave do projeto para o makepkg.

```bash
gpg --import packaging/keys/streamworks-release-key.asc
yay -S streamworks-bin
```

Os pacotes já trazem o runtime Python do backend. Use `streamworks-hub --version`
ou `streamworks-hub --help` mesmo sem sessão gráfica. No AUR, `streamworks`
também abre o Hub e aceita as mesmas opções. Para comandos operacionais como
`doctor`, use `./streamworks doctor` na raiz do projeto após a instalação de
desenvolvimento.

</td>
<td width="50%" valign="top">

**Android e Android TV**

Com um aparelho autorizado no ADB, use `tools/install_release.sh apk 1.29.0`.
Também é possível baixar o `.apk` na
[última release](https://github.com/bernardopg/streamworks/releases/latest)
e instalá-lo. O app funciona sozinho ou conectado ao catálogo do seu servidor.
Na TV ele é operado só pelo controle remoto, com teclado próprio na busca e
o guia de programação no player.
Detalhes em [Android](docs/platforms/android.md).

**Samsung TV com Tizen**

O [cliente para a Q80AA](docs/platforms/samsung-tizen.md) está em desenvolvimento.
O CI gera um módulo TizenBrew e um widget para assinatura local. Para instalar
em casa, prepare o Tizen Studio e siga o guia de `tools/tizen_device.sh setup`.
A validação na TV física e a publicação no npm estão pendentes.

</td>
</tr>
<tr>
<td valign="top">

**Browser, iPhone e iPad**

Com o backend rodando, abra o endereço dele no navegador e instale a PWA:

```bash
streamworks web
```

Veja [Web e iOS](docs/platforms/web-ios.md).

</td>
<td valign="top">

**Servidor (Docker)**

Pipeline agendado, control room, gateway de playlists e bot do Telegram em
contêineres. Passo a passo em
[Stack Docker](docs/operations/docker-local.md).

</td>
</tr>
</table>

Cada release publica `SHA256SUMS` assinado, SBOM CycloneDX e atestação de
proveniência. Como conferir: [CI/CD e releases](docs/ci-cd-release.md).

### A partir do código

Requisitos: Python 3.11+, Node.js 22, 24 ou 26 e Bun (versão do `packageManager` de
`apps/hub/package.json`). FFmpeg é necessário para a validação e para o
transcode no Safari; mpv é um fallback opcional no desktop.

```bash
git clone https://github.com/bernardopg/streamworks.git
cd streamworks
python -m pip install -e .

streamworks doctor   # confere o ambiente
streamworks          # abre o Hub
```

O primeiro início instala as dependências do Hub e gera o build local.

## Como funciona

```mermaid
flowchart LR
    A[Fontes<br/>listas M3U e discovery] --> B[Fetch]
    B --> C[Merge e<br/>deduplicação]
    C --> D[Normalização<br/>grupos, país, logos]
    D --> E[Validação<br/>HTTP, manifesto, FFmpeg]
    E --> F[(Catálogo<br/>e snapshots)]
    F --> G[Playlists .m3u<br/>por seção]
    F --> H[Hub desktop<br/>e PWA]
    F --> I[Android<br/>e Android TV]
    F --> K[Samsung TV<br/>Tizen em teste]
    G --> J[Kodi, TiviMate,<br/>VLC e outros]
```

1. **Você cadastra as fontes.** O StreamWorks não hospeda nem distribui
   conteúdo: ele lê as listas que você configura em `config/sources.txt`.
2. **O pipeline baixa, junta e normaliza.** Entradas duplicadas viram um canal
   só, com país, gênero, idioma e logo.
3. **A validação testa cada stream** e registra por que cada um falhou. Hosts
   instáveis entram em quarentena e voltam sozinhos quando se recuperam.
4. **A publicação é atômica.** Um run só substitui o catálogo se terminar bem;
   o anterior continua no ar até lá. Se o novo catálogo encolher mais que o
   limite (30%), o daily segura a publicação e avisa no Telegram.
5. **Os clientes consomem o mesmo catálogo**: Hub, PWA, Android, Samsung TV e as playlists
   para players externos.

<div align="center">
  <img src="docs/assets/screenshots/control-room-historico.png" alt="Histórico: taxa de sucesso, streams válidos, falhas de fontes e logos ao longo dos runs" width="92%" />
</div>

## Plataformas e comandos

| Plataforma | Como abrir | Tecnologia |
| --- | --- | --- |
| Hub desktop | `streamworks` | Electron · Linux |
| Web e iOS | `streamworks web` | PWA · Safari e Chromium na rede local |
| Android e TV | [APK da release](https://github.com/bernardopg/streamworks/releases/latest) | Kotlin · Compose · Media3 |
| Samsung TV | [Instalação de teste](docs/platforms/samsung-tizen.md) | Tizen 6.0 · AVPlay e HTML5 |
| Kodi | [Addon e playlists](docs/integrations/kodi.md) | ZIP · M3U e XMLTV |
| Operações | `streamworks <comando>` | Python · CLI local |

```bash
streamworks update                      # baixa e normaliza, sem validar
streamworks validate --preset moderate  # testa os streams
streamworks daily                       # rotina completa com publicação
streamworks vod                         # filmes e séries: vod.m3u + vod.db
streamworks web --local --port 9000     # PWA em outra porta
streamworks install                     # atalho e ícones no menu do Linux
```

A referência completa está em [Comandos](docs/reference/commands.md).

## Documentação

| Para | Leia |
| --- | --- |
| Entender o projeto | [Arquitetura](docs/architecture/overview.md) · [Playback e fallbacks](docs/architecture/playback.md) |
| Usar em cada plataforma | [Hub desktop](docs/platforms/hub.md) · [Web e iOS](docs/platforms/web-ios.md) · [Android](docs/platforms/android.md) · [Samsung TV](docs/platforms/samsung-tizen.md) · [Kodi](docs/integrations/kodi.md) · [Addons](docs/integrations/addons.md) |
| Configurar | [Configuração](docs/reference/configuration.md) · [Comandos](docs/reference/commands.md) |
| Operar um servidor | [Stack Docker](docs/operations/docker-local.md) · [Catálogo e snapshots](docs/operations/catalog.md) · [Control room](docs/operations/control-room.md) · [Observabilidade e Telegram](docs/operations/observability.md) |
| Publicar e auditar | [CI/CD e releases](docs/ci-cd-release.md) · [Política de segurança](SECURITY.md) |
| Usar a marca | [Identidade visual e media kit](docs/reference/brand.md) |

O índice completo fica em [docs/README.md](docs/README.md).

## Qualidade e segurança

- **Testes:** mais de 4.000 testes Python com cobertura de branches acima de
  93%, testes do Hub (Vitest e Playwright), do Android (unidade e emulador) e do Tizen
  (pacotes, Chromium e gateway isolado).
  O estado medido de cada componente está em [Cobertura](COVERAGE.md).
- **Gate único:** nada entra no `main` sem o check `CI ok`, com lint, tipos,
  testes, auditoria de dependências, varredura de segredos e CodeQL.
- **Fuzzing:** os parsers que leem texto de terceiros rodam sob Atheris.
- **Cadeia de suprimentos:** dependências por hash, actions por SHA, imagens
  por digest, SBOM e proveniência em cada release.

Para reproduzir os gates localmente, veja [Como contribuir](CONTRIBUTING.md).
Para relatar uma vulnerabilidade, use o
[relato privado](https://github.com/bernardopg/streamworks/security/advisories/new).

## Estrutura

```text
apps/hub/        Electron + React + PWA (a mesma UI no desktop e no browser)
apps/android/    app nativo para Android e Android TV
apps/tizen/      Samsung TV, módulo TizenBrew e widget para assinatura local
src/             pipeline, servidor (control room) e CLI em Python
integrations/    addon de vídeo do Kodi
config/          fontes, filtros e perfis de playlist
deploy/docker/   stack do servidor
docs/            documentação por plataforma e responsabilidade
assets/          identidade visual e ícones
packaging/       integração com os sistemas operacionais
tests/, tools/   testes, fuzzing e ferramentas de build
```

Builds, caches, playlists, logs e credenciais ficam fora do Git.

## Contribuir

Contribuições são bem-vindas: correções, documentação, traduções e
ideias. Comece por [Como contribuir](CONTRIBUTING.md) e pelo
[Código de Conduta](CODE_OF_CONDUCT.md). Dúvidas e propostas cabem nas
[Discussions](https://github.com/bernardopg/streamworks/discussions); bugs,
nas [issues](https://github.com/bernardopg/streamworks/issues).

## Aviso legal

O StreamWorks é uma ferramenta para organizar e reproduzir listas de streaming.
O projeto não fornece, hospeda nem indexa conteúdo, e não tem vínculo com os
canais ou serviços que aparecem nas listas configuradas por quem o usa. Cada
pessoa é responsável por usar apenas fontes às quais tem direito de acesso.

## Licença

[MIT](LICENSE) © Bernardo Pinto Gomes
