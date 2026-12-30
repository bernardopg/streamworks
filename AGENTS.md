# StreamWorks — instruções para agentes

Este arquivo é a **fonte única** de regras para qualquer agente de código
(Claude Code, Codex, Cursor, Copilot, Gemini, opencode, Qwen, Aider, Antigravity
e afins). `CLAUDE.md`, `GEMINI.md` e `.github/copilot-instructions.md` são
ponteiros finos para cá — edite só este arquivo e rode
`python tools/check_agent_instructions.py` para validar a sincronia.

<!-- headroom:memory-instructions -->

## Memória

Use the `headroom_memory` MCP server for persistent cross-session knowledge.

**Before** answering questions about prior decisions, conventions, project context,
architecture, user preferences, org info, codenames, debugging history, or anything
from past sessions — call `memory_search` first.

**After** making durable decisions, discovering conventions, or learning important
facts — call `memory_save` to persist them for future sessions.

Memory is your first source of truth for anything not visible in the current conversation.

## Ambiente operacional atual

Desde 2026-12-05 a operação tem dois papéis:

- **Cálculo (esta máquina de desenvolvimento, 12 threads e 38 GB):** o pipeline
  roda em Docker com `deploy/docker/compose.yml` + `compose.laptop.yml`,
  disparado por timers do systemd do usuário (`deploy/systemd/laptop/`, que
  chamam `tools/ci/laptop_job.sh`). Dados, playlists, logs e config mutável
  ficam em `/mnt/devcache/streamworks/` (`STREAMWORKS_*_DIR` no
  `deploy/docker/.env`, que não é versionado). O daily é só linear
  (`IPTV_DAILY_VOD=0`); o VOD roda no job semanal.
- **Publicação (homelab `arch-legacy`, Phenom II X2, 11 GB):** control-room,
  gateway e unbound, com o checkout `~/iptv` e o `compose.override.yml` de lá.
  scheduler e pipeline-runner ficam no profile `pipeline-host` e não sobem.
  O homelab recebe os snapshots por `tools/ci/publish_to_host.sh`; tokens de
  aparelho e preferências do Hub são dele.

O homelab rodou o pipeline de 2026-11-23 a 2026-12-05. Ele não aguentou: o
daily levava de 3h30 a 6h e caiu por OOM com 3,95 M entradas. O droplet é
histórico. Antes de analisar runs ou testar fontes, confira os containers e os
bind mounts efetivos com `docker inspect` na máquina certa. Não trate `config/`
do repositório como configuração efetiva. Testes de rede e reprodução devem usar
o egress da máquina de cálculo.

Os jobs leem `.env` < `environment:` do compose (inclusive o override) < ajustes
da UI; ajuste de capacidade do host vai no override, não no `.env`
(`docs/operations/docker-local.md`, "Precedência da configuração nos jobs").

## O que o CI exige (gate de merge)

O CI é o **GitHub Actions** hospedado (`.github/workflows/`, detalhes em
`docs/ci-cd-release.md`); o GitLab e o runner local foram aposentados em
2026-11-30. Não rode CI na máquina local nem reintroduza runner próprio: os
comandos abaixo são a reprodução local dos gates, não um substituto do check
`CI ok` do PR.

O pipeline só passa com os comandos abaixo, e nenhum é opcional.

**Ciclo recomendado:** na máquina, rode só os testes do que mudou
(`pytest tests/test_<módulo>.py -q -W error`) e, no fim, uma vez, `ruff`, `mypy`
e os testes dos módulos tocados. A suíte completa e o piso de cobertura ficam
com o CI do PR, que roda as duas versões do Python em paralelo. O trabalho só
termina com o `CI ok` verde. Rode a suíte completa na máquina quando a mudança
for transversal (`tests/conftest.py`, dependências) ou não houver PR.

