# CI/CD e releases

O CI roda no **GitHub Actions**, em runners hospedados (gratuitos para o
repositório público). Nada de CI roda na máquina local desde 2026-11-30: o
GitLab Runner Docker com KVM e o timer de limpeza dos caches dele foram
removidos junto com o GitLab CI. Os workflows ficam em `.github/workflows/`:

```text
.github/
  workflows/
    ci.yml                   gate de merge (PR, push no main, workflow_call)
    audit.yml                pip-audit, bun audit, OSV-Scanner e Trivy; semanal e no gate
    release.yml              tag vX.Y.Z: pacotes, assinatura, release e AUR
    codeql.yml               SAST (Python, TypeScript/JS, Kotlin e os workflows)
    dependency-review.yml    bloqueia dependência vulnerável nova em PR
    dependency-graph.yml     envia o grafo resolvido do Gradle (alertas transitivos)
    scorecard.yml            OpenSSF Scorecard na aba Security
    automerge.yml            auto-merge dos PRs do mantenedor e do Dependabot
    fuzz.yml                 fuzzing com Atheris (M3U, EPG, HLS, config); em PR e semanal
    android-benchmark.yml    Macrobenchmark do app Android; noturno, com histórico
    flatpak.yml              Flatpak do Hub: constrói, valida e abre; PR que o toca e manual
    coverage.yml             cobertura de todos os componentes; noturno, relatório e Pages
    mutation.yml             mutação Python por recorte, semanal ou manual
    pipeline-scale.yml       carga sintética semanal ou manual
    site.yml                 build e publicação do site, com verificação diária
  actions/                   setup compartilhado (Python, Hub, Android)
  ci-images/Dockerfile       pins por digest das imagens de ferramenta
  ci-tools/                  ferramentas Python do CI instaladas por hash
  dependabot.yml             atualização de dependências
  zizmor.yml                 configuração do zizmor
.gitleaks.toml               exceções revisadas do Gitleaks
```

## Quando cada workflow executa

