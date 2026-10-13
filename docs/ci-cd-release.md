# CI/CD e releases

O GitLab CI valida o mesmo conjunto de componentes usado localmente e publica
artefatos somente a partir de tags SemVer (`vMAJOR.MINOR.PATCH`). O arquivo
`.gitlab-ci.yml` é o ponto de entrada; as definições ficam separadas em
`.gitlab/workflows/` para manter a raiz legível:

```text
.gitlab/workflows/
  base.yml       regras, caches e templates comuns
  quality.yml    lint, formatação e análise estática
  tests.yml      testes Python, Hub e Android
  security.yml   auditoria, secrets e SBOM
  dependencies.yml atualizações semanais pelo Renovate
  build.yml      builds reproduzíveis
  release.yml    pacotes, checksums e release GitLab
  aur.yml        validação e publicação de streamworks-bin
```

Os stages são `validate`, `lint`, `test`, `security`, `verify`, `build`,
`package` e `release`. O gate de `verify` impede a publicação quando qualquer
validador anterior falha, mesmo com a execução paralela por DAG.

## Quando o pipeline executa

| Origem | Resultado |
| --- | --- |
| Merge request | lint, análise estática, testes e builds de validação |
| Branch padrão | validação completa e artefatos temporários |
| Tag SemVer protegida | validação, empacotamento, checksums, release privada e espelho binário público |
| Outras branches | validações aplicáveis, sem publicação |

Jobs independentes usam DAG e cache por lockfile. Artefatos gerados não são
versionados; expiram conforme a finalidade do job. Segredos só podem existir
como variáveis GitLab mascaradas, protegidas e, quando possível, do tipo
arquivo.

O job `hub-e2e` compila o renderer e executa Chromium e Electron com Playwright
em Linux headless. O smoke Web cobre recuperação de backend em inicialização; o
smoke Electron reutiliza o mesmo perfil em dois starts e verifica a bridge,
token de controle, IPCs e URL final. Trace, screenshot e logs sanitizados são
retidos somente quando o teste falha.

O job `portable-python` monta o CPython embarcado com dependências fixas e
importa o backend completo. Em tags, `package-linux` também inicia o AppImage
final sob Xvfb e exige uma resposta válida de `/api/state`; a release é
bloqueada se o runtime publicado não conseguir subir o backend real.

O job Python mede branches, exige pelo menos 93% de cobertura combinada e usa
`-W error`. Vazamentos de arquivos, sockets ou recursos assíncronos são, assim,
falhas de release em vez de avisos descartáveis. O limite é uma baseline
anti-regressão; módulos críticos mantêm metas mais altas nos testes locais
(`pipeline` e `control room` 90%, catálogo 95% e HTTP 95%).

## Matriz de versões suportadas

| Componente | Versões testadas na CI | Por quê |
| --- | --- | --- |
| Python | 3.11 e 3.14 (`pytest-versions`) | 3.11 é o piso de `requires-python` e o runtime embarcado nos pacotes Linux; 3.14 é o topo usado em `validate` e nas máquinas de desenvolvimento |
| Node | 24 (`.node-base`) | Runtime das ferramentas de build e testes; Electron usa seu próprio Node embarcado |
| Bun | 1.4.3 | Instalação congelada pelo `bun.lock` e auditoria; não substitui o runtime Node dos scripts |
| Java | 26 (Temurin, `.android-base`) | JDK exigido pelo AGP 9.4 e alvo de `sourceCompatibility`/`jvmTarget` do módulo Android |

Só o Python varia entre o que a CI executa e o que o usuário executa, então é o
único com matriz. O job `pytest` mede cobertura uma vez, no piso; a matriz
apenas garante que a suíte passa nas duas pontas do intervalo declarado.

Os jobs bloqueantes da política de merge são todos os do pipeline: a branch
`main` é protegida (sem force-push, push e merge restritos a mantenedores), e o
projeto exige pipeline verde e discussões resolvidas, com merge sobre pipeline
pulado desabilitado — um job que não roda não libera merge.

## Emulador Android e KVM

`android-emulator-smoke` roda no runner marcado com a tag `kvm`. Sob emulação
por software o `system_server` perde `package`/`activity` ou `/sdcard` mesmo
depois de `sys.boot_completed=1`, e era essa instabilidade — não o app — que
mantinha o job fora do caminho bloqueante.

O runner do projeto expõe o dispositivo sem elevar o container inteiro:

```toml
[runners.docker]
  privileged = false
  devices = ["/dev/kvm"]
```

Verificado em 2026-08-04 dentro da imagem do job — na época
`eclipse-temurin:17-jdk-jammy`, hoje `26-jdk-jammy` — com essa exposição:
`emulator -accel-check`
reporta `KVM (version 12) is installed and usable`, o AVD API 34 completa o
boot em 32 s e `pm path android` e `/sdcard` respondem. `android_emulator_boot.sh`
escolhe `-accel on` ou `-no-accel` a partir do próprio `-accel-check`, então o
script continua utilizável em máquina sem KVM — apenas mais lento e instável.