```bash
pytest tests -q --tb=short -W error -n auto --dist worksteal \
  --ignore=tests/test_benchmarks.py --cov=src --cov-branch --cov-fail-under=93
ruff check src tests tools integrations
ruff format --check src tests tools integrations
mypy src
yamllint .github
docker run --rm -v "$PWD:/repo" -w /repo "$(tools/ci/ci_image.sh actionlint)"
docker run --rm -v "$PWD:/repo:ro" -w /repo -e GH_TOKEN "$(tools/ci/ci_image.sh zizmor)" .
docker run --rm -v "$PWD:/repo:ro" -w /repo "$(tools/ci/ci_image.sh gitleaks)" \
  git . --config .gitleaks.toml --log-opts=origin/main..HEAD --redact
python tools/check_release_metadata.py
python tools/check_android_release_config.py
shellcheck tools/ci/*.sh tools/docker/*.sh tools/*.sh
cd apps/hub && npm run lint && npm run typecheck && npm run test:coverage && npm run build
cd apps/android && ./gradlew testDebugUnitTest lintDebug assembleDebug --no-daemon
```

`pytest` (gate de cobertura) roda na imagem **3.11**; `pytest-versions` reexecuta
a suíte na **3.15**. Vale o piso: não use sintaxe ou tipagem indisponível em 3.11.

`-n auto` é do `pytest-xdist`, instalado uma vez no `.venv` com
`python -m pip install --require-hashes --no-deps -r .github/ci-tools/requirements-xdist.txt`.
Cada processo pega testes de qualquer arquivo, em qualquer ordem: teste novo não
usa porta fixa, arquivo fora de `tmp_path` nem global de módulo sem `monkeypatch`,
e o valor de `parametrize` não pode mudar entre execuções (hora, `set`, sorteio).
Servidor HTTP de teste usa `serve_forever` com `args=(0.01,)`: com o intervalo
padrão, cada `shutdown()` espera até 0,5 s.

## Armadilhas que já reprovaram o pipeline

1. **`ruff format` roda no CI e não perdoa nada.** `ruff check` (lint) não vê
   formatação. Toda edição em `src/`, `tests/` ou `tools/` termina com
   `ruff format src tests tools`. Nunca tente "já deixar formatado" à mão:
   linha com 89+ colunas, coleção literal longa e `assert` comprido são fontes
   recorrentes de reprovação.
2. **A cobertura é um gate de 93% sobre `src/` inteiro, com branch coverage.**
   Código novo em `src/` sem teste derruba o total. Ao adicionar módulo, rotas,
   branches de erro ou `if/else`, adicione testes no mesmo commit — não confie em
   "a suíte passou": `1841 passed` convive com `Coverage failure`.
3. **Sempre olhe o exit code.** `pytest` retorna 1 só por cobertura; o resumo
   verde no fim da saída não significa que o gate passou.
4. **ShellCheck local precisa ser 0.12.x (mesma versão do CI).** A 0.10 do apt do
   Debian deixa passar SC2015 que o runner reprova (queimou a tag `v1.1.15`).
5. **`-W error` transforma warning em falha** (`DeprecationWarning`,
   `ResourceWarning`, ...). Não silencie; corrija.
6. **Nada de artefato gerado versionado** (`apps/hub/out/`, `graphify-out/`,
   `*.tsbuildinfo`, `ruvector.db`, playlists, logs, bancos, keystores, tokens).
   `tests/test_repo_hygiene.py` cobre isso.
7. **`yamllint` com `line-length max: 120`** e `truthy` restrito a
   `true`/`false` (a chave `on:` dos workflows é liberada) — cuidado ao editar
   `.github/`. `actionlint` também roda o ShellCheck sobre cada `run:`.
8. **Actions pinadas por SHA** (`uses: owner/action@<sha40> # vX.Y.Z`) e
   imagens de ferramenta só em `.github/ci-images/Dockerfile`, lidas com
   `tools/ci/ci_image.sh`. `tests/test_ci_workflows.py` reprova tag solta,
   secret de release fora do ambiente `release`, job fora do `ci-ok` (a exceção
   é `CI_OK_EXCEPTIONS`, no próprio teste) e
   `actions/checkout` sem `persist-credentials: false`; o zizmor reprova
   injeção de template e `cooldown` do Dependabot abaixo de 7 dias.
9. **Dependências de produção só com hash.** `requirements-runtime.txt`,
   `deploy/docker/requirements-*.txt` e `.github/ci-tools/*.txt` são o
   fechamento transitivo com `--hash=sha256:` e instalam com
   `--require-hashes`. Nunca adicione uma linha sem hash nem rode
   `pip install --upgrade` nesses caminhos: pacote novo ou versão nova exige
   regenerar o arquivo com `uv pip compile --generate-hashes` (comando no
   cabeçalho). O job `docker-deps` reproduz a instalação da imagem.