| Origem | Resultado |
| --- | --- |
| Pull request | `CI`, `CodeQL` e `Dependency review`; Android só se o PR tocar `apps/android/`, `.github/` ou `tools/ci/android_*` |
| Push no `main` | `CI` completo (inclui Android e emulador), `CodeQL`, `Scorecard` e, quando muda o app ou seu ambiente de build, `Grafo de dependências` |
| Tag `vMAJOR.MINOR.PATCH` | `Release`: o `CI` inteiro via `workflow_call`, pacotes, checksums assinados, GitHub Release e AUR |
| `workflow_dispatch` de `Release` no `main` | ensaio completo da release, assinando com as chaves reais, sem publicar |
| PR que toca `packaging/flatpak/`, o processo principal ou as dependências do Hub, e `workflow_dispatch` | `Flatpak`: constrói, instala e abre o Hub sem tela; fora do `CI ok` porque depende do Flathub |
| Domingo 02:17 (São Paulo) e `workflow_dispatch` | `Pipeline em escala` com fontes sintéticas, fora do gate de PR |
| Segunda às 03:00, 03:30 e 04:00 (São Paulo) | `Auditoria`, `CodeQL` e `Scorecard`, respectivamente, contra o `main` parado |
| Toda noite 03:41 (São Paulo) e `workflow_dispatch` | `Coverage` no `main`, se entrou commit desde o último relatório completo |
| Toda noite 03:27 (São Paulo) e `workflow_dispatch` | `Desempenho Android`: abertura e rolagem num AVD API 34, comparadas com a mediana das últimas execuções ([detalhes](platforms/android-benchmarks.md#histórico-e-regressão)) |
| Push no `main` que toca o site ou os documentos, todo dia 06:30 (São Paulo) e `workflow_dispatch` | `Site`: build do Astro e deploy na Hostinger, se o site no ar não estiver no commit atual |

O `Coverage` não é gate de merge: o PR continua barrado pelo
`--cov-fail-under=93` do `pytest` e pelos limites do Vitest no `ci.yml`. Ele
mede todos os componentes com os coletores de `tools/coverage/` (Python,
Hub React/Electron e Android JVM), monta o relatório (`coverage-site`, com
`summary.json`, `merged.lcov` e HTML), confere os pisos de
`tools/coverage/floors.json` e a catraca de 80% nas linhas alteradas desde o
último relatório, e fica vermelho quando um componente cai abaixo do piso. O
site e os badges do `COVERAGE.md` vão para o GitHub Pages só quando a variável
do repositório `COVERAGE_PAGES` vale `true` e o Pages usa a origem "GitHub
Actions"; nenhum job faz push com o `GITHUB_TOKEN`. Detalhes em
[`COVERAGE.md`](../COVERAGE.md).

O job `ci-ok` agrega os jobs do `ci.yml`, menos `android-emulator-experimental`, e
é o único check exigido pela proteção do `main`. Assim, adicionar ou renomear um job não exige mexer na
regra, e um job pulado (Android em PR que não toca o app) não bloqueia o merge;
um job que falhou ou foi cancelado bloqueia.

As regras ficam em rulesets do repositório (Settings → Rules), sem nenhum
bypass, nem para o administrador. O ruleset `main protegido` exige:

- mudança só por pull request, com as conversas resolvidas;
- `CI ok` verde com o branch atualizado em relação ao `main`;
- commits assinados;
- nenhum alerta novo do CodeQL de severidade alta ou crítica;
- merge por merge commit ou squash, sem force-push nem exclusão do branch.

O projeto tem um único mantenedor, então o ruleset não exige aprovação de
revisor: ninguém pode aprovar o próprio PR, e a regra travaria todo merge. O
Scorecard aponta isso em `Code-Review` e `Branch-Protection`; é uma limitação
aceita, compensada pelo gate automático. PR de fork só roda o CI depois de
liberado pelo mantenedor (aprovação exigida para todo contribuidor externo) e
entra por squash, porque o commit do contribuidor pode não ser assinado.

As tags `v*` não podem ser apagadas nem movidas, então uma tag falha é
recuperada com o próximo patch, nunca regravada.

### Auto-merge

`automerge.yml` liga o auto-merge em todo PR aberto pelo dono do repositório
ou pelo Dependabot, a partir de um branch do próprio repositório. O merge só
acontece quando o ruleset é atendido. Ficam de fora: PR de fork, PR de outro
autor, rascunho e PR com o label `sem-automerge`. Para desligar depois de
aberto: `gh pr merge --disable-auto <número>`.

O workflow usa o secret `AUTOMERGE_TOKEN` (PAT fine-grained do mantenedor,
restrito a este repositório, com `Contents` e `Pull requests` de escrita). Ele
precisa estar cadastrado duas vezes, em *Actions secrets* e em *Dependabot
secrets*, porque PR do Dependabot só enxerga o segundo cofre. Sem o secret, o
merge sai pelo `GITHUB_TOKEN` e **não dispara** CI, CodeQL nem o grafo de
dependências no `main`: foi assim que os PRs #4 e #7 entraram sem verificação
pós-merge.

Todas as actions são pinadas por SHA de commit (o repositório recusa action
sem SHA: *Require actions to be pinned to a full-length commit SHA*), com a
versão em comentário
(`uses: actions/checkout@<sha> # v7.0.1`); `tests/test_ci_workflows.py`
reprova uma action pinada por tag. O token padrão é só leitura em todos os
workflows; cada job pede apenas a permissão de escrita de que precisa.

As imagens de ferramenta (ShellCheck, actionlint, zizmor, TruffleHog, Gitleaks,
OSV-Scanner, Trivy, electron-builder e Arch Linux) ficam em `.github/ci-images/Dockerfile`, um arquivo que nunca é
construído: ele existe porque o Dependabot não atualiza imagens citadas em
`docker run` ou `container:` de workflow, mas atualiza tag e digest de cada
`FROM`. Os jobs leem a imagem com `tools/ci/ci_image.sh <estágio>`.

O job `build-hub` compila o Hub uma vez, em paralelo a ESLint, TypeScript e
Vitest. Os três grupos de `hub-e2e` baixam o mesmo `hub-out` da execução.
Cada grupo executa Chromium e Electron com Playwright
em Linux headless. Ele roda em três runners, um por grupo do `projects` de
`apps/hub/playwright.config.ts`; arquivo novo cai no grupo `demais`. O smoke Web cobre recuperação de backend em inicialização; o
smoke Electron reutiliza o mesmo perfil em dois starts e verifica a bridge,
token de controle, IPCs e URL final. Só o grupo `alternativas` prepara o runtime portátil e monta
o pacote Linux a partir desse build (`npm run package:linux:from-build`).
O teste `packagedElectron.spec.ts` abre o pacote com a pasta
pessoal vazia: primeiro uso, atualização de versão, coleta, validação,
reprodução com conversão e segundo plano. Trace, screenshot e logs sanitizados são
retidos somente quando o teste falha. O Ubuntu 24.04 bloqueia user namespaces
sem privilégio via AppArmor, e o sandbox do Chromium depende deles, por isso o
job libera `kernel.apparmor_restrict_unprivileged_userns` antes dos testes.

O job `portable-python` monta o CPython embarcado com dependências fixas e
importa o backend completo. Em tags, `package-linux` também inicia o AppImage
final sob Xvfb e exige uma resposta válida de `/api/state`; a release é
bloqueada se o runtime publicado não conseguir subir o backend real.

O job Python mede branches, exige pelo menos 93% de cobertura combinada e usa
`-W error`. Vazamentos de arquivos, sockets ou recursos assíncronos são, assim,
falhas de release em vez de avisos descartáveis. O limite é uma baseline
anti-regressão; módulos críticos mantêm metas mais altas nos testes locais
(`pipeline` e `control room` 90%, catálogo 95% e HTTP 95%). A linha `TOTAL`
da cobertura vai para o resumo do job. Os workflows usam `shell: bash`
explícito, que liga `-o pipefail`: sem ele, `pytest | tee` sairia 0 com a suíte
reprovada.

### Samsung TV no CI e na release

O grupo `demais` usa o Chromium, o FFmpeg e o renderer já disponíveis e
executa `tools/tizen_device.sh test`. Os E2E usam o Control Room isolado,
Caddy e mídia sintética. Os testes também abrem os dois arquivos de
distribuição e comparam cada entrada com o app exercitado. Se passarem,
o job envia somente `build/tizen/release/` como `streamworks-tizen` por
sete dias. A matriz inteira continua obrigatória para `CI ok`.

O ensaio e a tag baixam esse artefato do próprio CI reutilizável. O job
`release-manifest` exige os dois arquivos, inclui as somas no manifesto,
gera as assinaturas GPG e envia os arquivos com `release-metadata`.
Na tag, a atestação de origem também cobre os dois. A release não faz
login na Samsung, não assina com o perfil da TV e não publica no npm.
Consulte [instalação e diagnóstico](platforms/samsung-tizen.md).

### Onde se evita trabalho repetido

| Workflows | Decisão |
| --- | --- |
| CI e Release | No gate, quatro compilações do Hub passam a uma e três montagens do pacote de teste passam a uma. A release mantém o build nativo e o smoke do AppImage no contêiner de distribuição. |
| Auditoria e Mutação | O Trivy reutiliza os bancos por dia UTC e ainda confere atualizações a cada análise. A mutação reaproveita o cache pip pelos dois arquivos de requisitos e substitui execuções do mesmo recorte e ramo. |
| Grafo de dependências e Scorecard | O grafo só roda em pushes com mudanças no Android, na preparação do SDK ou no próprio workflow, além do disparo manual. O Scorecard substitui a análise anterior do ramo quando entra um push. |
| CodeQL, Dependency review e Auto-merge | Conservam a varredura, a verificação de dependências e a espera pelo gate obrigatório. Um novo commit já cancela análises obsoletas de PR. |
| Flatpak e Fuzz | Já filtram os arquivos de entrada em PR. Os testes de sandbox e os alvos do Atheris têm dependências distintas. |
| Coverage e Site | Conferem a revisão antes de repetir o trabalho agendado. O deploy do site permanece isolado dos artefatos de PR. |
| Desempenho Android e Pipeline em escala | Preservam medições seriadas, histórico e parâmetros de cada ensaio. |

Para medir tempo de máquina, compare a soma das durações dos jobs de
execuções equivalentes. Para medir espera até o merge, compare a duração
até `CI ok`. As contagens acima descrevem etapas eliminadas, sem estimar minutos.

## Segurança no gate

Todo PR, push no `main` e tag passam por estas verificações, além dos testes:

| Job | Ferramenta | O que reprova |
| --- | --- | --- |
| `secrets` | TruffleHog | credencial **verificada** no provedor em qualquer commit novo (base do PR, `before` do push ou base do merge queue; sem base, todo o histórico do HEAD) |
| `secrets` | Gitleaks | padrão de segredo na árvore do commit, com as exceções estreitas de `.gitleaks.toml` (caminho **e** linha) |
| `ci-config` | zizmor | injeção de template, credencial persistida no checkout, pin solto, imagem sem digest e `cooldown` do Dependabot abaixo de 7 dias |
| `ci-config` | yamllint e actionlint | YAML e semântica dos workflows (o actionlint roda o ShellCheck em cada `run:`) |
| `audit` | pip-audit, bun audit, OSV-Scanner e Trivy | dependência com vulnerabilidade conhecida (Trivy: HIGH/CRITICAL com correção, misconfig e segredo) |
| `docker-deps` | pip `--require-hashes` | fechamento incompleto ou hash divergente nas dependências da imagem Docker |

Fora do gate, `fuzz.yml` roda o Atheris (libFuzzer) sobre os parsers que
recebem entrada de terceiros, um job por alvo, cada um com as sementes em
`tools/fuzz/corpus/<alvo>/`:

| Alvo | Harness | O que confere |
|---|---|---|
| `m3u` | `tools/fuzz/fuzz_m3u.py` | `parse_extinf`, `parse_source_line`, headers de playback embutidos na URL e slugs |
| `epg` | `tools/fuzz/fuzz_epg.py` | guia XMLTV (`hub_guide.parse_xmltv`): só `ParseError`, programa dentro da janela, título no limite |
| `hls` | `tools/fuzz/fuzz_hls.py` | reescrita de manifesto do relay HLS, allowlist do proxy e `validate_playable_url` do mpv |
| `config` | `tools/fuzz/fuzz_config.py` | `sources.txt`, `blocked_hosts.txt`, `filters.txt` (item validado volta igual depois de gravado e relido) e `runtime_settings.json` |

Cada alvo roda 2 minutos em PR que toca esses módulos e 20 minutos toda
segunda; um crash reprova o job e publica o input no artifact
`fuzz-crashes-<alvo>`. Crash novo vira teste em
`tests/test_fuzz_regressions.py`, que roda no `pytest` sem o Atheris.

O TruffleHog só reprova o que confirma no provedor porque o histórico legado
traz URLs de playlists públicas de terceiros (tokens de CDN expirados) que
gerariam centenas de achados não verificáveis; o Gitleaks cobre por padrão o
que não tem verificação online. O mesmo Gitleaks roda no `pre-commit`, antes
de o segredo chegar ao histórico. O CodeQL (Python, TypeScript/JS, Kotlin e
workflows, suíte `security-extended`) e o dependency review rodam em workflows
próprios no PR; o Scorecard e o secret scanning com push protection do GitHub
completam a cobertura.

Todo `actions/checkout` usa `persist-credentials: false`: nenhum job faz push
com o `GITHUB_TOKEN`, e credencial gravada em `.git/config` só serviria para
vazar via artifact, cache ou passo seguinte.

### Dependências Python com hash

O que vai para o usuário instala só por hash: `requirements-runtime.txt`
(Python portátil dos pacotes Linux), `deploy/docker/requirements-docker.txt` e
`deploy/docker/requirements-build.txt` (imagem Docker), além das ferramentas
Python do CI em `.github/ci-tools/`. Cada arquivo é o fechamento transitivo
completo com o sha256 de cada wheel/sdist publicado, e o `pip` roda com
`--require-hashes`; a imagem instala o pacote com `--no-deps
--no-build-isolation`, para o backend de build também vir dos pins. A imagem
base do Dockerfile é pinada por digest. O Dependabot atualiza versão e hashes
juntos; se uma versão nova trouxer uma dependência que não está no arquivo, o
`docker-deps`, o `portable-python` ou o `pip-audit` falham no próprio PR, e o
arquivo é regenerado com `uv pip compile --generate-hashes` (comando no
cabeçalho de cada arquivo). `requirements-dev.txt` fixa só versão: é ambiente
de CI e desenvolvimento, nunca é distribuído. O
`.github/ci-tools/requirements-xdist.txt` é instalado por cima dele com
`--no-deps`, por isso não repete o pin do `pytest`.

## Matriz de versões suportadas

| Componente | Versões testadas na CI | Por quê |
| --- | --- | --- |
| Python | 3.11 e 3.15 (`pytest-versions`) | 3.11 é o piso de `requires-python` e o runtime embarcado nos pacotes Linux; 3.15 é o topo usado nas máquinas de desenvolvimento e na imagem Docker |
| Node | 26 (`setup-hub`) | Runtime das ferramentas de build e testes; Electron usa seu próprio Node embarcado |
| Bun | `packageManager` de `apps/hub/package.json` | Instalação congelada pelo `bun.lock` e auditoria; não substitui o runtime Node dos scripts |
| Java | 27 (Temurin, `setup-android`) | Roda o Gradle; AGP 9.5 + Kotlin 2.4 compilam com `JavaVersion.VERSION_26` |

O job `pytest` mede cobertura no piso. O `pytest-versions` repete a suíte
na versão mais nova do Python. Os dois usam `pytest-xdist` com um processo por
núcleo do runner (`-n auto --dist worksteal`).

## Ensaio do pipeline em contêiner

O workflow `pipeline-scale.yml` usa um runner Linux por até 60 minutos,
com 180.000 canais, o tamanho do daily real, e 1.240.000 entradas VOD. Para reproduzir em Linux com
Docker, cgroup v2 com `memory.peak` e escrita em `/mnt/devcache/tmp`,
execute o comando abaixo na raiz do checkout como usuário comum.

```bash
MEMORY_MIB=1024 tools/ci/pipeline_scale.sh --live 100 --vod 190000
```

O build usa o Dockerfile do pipeline e precisa de rede para as dependências.
Cada etapa roda com `--network none`, sem swap e com um novo cgroup.
Só o diretório temporário do ensaio persiste entre etapas. O servidor HTTP
no loopback serve as playlists, o XMLTV e um vídeo MPEG-TS gerado pelo FFmpeg.
Ajuste `--latency-ms`, `--error` (500 a 599) e `--truncate` (bytes enviados)
para variar os erros. O XMLTV é uma fixture disponível para consumo. O job
não executa a importação de EPG, o diário inteiro nem a publicação.

O artifact `pipeline-scale` guarda `coverage/pipeline-scale.jsonl` por 14 dias.
O tempo mede a chamada à CLI, sem build, boot ou conferência. O pico inclui
o servidor, os subprocessos e o cache de arquivos do cgroup. O campo
`process_peak_rss_kib` registra à parte o maior RSS de um processo filho.
O ensaio reprova por OOM, pico acima do limite, saída
não zero ou divergência entre os dados esperados e o manifesto, o catálogo
SQLite, os eventos de progresso, as playlists e o relatório da validação
de até dois canais.
As duas falhas de origem devem aparecer no fetch sem perder as fontes boas.
Se o contêiner cair antes de medir, consulte o código de saída da etapa.

## Android SDK

Os jobs Android não usam o SDK pré-instalado no runner. Ele traz o
cmdline-tools mais novo, e a partir do 23.0 o `sdkmanager` virou shim do
"Android CLI", baixado em tempo de execução sem versão nem checksum fixos e com
coleta de métricas por padrão. `tools/ci/android_sdk_setup.sh` instala o
cmdline-tools 22.0 (último com o `sdkmanager` nativo) conferido por SHA-256,
`platforms;android-37.2` (o app compila contra a API 37.2, a estável mais
nova; o Compose 1.13 exige pelo menos a 37.1) e `build-tools;37.0.0`, e
reinstala o build-tools se um binário exigido pelo AGP faltar no cache. O
cmdline-tools 24.0 continua fora: o binário `android` dele é só um lançador
que baixa o CLI de `dl.google.com/android/cli/latest/`, sem versão fixa. O
cache do SDK é por versão do script; o do Gradle
(`gradle/actions/setup-gradle`) só é gravado pelo `main`, então um PR não
consegue envenenar o cache que a tag de release consome.

## Emulador Android e KVM

`android-emulator-smoke` instala o APK e o APK de teste num AVD API 34 e roda a
instrumentação. Sob emulação por software o `system_server` perde
`package`/`activity` ou `/sdcard` mesmo depois de `sys.boot_completed=1`, e era
essa instabilidade — não o app — que mantinha o job fora do caminho
bloqueante. Os runners Linux hospedados do GitHub expõem `/dev/kvm`; o job só
precisa da regra udev que libera o dispositivo ao usuário do runner, e
`android_emulator_boot.sh` escolhe `-accel on` ou `-no-accel` pelo
`emulator -accel-check`, então o script continua utilizável em máquina sem KVM
— apenas mais lento e instável.

A API 34 continua obrigatória no `main`, nas tags e nos PRs que tocam Android ou
CI. Os outros AVDs ficam no job `android-emulator-experimental`, fora do `needs` do
`ci-ok`: não bloqueiam nem atrasam o merge. A exceção está em `CI_OK_EXCEPTIONS`,
em `tests/test_ci_workflows.py`. Os dois jobs usam a mesma receita, a ação composta
`.github/actions/android-emulator-smoke`. Cada AVD usa um runner por até 45 minutos,
com cache do SDK e artifact de logs (com o logcat, quando reprova).

| AVD | Imagem | O que roda |
| --- | --- | --- |
| `api34` | `android-34;default;x86_64` | a suíte inteira; obrigatória |
| `tv24` | `android-24;android-tv;x86`, 1 GiB, D-pad | `TvFocusTest` |
| `api37` | `android-37.2;default;x86_64` | a suíte inteira |

A imagem da API 37 é a 37.2, e não a 37.0, porque o SELinux da 37.0 nega ao serviço
ClearKey os buffers do decodificador e o `ClearKeyPlaybackTest` só passa ali com
`setenforce 0`. Na release, que chama este workflow inteiro, os pacotes ainda
esperam os experimentais terminarem, mas uma falha deles não a reprova.

Antes de tornar a TV obrigatória, observar uma semana estável, que termina em
2027-01-03. Veja o [roteiro local](platforms/android.md#smoke-de-foco-no-android-tv-api-24).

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

## Deploy operacional

Não há comando de deploy à mão: o merge no `main` é o deploy. Na máquina de
cálculo, cada job compara a imagem com o `main` e a reconstrói quando ela
ficou para trás (AUD-13). No host de publicação, o timer `publish` (a cada 5
minutos) chama `tools/ci/deploy_host.sh`, que recria o control-room só
quando o diff toca algo que roda lá e volta à imagem anterior se o
healthcheck falhar (AUD-12). Detalhes em
[Stack Docker](operations/docker-local.md), "Host de publicação acompanha o
`main`".

## Artefatos

| Destino | Formatos | Uso |
| --- | --- | --- |
| Linux desktop | `.AppImage` | execução portátil do Hub |
| Pacote Linux | `.deb`, `.rpm`, `.pacman` | instalação nativa |
| Arquivo Linux | `.tar.xz`, `.zip` | instalação e espelhamento manual |
| Android | `.apk`, `.aab` | instalação e publicação em loja |
| [Samsung TV](platforms/samsung-tizen.md) | `StreamWorks-Tizen-widget.zip` | conteúdo sem assinatura Samsung para empacotar localmente |
| TizenBrew | `StreamWorks-TizenBrew.tgz` | módulo para publicação separada no npm |
| Kodi 21 | `plugin.video.streamworks-<versão>.zip`, `addons.xml` | addon de vídeo ([kodi.md](integrations/kodi.md)); a versão é a do `addon.xml`, não a da release |
| Arch Linux/AUR | `PKGBUILD`, `SRCINFO` | pacote `streamworks-bin` (o `SRCINFO` da release é o `.SRCINFO` do AUR; o GitHub não aceita asset com ponto inicial) |
| Integridade | `SHA256SUMS`, `SHA256SUMS.asc`, `.asc` de cada binário | verificação dos downloads |
| Cadeia de suprimentos | SBOM CycloneDX, atestação SLSA | inventário e proveniência |

Os formatos efetivamente anexados a uma release são os produzidos pelos jobs
da tag e incluídos em `SHA256SUMS`, publicados como assets da
[GitHub Release](https://github.com/bernardopg/streamworks/releases). Com o
repositório público, não há mais espelho binário separado: o antigo projeto
`streamworks-releases` do GitLab ficou arquivado com o histórico até a v1.15.0,
e as releases v1.13.0, v1.14.0 e v1.15.0 foram copiadas para o GitHub com os
mesmos arquivos e checksums. Nelas o `SHA256SUMS` assinado ainda cita
`.SRCINFO`, publicado como `SRCINFO`; use `sha256sum -c --ignore-missing`
ou confira esse arquivo pelo nome novo. Pacotes AUR não contêm binários no repositório: o
`PKGBUILD` referencia o AppImage imutável da GitHub Release.

Cada binário também recebe uma atestação de proveniência
(`actions/attest-build-provenance`), verificável sem confiar no checksum
publicado ao lado:

```bash
gh attestation verify StreamWorks-Hub-1.16.0-x86_64.AppImage --repo bernardopg/streamworks
```

### Retenção e armazenamento

Releases e assets do GitHub não têm cota de armazenamento em repositório
público, então todas as releases ficam; não há mais poda pós-release. Os
artifacts entre jobs expiram em 7 a 90 dias conforme a finalidade (os
metadados AUR e de release ficam 90 dias para depuração pós-release).

Os pacotes Linux incluem um runtime CPython 3.11 verificável e relocável com
dependências de produção fixadas em `requirements-runtime.txt`; por isso o
backend funciona também em hosts sem Python instalado. Python 3.11+ continua
sendo requisito apenas para desenvolvimento e execução pelo checkout.

## Criar uma release

1. Garanta que o `main` esteja verde e que o `CHANGELOG.md` esteja atualizado.
2. Atualize a versão em todos os manifestos e confirme com
   `RELEASE_TAG=vMAJOR.MINOR.PATCH python tools/check_release_metadata.py`,
   que é o job `release-metadata` e falha em qualquer divergência entre
   `pyproject.toml`, `src/streamworks_hub.py`, `apps/hub/package.json`,
   `HubPanel.tsx`, `build.gradle.kts`, notas fastlane do `versionCode`,
   `PKGBUILD` e `.SRCINFO`. No GitHub Actions a tag vem do próprio ref.
3. Recompile o renderer com `streamworks desktop --rebuild` (ou
   `cd apps/hub && npm run build`) e confirme que a UI mostra a nova versão.
   O artefato de CI `hub-out` não atualiza a cópia local de `apps/hub/out/`.
   Sem recompilar, o Hub continua servindo a versão anterior.
4. Se mudou algo em `release.yml`, nos secrets ou na assinatura, rode o ensaio
   antes da tag: `gh workflow run release.yml --ref main` executa o CI, os
   pacotes, a assinatura Android e GPG e a autenticação no AUR sem publicar.
5. Verifique que não existe uma tag com a versão escolhida (`git tag --list
   vMAJOR.MINOR.PATCH` não deve imprimir nada). Tags falhas são imutáveis: a
   recuperação sempre usa o próximo patch, nunca uma regravação.
6. Crie uma tag assinada no formato `vMAJOR.MINOR.PATCH`, verifique a
   assinatura localmente e envie-a ao GitHub. A tag deve apontar exatamente
   para o commit da versão que passou no `main`.
7. Acompanhe o workflow; não repita a tag com conteúdo diferente. O job AUR
   é bloqueante: release verde com pacote público antigo não é aceitável.
8. Valide a release, as notas extraídas da seção da versão no `CHANGELOG.md`,
   checksums, assinaturas e instalação dos artefatos.
9. Confirme que o AUR publicou exatamente `MAJOR.MINOR.PATCH-1` e que o
   `PKGBUILD` baixa o AppImage e a assinatura da release imutável.

Exemplo:

```bash
git tag -s v1.16.0 -m "StreamWorks v1.16.0"
git verify-tag v1.16.0
git push origin v1.16.0
gh run watch --exit-status "$(gh run list --workflow release.yml --limit 1 --json databaseId --jq '.[0].databaseId')"

# Aceitação pós-publicação
gh release view v1.16.0
curl -fsSL 'https://aur.archlinux.org/rpc/v5/info/streamworks-bin' \
  | jq -e '.results[0].Version == "1.16.0-1"'
```

O job `publish-release` usa somente a seção `## [MAJOR.MINOR.PATCH]` do
changelog como notas. O arquivo completo continua anexado para histórico.
`SHA256SUMS` deve cobrir todos os pacotes e metadados; `SHA256SUMS.asc` e a
assinatura do AppImage devem validar com
`packaging/keys/streamworks-release-key.asc`. Se o job falhar depois de criar
a release, a reexecução só completa os assets que faltam (`gh release upload
--clobber`), nunca cria outra release para a mesma tag.

### Verificação das distribuições

A 1.26.0 tem manifesto GPG assinado e assinatura avulsa do AppImage.
O fluxo seguinte gera também um `.asc` por pacote, arquivo portátil, APK e AAB.
São assinaturas externas. Os arquivos locais não constituem um repositório
APT ou DNF. Use `tools/install_release.sh deb 1.29.0 --verify-only` no
checkout confiável para conferir um download antes de instalar. O script
aceita também `rpm`, `AppImage`, `apk` e `pacman`. No Arch, para a 1.26.0,
use `streamworks-bin` do AUR. ZIP e tar.xz são portáteis.

A chave de assinatura Android é autoassinada e precisa permanecer a mesma
nas atualizações. O aviso de certificado autoassinado ao assinar é esperado.
O job recria o ZIP do AAB sem diretórios nem permissões POSIX, pede à TSA da
Sectigo um carimbo sobre o resumo da assinatura, verifica com o alias do
keystore em modo estrito e valida a estrutura com o bundletool fixado por
SHA-256. A indisponibilidade da TSA bloqueia a publicação. O AAB é para
distribuição pela loja. Use o APK para instalar via ADB.

## Site público

O `site.yml` publica `site/dist` (Astro) em
<https://streamworks.bebitterbebetter.com.br>. O PR já passa pelo job `site`
do `ci.yml` (testes, `astro check`, build e conferência de links internos em
`dist/`); o workflow só repete o build no `main` e envia o resultado.

O deploy roda no ambiente `hostinger-site`, que precisa de:

| Tipo | Nome | Valor |
| --- | --- | --- |
| Secret | `HOSTINGER_SSH_KEY` | chave SSH privada de deploy |
| Secret | `HOSTINGER_KNOWN_HOSTS` | linha do `ssh-keyscan` do servidor |
| Variável | `HOSTINGER_HOST`, `HOSTINGER_PORT`, `HOSTINGER_USER` | acesso SSH |
| Variável | `HOSTINGER_SITE_PATH` | `/home/<usuário>/domains/<domínio>/public_html/streamworks` |
| Variável | `SITE_URL` | `https://streamworks.bebitterbebetter.com.br` |

A raiz remota precisa existir e conter o marcador vazio
`.streamworks-site-root`; sem ele o job recusa sincronizar. Cada deploy faz
backup em `~/backups/streamworks-site` (guarda 5), sincroniza com
`rsync --delete`, roda um smoke test e, se ele falhar, volta ao backup.

A Hostinger não responde a parte dos IPs dos runners. Em 24 e 26/12/2026 o SSH
expirou em todas as tentativas da mesma máquina, e a máquina seguinte conectou
de primeira. Por isso o deploy é uma matriz de quatro máquinas, uma depois da
outra: a que não alcança o servidor passa a vez, a primeira que conecta publica
e as seguintes não fazem nada. O workflow só reprova por rota se as quatro
falharem; qualquer outro erro reprova na hora.

O smoke test baixa também cada arquivo de `/_assets/` e `/fonts/` que a página
inicial cita. Depois dele, o job confere que `/streamworks` no domínio principal
e em `www` chega ao subdomínio. Esse redirecionamento depende também do `.htaccess` da
raiz do domínio, então a falha dele reprova o job sem desfazer o deploy.

## Secrets

Os secrets vivem no ambiente `release` do repositório (Settings →
Environments), que só libera tags `v*.*.*` e o `main` (para o ensaio). Nenhum
job de PR, nem de fork, chega a eles; `tests/test_ci_workflows.py` reprova um
job que cite um desses secrets fora do ambiente `release`.

| Job | Secrets | Uso |
| --- | --- | --- |
| `package-android` | `ANDROID_RELEASE_KEYSTORE_BASE64`, `STREAMWORKS_STORE_PASSWORD`, `STREAMWORKS_KEY_ALIAS`, `STREAMWORKS_KEY_PASSWORD` | APK/AAB assinados; as senhas chegam ao Gradle como `ORG_GRADLE_PROJECT_*`, fora da linha de comando |
| `release-manifest` | `RELEASE_GPG_PRIVATE_KEY_B64`, `RELEASE_GPG_PASSPHRASE` | assina `SHA256SUMS` e cada binário |
| `publish-aur` | `AUR_SSH_PRIVATE_KEY_B64`, `AUR_SSH_KNOWN_HOSTS` | push no AUR com verificação de host |

A publicação da release usa o `GITHUB_TOKEN` do próprio job (`contents:
write`); não há token pessoal. Os antigos `PUBLIC_RELEASE_TOKEN` (espelho) e
`RENOVATE_TOKEN` não têm equivalente: o espelho deixou de existir e o
Dependabot usa a identidade do GitHub.

Os valores foram portados do GitLab em 2026-11-30 sem passar em claro por
nenhuma máquina: um job temporário num branch protegido cifrou cada variável
com a chave pública do ambiente (sealed box libsodium, a mesma que a API do
GitHub exige) e só o texto cifrado saiu no log; o branch, o pipeline e a
proteção temporária foram apagados em seguida. Para trocar um valor:

```bash
gh secret set RELEASE_GPG_PASSPHRASE --env release --repo bernardopg/streamworks
base64 -w0 apps/android/streamworks-release.jks |
  gh secret set ANDROID_RELEASE_KEYSTORE_BASE64 --env release --repo bernardopg/streamworks
```

Chaves binárias são codificadas em base64 antes do cadastro.

## AUR

A publicação automática requer uma conta AUR, a chave SSH pública cadastrada
nela e a chave privada correspondente no secret `AUR_SSH_PRIVATE_KEY_B64`. O
host `aur.archlinux.org` é verificado por `AUR_SSH_KNOWN_HOSTS`; a verificação
de host nunca deve ser desativada.

A chave de assinatura é dedicada à release (fingerprint
`BAA02ADB0110F341143B612200142FAC7F3B52D9`, pública versionada em
`packaging/keys/streamworks-release-key.asc`). O `PKGBUILD` do AUR declara o
fingerprint em `validpgpkeys` e baixa o `.asc` de cada binário, então o `makepkg`
de qualquer usuário valida a assinatura automaticamente. O backup da chave
privada e da passphrase fica fora do repositório, em
`~/.streamworks-release-key/`.

O job de publicação:

1. executa somente em tags SemVer (no ensaio, só autentica e roda o `namcap`);
2. aguarda a release publicada, porque o `makepkg` baixa o AppImage dela;
3. atualiza versão, URLs e hashes em `PKGBUILD` (`tools/render_aur_package.py`);
4. regenera `.SRCINFO` com `makepkg --printsrcinfo`;
5. valida o pacote em container Arch limpo com `makepkg` e `namcap`;
6. recusa versões inferiores à já publicada;
7. envia apenas metadados, desktop, ícones e licença ao repositório AUR.

## Dependências

O Dependabot (`.github/dependabot.yml`) substitui o Renovate e herda as
regras dele: patch/minor de ferramentas de desenvolvimento Python e npm saem
agrupados; majors saem separados; Electron e electron-builder ficam num grupo
próprio; TypeScript 7 fica bloqueado até o
typescript-eslint aceitá-lo; os plugins Kotlin andam juntos. As imagens do CI
(`.github/ci-images`) e as do backend Docker (`deploy/docker`) também são
atualizadas, sempre com revisão manual. `cooldown` segura versões recém-
publicadas por 7 dias (14 para major), porque a maior parte dos pacotes
comprometidos em registries públicos é retirada nesse intervalo; atualização de
segurança não espera o cooldown.

Os alertas e atualizações de segurança do Dependabot, o secret scanning com
push protection e o relato privado de vulnerabilidades estão ligados no
repositório. A análise estática (CodeQL) cobre Python, TypeScript/JavaScript,
Kotlin e os próprios workflows; o Kotlin é compilado no próprio job, com o
compilador dentro do processo do Gradle e `--rerun-tasks`, porque compilação
vinda de cache não passa pelo extrator. O `dependency-graph.yml` envia ao
GitHub o grafo resolvido do Gradle a cada push no `main`, então dependência
transitiva do Android também gera alerta do Dependabot.

O `apps/hub/package.json` usa `overrides` aninhados para forçar
`minimatch@^11.0.25` dentro de `app-builder-lib` e `@electron/universal`
(GHSA-g3hv-75wg-m249 e GHSA-p9q2-3w37-w9wr; o electron-builder 26.18 ainda
declara `^10`/`^9`) e `tar@^8.2.2` em toda a árvore (GHSA-4fq2-59rh-c7cw, GHSA-h4px-73qx-fmc4 e
GHSA-q375-c72j-q2hj). As duas só entram no build do instalador e no ESLint. A API usada por eles (`minimatch()` e `Minimatch`) é
a mesma na 11, e o empacotamento foi validado com `electron-builder --linux
dir`. Remova a override quando o electron-builder depender da 11.

## Falhas e recuperação

Corrija a causa no código ou workflow e crie uma nova versão patch. Tags e
artefatos publicados são imutáveis; não substitua silenciosamente uma release.
Em caso de comprometimento de credenciais, troque o secret no ambiente
`release`, revogue a chave antiga, desabilite o workflow `Release` (`gh
workflow disable release.yml`) até a troca terminar e siga a
[Política de Segurança](../SECURITY.md).