Em tag o job é bloqueante: uma release não pode ser publicada com o smoke
pulado ou tolerado. Se o runner com a tag `kvm` estiver offline, o pipeline da
tag fica pendente, do mesmo modo que ocorre com a assinatura GPG.

## Catálogo local e cutover

`data/catalog.db`, cache de validação, snapshots, playlists e relatórios de
logo são estado operacional local: não devem ser enviados como artefatos de CI
nem anexados a releases, pois podem conter referências a streams privados. O
CI cobre migrações, deduplicação, HTTP, snapshots e contratos de consumidores
com fixtures sem rede pública.

A promoção do catálogo não é uma etapa de CI. Ela exige sete rotinas reais em
modo sombra, verificadas localmente com `streamworks catalog-verify` e
`streamworks catalog-cutover-status --required-runs 7`. Enquanto esse comando
não retornar `ready: true`, a saída legada M3U/XMLTV permanece oficial. Veja
[Catálogo e snapshots](operations/catalog.md) para recuperação e rollback.

## Deploy operacional no droplet

O droplet é configurado somente a partir deste repositório. Antes de uma
implantação, crie o snapshot operacional; depois use `tools/ci/droplet.sh deploy`.
O comando sincroniza código/configuração, instala as dependências declaradas
no venv, reconcilia o bloco cron gerenciado e executa um smoke da CLI. Ele não
envia `data/` nem playlists: esses diretórios são estado local do droplet e
precisam ser reconstruídos pelo `daily` ou restaurados por backup aprovado.

O cron chama `daily` como uma execução única para preservar o mesmo `run_id`
entre catálogo, validação e snapshot atômico. Se não houver catálogo/snapshot
no droplet, `catalog-export`, comparação e `active` devem falhar fechados até
que uma rotina diária completa publique o primeiro estado consistente.

## Artefatos

| Destino | Formatos | Uso |
| --- | --- | --- |
| Linux desktop | `.AppImage` | execução portátil do Hub |
| Pacote Linux | `.deb`, `.rpm`, `.pacman` | instalação nativa |
| Arquivo Linux | `.tar.xz`, `.zip` | instalação e espelhamento manual |
| Android | `.apk`, `.aab` | instalação e publicação em loja |
| Arch Linux/AUR | `PKGBUILD`, `.SRCINFO` | pacote `streamworks-bin` |
| Integridade | `SHA256SUMS` | verificação dos downloads |
| Cadeia de suprimentos | SBOM CycloneDX | inventário de componentes |

Os formatos efetivamente anexados a uma release são os produzidos pelos jobs
da tag, incluídos em `SHA256SUMS` e armazenados de forma permanente no Generic
Package Registry. O workflow publica a mesma matriz binária no projeto
principal e no espelho público `bernardopg/streamworks-releases`, sem criar
archives do checkout completo. Como todo pacote Python/Electron, os artefatos
contêm os componentes de runtime necessários à execução. Pacotes AUR não
contêm binários no repositório: o `PKGBUILD` referencia o AppImage imutável do
espelho.

### Retenção e armazenamento

O namespace GitLab é gratuito, então nada que regenere ou que já exista em
outro lugar fica guardado indefinidamente:

- `keep_latest_artifact=false` e limpeza automática de pipelines após 30 dias
  nos dois projetos. Com a trava de "último artefato" ligada, cada tag mantinha
  ~1 GB de artefatos para sempre, duplicando o Package Registry.
- O job `prune-releases` roda ao fim de toda tag (`tools/ci/prune_releases.py`):
  o projeto privado guarda só a release corrente e o espelho público as três
  últimas, para downgrade. A primeira poda (2026-10-05) removeu 94 releases e
  pacotes e liberou ~35 GB.
- O cache Android usa a chave única `android-v4`, gravada apenas pelo branch
  padrão e lida por tags e MRs. A chave antiga por ref criava 1–2,5 GB por tag
  sem reuso e fazia toda release compilar com cache frio.
- No host do runner, o timer de usuário `docker-runner-cleanup` executa
  `tools/ci/host_ci_cleanup.sh` diariamente: remove contêineres de job
  encerrados, `cache.zip` sem escrita há 14 dias, imagens sem tag além das
  duas mais novas por repositório e tags `streamworks-local` além das três
  mais novas. Use `--dry-run` para conferir antes.

Os pacotes Linux incluem um runtime CPython 3.11 verificável e relocável com
dependências de produção fixadas em `requirements-runtime.txt`; por isso o
backend funciona também em hosts sem Python instalado. Python 3.11+ continua
sendo requisito apenas para desenvolvimento e execução pelo checkout.

## Criar uma release

1. Garanta que a branch padrão esteja verde e que o `CHANGELOG.md` esteja
   atualizado.
2. Confirme que o espelho público e todos os downloads referenciados pelo
   `PKGBUILD` estão acessíveis sem autenticação.
3. Atualize a versão em todos os manifestos e confirme com
   `CI_COMMIT_TAG=vMAJOR.MINOR.PATCH python tools/check_release_metadata.py`,
   que é o job `release-metadata` e
   falha em qualquer divergência entre `pyproject.toml`,
   `src/streamworks_hub.py`, `apps/hub/package.json`,
   `HubPanel.tsx`, `build.gradle.kts`, notas fastlane do `versionCode`,
   `PKGBUILD` e `.SRCINFO`.