10. **Segredo nunca entra em commit.** O job `secrets` (TruffleHog por commit,
    Gitleaks na árvore) e o hook `gitleaks` do pre-commit reprovam credencial.
    Exceção nova em `.gitleaks.toml` só com caminho **e** padrão de linha, e
    com o motivo escrito; nunca libere um diretório inteiro.

## Quando cada gate é obrigatório

| Mudança                                  | Gates obrigatórios                                                      |
| ---------------------------------------- | ----------------------------------------------------------------------- |
| `src/`, `tests/`, `tools/*.py`, `integrations/` | `ruff check`, `ruff format --check`, `mypy src`, `pytest` com cobertura |
| `tools/**/*.sh`                          | `shellcheck` (0.12.x)                                                   |
| `apps/hub/**`                            | `npm run lint`, `typecheck`, `test:coverage`, `build`                   |
| `.github/**`, `*.yml`                    | `yamllint`, `actionlint`, `zizmor`, `pytest tests/test_ci_workflows.py` |
| `requirements-*.txt`, `deploy/docker/`   | hashes regenerados, `pip install --require-hashes` (job `docker-deps`)  |
| `pyproject.toml`, `CHANGELOG.md`, versão | `tools/check_release_metadata.py`                                       |
| `apps/tizen/**`, `tools/tizen_device.sh`, gateway do Tizen | Build do Hub, Chromium do Playwright e `tools/tizen_device.sh test` com FFmpeg, zip/unzip e Caddy ou Docker |
| `apps/android/**`                        | `./gradlew testDebugUnitTest lintDebug assembleDebug --no-daemon`       |
| `site/**`, `docs/**`, `README.md`        | `cd site && bun install && npm test && npm run build`                   |
| `config/*.txt`                           | `python tools/ci/check_sources.py` (quando aplicável)                   |
| `.tasks/**`                              | `python tools/tasks_check.py check` (rode `sync` antes)                 |
| `tools/coverage/**`, `coverage.yml`      | `shellcheck`, `ruff`, o coletor alterado e `coverage_ratchet.py` local  |

## Cobertura de testes

O estado real da cobertura de **todos** os componentes (pipeline, Control
Room, `tools/`, Hub React, Electron main/preload, Android, relatório estático)
está em [`COVERAGE.md`](COVERAGE.md). O gate do PR continua sendo o
`--cov-fail-under=93` sobre `src/` e os limites do `apps/hub/vitest.config.ts`;
o workflow `.github/workflows/coverage.yml` mede tudo toda noite no `main`,
publica relatório e badges e confere os pisos.

Qualquer agente, de qualquer provider, que for medir ou aumentar cobertura,
trabalhar numa tarefa `COV-*` ou investigar defeito achado por teste segue a
skill [`.agents/skills/streamworks-test-coverage/SKILL.md`](.agents/skills/streamworks-test-coverage/SKILL.md)
(também em `.claude/skills/`). Regras que valem mesmo sem abrir a skill:

- Meça com os coletores de `tools/coverage/` (`coverage_python.sh`,
  `coverage_hub.sh`, `coverage_android.sh`, `coverage_report.py`), no SHA que
  você cita. Relatório focado diagnostica; só o completo prova meta.
- Teste afirma efeito observável (retorno, arquivo, SQLite, HTTP, evento,
  texto visível, exit code). Executar a linha sem conferir nada não conta.
- Pisos de `tools/coverage/floors.json` sobem no PR que aumenta a cobertura
  (0,5 ponto abaixo do medido no CI). Descer piso, excluir arquivo de
  produção ou reduzir denominador exige `lowered_reason` no `floors.json`; o
  job "Cobertura das linhas alteradas" do PR reprova sem ele.
- Linha de produção nova ou alterada precisa de pelo menos 80% de cobertura
  nos componentes de `changed_production_lines.components`; o mesmo job
  confere o diff do PR (`coverage_ratchet.py check --diff-base`).
- Defeito achado por teste vai para [`.tasks/testing/BUGS.md`](.tasks/testing/BUGS.md),
  para a tarefa dona e para a memória Headroom, com teste de regressão que
  falha sem a correção.
