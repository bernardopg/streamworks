@AGENTS.md

# StreamWorks — contexto para agentes

As regras canônicas (gates do CI, armadilhas, convenções e checklist de
conclusão) vivem em [`AGENTS.md`](AGENTS.md) e são importadas acima. Não
duplique conteúdo aqui: qualquer regra nova vai em `AGENTS.md` e vale para
Claude Code, Codex, Cursor, Copilot, Gemini, opencode, Qwen, Aider e afins.

## Arquitetura (resumo)

O entrypoint público é somente `streamworks`; wrappers `iptv-*` e as antigas
GUIs Tk foram removidos.

- `apps/hub/`: Electron, React e PWA. A mesma UI serve desktop e browser.
- `apps/android/`: cliente nativo Kotlin/Compose, independente do backend.
- `src/`: pipeline, CLI e `control_room_server.py`.
- `src/reporting/dashboard/`: template do relatório estático; não é outra UI.
- `config/`: fontes, filtros e perfis.
- `docs/architecture/overview.md`: mapa canônico do projeto.

## Backend

Está em contêineres Docker na máquina local.

## Comandos

```bash
streamworks                    # Hub desktop
streamworks web               # PWA na LAN
streamworks <comando>         # CLI operacional
streamworks doctor            # diagnóstico
streamworks install           # integração XDG no Linux
```

Validação proporcional (`AGENTS.md` traz a tabela completa de gates):

```bash
pytest tests -q --tb=short -W error -n auto --dist worksteal \
  --ignore=tests/test_benchmarks.py --cov=src --cov-branch --cov-fail-under=93
ruff check src tests tools
ruff format --check src tests tools
mypy src
cd apps/hub && npm run lint && npm run typecheck && npm run test:coverage && npm run build
cd apps/android && ./gradlew testDebugUnitTest lintDebug assembleDebug --no-daemon
shellcheck tools/ci/*.sh tools/docker/*.sh tools/*.sh
```

Use ShellCheck **0.12.x** local. O CI roda `koalaman/shellcheck-alpine:v0.12.0`
pinado por digest; com a 0.10 do apt do Debian um SC2015 passava local e
reprovava no pipeline (queimou a tag `v1.1.15`).

Preserve os fallbacks de playback descritos em
`docs/architecture/playback.md`. Não versione playlists, logs, builds,
keystores, bancos locais, tokens ou outputs de ferramentas.

## Aparelhos e simulador

Só ponteiros; as regras estão no `AGENTS.md`:

- App Android na caixa de TV, no Moto G7 ou em emulador: seção "Aparelhos
  Android de teste" e a skill `streamworks-android-devices`.
- PWA do Hub no Safari do iOS: seção "PWA do Hub no iOS" e o roteiro em
  `docs/platforms/web-ios.md`.

