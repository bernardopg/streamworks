---
id: CFG-00
title: "Épico: configuração ao vivo, tipada e sem texto cru"
status: Done
assignee: bernardopg
priority: Medium
milestone: M6
sprint: S09
tags: [epic, config, hub, backend]
related_tasks: [CFG-01, CFG-07]
last_updated: 2026-12-30
---
## Descrição

Toda configuração do StreamWorks vira uma entrada de catálogo com tipo e
ajuda, editada numa UI agradável e aplicada na hora a pipelines, Control Room,
Telegram e Hub, sem recriar contêiner. A primeira entrega (fontes, filtros e
hosts como entidades, API `/api/config-items`, auditoria e melhorias na aba
Ajustes) já está no `main`.

## Passos de implementação

- [x] [CFG-01](CFG-01-env-inventory-catalog.md): Inventário das leituras de ambiente e catálogo único de configurações
- [x] [CFG-02](CFG-02-live-reload.md): Acessor comum e recarga ao vivo na Control Room, scheduler e Telegram
- [x] [CFG-03](CFG-03-secrets.md): Segredos fora de texto cru: definido/ausente, trocar e revogar
- [x] [CFG-04](CFG-04-list-entities.md): Listas como entidades: aliases de logo, EPGs e seeds de descoberta
- [x] [CFG-05](CFG-05-bulk-audit-ui.md): Ações em lote e tela do histórico de auditoria
- [x] [CFG-06](CFG-06-settings-tabs.md): Abas Pipeline, Player, Desktop e Aparelhos no padrão novo de formulário
- [x] [CFG-07](CFG-07-docs-e2e-demo.md): Documentação, E2E e demonstração da configuração ao vivo

## Critérios de aceite

- [x] Todas as filhas `Done`.
- [x] Mudar uma chave, fonte ou host pela UI vale no próximo request, comando do bot e run, sem deploy.
- [x] Nenhum segredo em API, log ou HTML.

## Notas

- 2026-12-30: fechada com o merge do PR #350, que leva o #347 e a última revisão dele.
- 2026-12-29, recarga: `tests/test_live_reload.py` sobe a Control Room, o bot (Telegram falso) e o `run_pipeline_remote.sh` em processos separados, muda uma chave, uma fonte e um host pela API e confere o próximo pedido, comando e run sem reiniciar nada. Quatro defeitos corrigidos, em [BUGS.md](../testing/BUGS.md): o timeout da 1ª passagem salvo derrubava o run, o VOD ignorava a interface, os avisos usavam o token antigo do bot e as capas das listas não viam a chave do TMDB.
- 2026-12-29, segredos: `tests/test_secret_sweep.py` põe um sentinela em cada credencial e varre as rotas GET da Control Room e do gateway, os erros das rotas de escrita, o log, o diagnóstico, os relatórios e a auditoria. Corrigidos: credencial da fonte nos relatórios, no catálogo e em `/api/stats`; token da playlist remota em `/api/config/gui_settings`; URL no histórico; e a URL da fonte no editor.
- 2026-12-30, revisão do PR #347: a API, os relatórios e o catálogo usam uma forma pública única da URL (`src/public_url.py`). A única credencial que sai pela API é a declarada em `/api/playlists`; o endereço de stream que o player abre também leva a da conta, como a documentação das listas e do portal Stalker registra. Credencial no caminho da URL da fonte não é reconhecível e continua visível.
- 2026-12-30, segunda revisão do PR #347: a forma pública passou a cobrir consulta sem barra, `;`, fragmento, opções de player, texto livre e endereço sem esquema. A gravação de `config/` usa uma trava entre processos, comum a todos os escritores (`tests/test_runtime_config.py`), e a operação para a máquina dos jobs é anotada dentro dela. O "Desfazer" vale só para a última alteração do item. `.bak` e auditoria são 0600. A varredura confere essas permissões e exige cenário declarado para toda rota GET.