- Fontes, EPG e streams de teste são sintéticos; nada de backend de produção,
  credencial, URL de fonte ou dado do homelab em teste, log copiado ou
  registro versionado.

## Aparelhos Android de teste

Qualquer agente que for instalar, abrir, navegar, capturar, medir ou depurar o
app Android segue a skill
[`.agents/skills/streamworks-android-devices/SKILL.md`](.agents/skills/streamworks-android-devices/SKILL.md)
(também em `.claude/skills/`). Regras que valem mesmo sem abrir a skill:

- **Celular de teste: Moto G7. TV de teste: caixa MXQ Pro 4K 5G** (Android
  7.1.2, 1 GB). Seriais e endereços ficam fora do Git, em
  `~/.config/streamworks/android-devices.env` (modelo em
  `tools/android_devices.env.example`).
- **Ordem de conexão: ADB por USB → ADB pela rede → emulador.**
  `tools/android_device.sh resolve phone|tv` aplica a ordem.
- **Um emulador por vez** (celular *ou* TV, de qualquer projeto): a máquina
  não aguenta os dois com builds e testes. Compile antes de ligar o
  emulador e desligue ao terminar (`tools/android_device.sh emulator down`).
- **Na caixa MXQ, só teclas.** Toque injetado (`input tap`/`swipe`,
  `agent-device press @ref`/coordenadas, `fill`, `scroll`) derruba o
  `system_server` da ROM; use `agent-device tv-remote press` ou
  `tools/android_device.sh keys`.
- **O Moto G7 é pessoal:** só `install -r`; nunca desinstalar, `pm clear` ou
  `connectedDebugAndroidTest` (o teardown apaga os dados do app).
- Tarefa do app Android segue o fluxo de
  [`docs/platforms/android-delivery.md`](docs/platforms/android-delivery.md):
  uma por vez, um dono por aparelho (`tools/android_device.sh lock <alvo> --
  <comando>`; quem recebe a recusa com exit 4 espera e não mata o dono),
  revisão e QA por agentes que não escreveram o código, e medição
  antes/depois (`tools/android_bench.sh`) registrada em
  [`docs/platforms/android-benchmarks.md`](docs/platforms/android-benchmarks.md).
- No T3 Code, abra o aparelho no painel (`device_open`, `hostId: "local"`,
  `deviceId` = serial) para o dono acompanhar a tela, e feche ao terminar.
  Desempenho e memória só valem em aparelho físico, build release, com o
  painel fechado.

## PWA do Hub no iOS

Mudança no Hub que afeta o toque, o teclado virtual, o player em pé ou o
Safari é conferida no simulador de iOS antes do PR. O roteiro completo está
em [`docs/platforms/web-ios.md`](docs/platforms/web-ios.md), "Conferir no
simulador de iOS". Regras que valem mesmo sem abri-lo:

- **Nunca aponte o simulador para a produção.** Abrir um canal ou marcar um
  favorito grava nas preferências reais do dono. Use um backend local, com
  cópia dos dados, e apague a cópia ao terminar.
- A PWA fica em `/app/` (a raiz do servidor é o relatório do pipeline) e as
  telas têm rota por hash (`/app/#/live`, `#/cinema`).
- O simulador prova layout, foco, teclado e fluxo. Codec, bateria e gesto
  real continuam sendo do iPhone e do iPad físicos, e o critério deles nas
  tarefas não fecha com o simulador.
- Defeito visto só no simulador com dois toques em menos de um segundo não
  vale como defeito do app: o segundo toque se perde lá.

## Tarefas (`.tasks/`)

O planejamento versionado vive em [`.tasks/`](.tasks/PLANNING.md): Scrumban
solo, sprints de duas semanas, WIP de 2 tarefas `In Progress` por sprint e
hierarquia roadmap → milestone → épico → tarefa.

- Entrada: [`.tasks/PLANNING.md`](.tasks/PLANNING.md) (método, Definition of
  Ready/Done, rituais), [`.tasks/ROADMAP.md`](.tasks/ROADMAP.md) e o sprint
  atual em `.tasks/sprints/`.
