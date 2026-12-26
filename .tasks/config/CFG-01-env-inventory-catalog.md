---
id: CFG-01
title: "Inventário das leituras de ambiente e catálogo único de configurações"
status: To Do
assignee: bernardopg
parent: CFG-00
priority: High
milestone: M6
sprint: S09
tags: [config, backend]
related_tasks: [CFG-02]
last_updated: 2026-12-26
---
## Descrição

`src/runtime_settings.py` cataloga 29 chaves, mas o código lê cerca de 181
variáveis `IPTV_*`/`STREAMWORKS_*`/`TELEGRAM_*` direto de `os.environ`. Cada
ajuste real precisa de uma entrada no catálogo com tipo, padrão, limites,
grupo, rótulo, ajuda, consumidores e modo de aplicação.

## Passos de implementação

- [x] Inventário automático (AST) das leituras de ambiente em `src/`, com teste que falha quando surge leitura nova fora do catálogo ou da lista de exceções.
- [x] Catálogo com tipo, padrão, limites, escolhas, grupo, rótulo, ajuda, placeholder, consumidores e modo (imediato, próximo run, reinício).
- [x] Exceções (caminho interno, constante de teste) com motivo escrito.

## Critérios de aceite

- [x] Toda leitura de ambiente em `src/` está no catálogo ou na lista de exceções com motivo.
- [ ] Cobertura de `src/` ≥ 93%.

## Notas

- 2026-12-26: `tests/test_runtime_inventory.py` percorre a AST de `src/`: 345 leituras de 291 chaves, 21 no catálogo e 270 em exceções agrupadas por motivo. O catálogo tem 33 ajustes, porque alguns são lidos só pelos scripts dos jobs. Chave nova sem decisão reprova o teste.
