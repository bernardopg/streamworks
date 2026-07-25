# StreamWorks — contexto para agentes

Leia `AGENTS.md` antes de executar comandos. O entrypoint público é somente
`streamworks`; wrappers `iptv-*` e as antigas GUIs Tk foram removidos.

## Arquitetura

- `apps/hub/`: Electron, React e PWA. A mesma UI serve desktop e browser.
- `apps/android/`: cliente nativo Kotlin/Compose, independente do backend.
- `src/`: pipeline, CLI e `control_room_server.py`.
- `src/reporting/dashboard/`: template do relatório estático; não é outra UI.
- `config/`: fontes, filtros e perfis.
- `docs/architecture/overview.md`: mapa canônico do projeto.

## Comandos

```bash
streamworks                    # Hub desktop
streamworks web               # PWA na LAN
streamworks <comando>         # CLI operacional
streamworks doctor            # diagnóstico
streamworks install           # integração XDG no Linux
```

Validação proporcional:

```bash
pytest tests/ -q
ruff check src tests tools
ruff format --check src tests tools
mypy src
cd apps/hub && npm run lint && npm run typecheck && npm run test:unit && npm run build
cd apps/android && ./gradlew testDebugUnitTest lintDebug assembleDebug --no-daemon
```

Preserve os fallbacks de playback descritos em
`docs/architecture/playback.md`. Não versione playlists, logs, builds,
keystores, bancos locais, tokens ou outputs de ferramentas.