- Tarefa é `.tasks/<área>/<ID>-<slug>.md` com front matter validado por
  `.tasks/task.schema.json` e seções Descrição, Passos de implementação,
  Critérios de aceite e Notas. O plano de testes está em
  `.tasks/testing/` (épico `COV-00`).
- Ao trabalhar numa tarefa: marque os checklists com evidência, ajuste
  `status` e `last_updated`, rode `python tools/tasks_check.py sync` e depois
  `check`. Os quadros entre `<!-- board:begin -->` são gerados; não os edite
  à mão. O CI reprova quadro desatualizado.
- `Done` só depois do merge no `main` com o `CI ok` verde.
- O repositório é público: o backlog operacional (homelab, deploy, fontes
  reais) continua no `TODO.md` local, que não é versionado.

## Convenções do repositório

- Entrypoint público é só `streamworks`; wrappers `iptv-*` e GUIs Tk foram
  removidos. Não reintroduza.
- `apps/hub/`: Electron + React + PWA (mesma UI para desktop e browser).
  Package manager é **Bun** (`bun.lock`; instale com `bun install`), mas os
  scripts rodam em Node (`npm run ...`) — os testes com Vitest falharam sob
  Bun; o build experimental passou, mas não migramos o runtime das ferramentas.
  Não reintroduza `package-lock.json`.
- `apps/tizen/`: Samsung TV, widget e módulo TizenBrew. Siga
  [o guia](docs/platforms/samsung-tizen.md). O teste usa mídia sintética e
  substitutos para SDB e AVPlay. Só conecte a aparelhos com autorização.
  Mantenha certificados, DUID, tokens e o widget assinado fora do Git e do CI.
- `apps/android/`: cliente nativo Kotlin/Compose, independente do backend.
- `src/`: pipeline, CLI e `control_room_server.py`.
- `site/`: site público em Astro (streamworks.bebitterbebetter.com.br). Lê os
  documentos do repositório no build; não copie Markdown para dentro dele.
- `docs/architecture/overview.md`: mapa canônico do projeto.
- Comentários e docs em pt-BR; preserve o _porquê_ das decisões já registradas.
- Preserve os fallbacks de playback de `docs/architecture/playback.md`.
- Conventional Commits (`feat(vod): ...`, `fix(hub): ...`), corpo explicando o
  _porquê_ e a validação rodada.
- Não invente stacks: Python stdlib + `aiohttp` + `rich`/`rich-argparse` no
  backend; React/Tailwind/Vitest no Hub; Kotlin/Compose no Android.
- Artefatos git-ignored: nunca `git add -f` em `data/`, `logs/`, `playlists/`,
  `build/`, `.venv/`.

## Antes de declarar concluído

1. Rode os gates da tabela para o que você tocou (ou diga explicitamente que não
   rodou e por quê). A suíte completa pode ficar com o CI do PR.
2. Se adicionou código em `src/`, confirme `TOTAL ... 93%` ou mais na saída da
   cobertura, na máquina ou no job `pytest` do PR.
3. Se mexeu em `apps/hub`, rode os quatro gates do Hub. No CI, `build-hub`
   alimenta os E2E e roda em paralelo a `eslint`, `typescript` e `vitest`.
4. Se a mudança fecha passo ou critério de uma tarefa de `.tasks/`, atualize a
   tarefa e rode `python tools/tasks_check.py sync && python tools/tasks_check.py check`.
5. No resumo final, liste os comandos executados e o resultado. Não declare
   sucesso sem ter visto o exit code 0.

## Endereço do site na Hostinger

Em 20/12/2026, o HTML de `bebitterbebetter.com.br/streamworks/` carregava,
mas os arquivos de `/_assets/` retornavam 404 no domínio principal.
Mantenha o 301 em `site/public/.htaccess` e na raiz do BeBitter. A Hostinger
pode aplicar as regras da subpasta em lugar das regras do diretório pai.

Redirecione apenas GET e HEAD do domínio principal e de `www` para
`https://streamworks.bebitterbebetter.com.br/`, retirando o prefixo da
pasta e preservando o caminho codificado e a consulta. Mantenha os atalhos
de download e da chave de release no subdomínio. Após o build, compare
`site/dist/.htaccess` com a fonte. Em produção, teste as duas formas da
URL com e sem barra, uma rota com parâmetros e os assets do Astro.