4. Recompile o renderer com `streamworks desktop --rebuild` (ou
   `cd apps/hub && npm run build`) e confirme que a UI mostra a nova versão.
   `apps/hub/out/` não é versionado e nenhum job de CI o publica: sem o
   rebuild, o Hub continua servindo o bundle antigo com a versão anterior.
5. Verifique que não existe uma tag com a versão escolhida (`git tag --list
   vMAJOR.MINOR.PATCH` não deve imprimir nada). Tags falhas são imutáveis: a
   recuperação sempre usa o próximo patch, nunca uma regravação.
6. Crie uma tag assinada no formato `vMAJOR.MINOR.PATCH`, verifique a
   assinatura localmente e envie-a ao GitLab. A tag deve apontar exatamente
   para o commit da versão que passou em `main`.
7. Acompanhe todos os jobs; não repita a tag com conteúdo diferente. O job AUR
   é bloqueante: release verde com pacote público antigo não é aceitável.
8. Valide as releases privada e pública, suas notas extraídas da seção da
   versão no `CHANGELOG.md`, checksums, assinaturas e instalação dos artefatos.
9. Confirme que o AUR publicou exatamente `MAJOR.MINOR.PATCH-1` e que o
   `PKGBUILD` baixa o AppImage e a assinatura da release imutável.

Exemplo:

```bash
git tag -s v1.1.0 -m "StreamWorks v1.1.0"
git verify-tag v1.1.0
git push origin v1.1.0

# Aceitação pós-publicação
glab release view v1.1.0
curl -fsSL 'https://aur.archlinux.org/rpc/v5/info/streamworks-bin' \
  | jq -e '.results[0].Version == "1.1.0-1"'
```

Os jobs `publish-release` e `publish-public-release` usam somente a seção
`## [MAJOR.MINOR.PATCH]` do changelog como notas. O arquivo completo continua
anexado para histórico. `SHA256SUMS` deve cobrir todos os pacotes e metadados;
`SHA256SUMS.asc` e a assinatura do AppImage devem validar com
`packaging/keys/streamworks-release-key.asc`.

## AUR

A publicação automática requer uma conta AUR, a chave SSH pública cadastrada
nela e a chave privada correspondente configurada no GitLab como variável
protegida e mascarada. O host `aur.archlinux.org` deve ser verificado por
`known_hosts`; a verificação de host nunca deve ser desativada.

### Variáveis protegidas por job

| Job | Variáveis | Obrigatoriedade |
| --- | --- | --- |
| Espelho binário público | `PUBLIC_RELEASE_TOKEN` | obrigatória; token de projeto com escopo `api` e função Maintainer |
| AUR | `AUR_SSH_PRIVATE_KEY_B64`, `AUR_SSH_KNOWN_HOSTS` | obrigatórias para publicar no AUR e verificar o host SSH |
| Android | `ANDROID_RELEASE_KEYSTORE_BASE64`, `STREAMWORKS_STORE_PASSWORD`, `STREAMWORKS_KEY_ALIAS`, `STREAMWORKS_KEY_PASSWORD` | obrigatórias para APK/AAB assinados |
| Assinatura da release | `RELEASE_GPG_PRIVATE_KEY_B64`, `RELEASE_GPG_PASSPHRASE` | obrigatórias; `release-manifest` assina `SHA256SUMS` e o AppImage |

A chave de assinatura é dedicada à release (fingerprint
`BAA02ADB0110F341143B612200142FAC7F3B52D9`, pública versionada em
`packaging/keys/streamworks-release-key.asc`). O `PKGBUILD` do AUR declara o
fingerprint em `validpgpkeys` e baixa o `.asc` do AppImage, então o `makepkg`
de qualquer usuário valida a assinatura automaticamente. O backup da chave
privada e da passphrase fica fora do repositório, em
`~/.streamworks-release-key/`.

Chaves binárias devem ser codificadas em base64 antes do cadastro. Nenhuma
dessas variáveis deve estar disponível em pipelines não protegidos.

O job de publicação deve:

1. executar somente em tags SemVer protegidas;
2. aguardar a criação dos artefatos e checksums;
3. atualizar versão, URLs e hashes em `PKGBUILD`;
4. regenerar `.SRCINFO` com `makepkg --printsrcinfo`;
5. validar o pacote em ambiente Arch limpo;
6. recusar versões inferiores à já publicada;
7. enviar apenas metadados, desktop, ícone e licença ao repositório AUR.

A instalação por `yay -S streamworks-bin` estará disponível após a primeira
publicação bem-sucedida. O código-fonte principal permanece privado; somente
os artefatos de distribuição e sua verificação são expostos pelo espelho.

## Falhas e recuperação

Corrija a causa no código ou workflow e crie uma nova versão patch. Tags e
artefatos publicados são imutáveis; não substitua silenciosamente uma release.
Em caso de comprometimento de credenciais, revogue a chave, suspenda o job AUR
e siga a [Política de Segurança](../SECURITY.md).
