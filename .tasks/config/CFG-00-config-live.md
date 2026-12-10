---
id: CFG-00
title: "Épico: configuração ao vivo, tipada e sem texto cru"
status: In Progress
assignee: bernardopg
priority: Medium
milestone: M6
sprint: S09
tags: [epic, config, hub, backend]
related_tasks: [CFG-01, CFG-07]
last_updated: 2026-12-09
---
## Descrição

Toda configuração do StreamWorks vira uma entrada de catálogo com tipo e
ajuda, editada numa UI agradável e aplicada na hora a pipelines, Control Room,
Telegram e Hub, sem recriar contêiner. A primeira entrega (fontes, filtros e
hosts como entidades, API `/api/config-items`, auditoria e melhorias na aba
Ajustes) já está no `main`.

## Passos de implementação

- [ ] [CFG-01](CFG-01-env-inventory-catalog.md): Inventário das leituras de ambiente e catálogo único de configurações
- [ ] [CFG-02](CFG-02-live-reload.md): Acessor comum e recarga ao vivo na Control Room, scheduler e Telegram
- [ ] [CFG-03](CFG-03-secrets.md): Segredos fora de texto cru: definido/ausente, trocar e revogar
- [ ] [CFG-04](CFG-04-list-entities.md): Listas como entidades: aliases de logo, EPGs e seeds de descoberta
- [ ] [CFG-05](CFG-05-bulk-audit-ui.md): Ações em lote e tela do histórico de auditoria
- [ ] [CFG-06](CFG-06-settings-tabs.md): Abas Pipeline, Player, Desktop e Aparelhos no padrão novo de formulário
- [ ] [CFG-07](CFG-07-docs-e2e-demo.md): Documentação, E2E e demonstração da configuração ao vivo

## Critérios de aceite

- [ ] Todas as filhas `Done`.
- [ ] Mudar uma chave, fonte ou host pela UI vale no próximo request, comando do bot e run, sem deploy.
- [ ] Nenhum segredo em API, log ou HTML.
