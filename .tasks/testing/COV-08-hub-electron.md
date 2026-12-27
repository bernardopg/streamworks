---
id: COV-08
title: "Hub Electron (main e preload): de 24,3% para 80%"
status: Done
assignee: bernardopg
parent: COV-00
priority: High
milestone: M2
sprint: S07
tags: [coverage, testing, hub, electron]
related_tasks: [COV-12]
last_updated: 2026-12-27
---
## Descrição

`apps/hub/src/main/index.ts` (869 linhas, 513 branches) e
`src/preload/index.ts` não têm nenhum teste: concentram ciclo de vida do
backend, IPC, janelas, protocolo e política de segurança do processo
principal. Os módulos já extraídos (`backendLifecycle`, `liveRelay`,
`streamGate`, `securityPolicy` e outros) têm de 85% a 100%, mas o
`vitest.config.ts` do CI só inclui `src/renderer/` na cobertura.

Meta: 80% das linhas de main e preload.

## Passos de implementação

- [x] Extrair de `main/index.ts` módulos testáveis (registro de IPC, criação de janela, menu, protocolo, atualização) sem mudar comportamento.
- [x] Testar cada módulo com `electron` falso (`vi.mock`) conferindo handlers registrados, argumentos validados e erros devolvidos ao renderer.
- [x] Testar o `contextBridge` do preload: só a API declarada é exposta e cada chamada vira o IPC certo.
- [x] Incluir `src/main/**` e `src/preload/**` na cobertura do `vitest.config.ts` do CI com limites próprios.
- [x] Registrar todo defeito achado em [BUGS.md](BUGS.md), corrigir a causa e manter o teste que o reproduz.
- [x] Subir o piso do componente em `tools/coverage/floors.json` para 0,5 ponto abaixo da nova medição.

## Critérios de aceite

- [x] Main e preload com pelo menos 80% das linhas no `Coverage` do `main`. Run 51955994538, commit `320ad149bd81`: 89,8% (1.258/1.401).
- [x] O gate do PR (`npm run test:coverage`) mede main e preload, não só o renderer.
- [x] Todo canal IPC tem teste do caminho feliz e do argumento inválido.
- [x] O denominador medido não encolhe, salvo arquivo que deixa de ser código de produção (com motivo no PR).
- [x] Cada defeito achado tem teste de regressão que falha sem a correção.

## Notas

- 2026-12-26: `main/index.ts` virou só a ordem de partida; janela e bandeja
  (`desktop.ts`), IPC (`ipc.ts`), protocolo `iptv:` (`iptvProtocol.ts`), backend
  (`pythonBackend.ts`) e o que todos usam (`runtime.ts`) saíram para módulos
  próprios. Uma comparação linha a linha do arquivo antigo com a soma dos novos
  só mostrou os invólucros da extração e a correção do `BANDWIDTH`
  ([BUGS.md](BUGS.md)).
- Medição local: Electron em 89,8% das linhas (era 25,2%). Confirmado no `main` em 2026-12-26.
