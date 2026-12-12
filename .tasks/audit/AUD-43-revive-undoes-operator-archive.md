---
id: AUD-43
title: "Revive automático desfaz fontes arquivadas pelo operador"
status: To Do
assignee: bernardopg
parent: AUD-00
priority: High
milestone: M13
sprint: S00
tags: [audit, crítico, pipeline, fontes]
related_tasks: [AUD-41, AUD-44]
last_updated: 2026-12-12
---
## Descrição

**Nível: Crítico.** O `source_health_remote.sh` de 2026-12-11 (11h47, -03) reativou 92 das 123 fontes estrangeiras que o operador arquivou em 2026-12-10, e a mensagem do Telegram disse "♻️ Revive: 93 fontes".

O arquivamento comentou cada linha com uma etiqueta de decisão: `# [br-only 2026-12-10] <linha original>`. O revive (`suggest_revival` e `apply_revival` em `src/iptv_pipeline.py`) trata toda linha comentada com URL como fonte em quarentena. Ele sondou a amostra, achou streams vivos e tirou só o `#`.

### Evidência

Medição de 2026-12-11 no `config/sources.txt` da máquina de cálculo. [M] é medido e [I] é inferido.

- 92 linhas ativas começavam com `[br-only 2026-12-10] ` e terminavam em `(reativado 2026-12-11: amostra N/M ok)`. As outras 31 seguiam comentadas [M].
- `parse_source_line` aceita a linha e o nome da fonte vira `[br-only 2026-12-10] <nome>`, com a etiqueta dentro [M].
- O daily de 2026-12-12 buscaria essas 92 fontes de novo e desfaria a decisão do AUD-41 [I].
- Contorno aplicado em 2026-12-11 (~23h): as 92 linhas voltaram ao arquivamento a partir do backup anterior ao arquivamento, com cópia de segurança do estado reativado. O pipeline lê 172 fontes ativas, nenhuma com etiqueta no nome [M].

### Impacto

Uma decisão do operador é desfeita sem aviso, e os nomes das fontes reativadas ficam inválidos em relatórios, ranking e cofre.

### Abordagem correta

Revive só considera linhas em quarentena automática. Linha com etiqueta de decisão (`[motivo data]` no começo do corpo comentado) é do operador e só volta com `stream-vault-unretire`, que tira a etiqueta. Linha ativa com etiqueta é erro de configuração e é recusada com aviso.

## Passos de implementação

- [ ] `_iter_quarantined_lines` pula corpo comentado que começa com etiqueta `[...]`; `suggest_revival` nunca a sonda.
- [ ] `apply_revival` recusa linha com etiqueta, mesmo vinda de outro chamador.
- [ ] `stream_vault_unretire` (decisão manual) reativa a linha e tira a etiqueta do nome.
- [ ] Linha ativa cujo nome começa com `[` é recusada com `[warn]` no carregamento das fontes e reprovada por `tools/ci/check_sources.py`.
- [ ] Convenção da etiqueta de arquivamento documentada em `docs/reference/configuration.md`.

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [ ] Teste: revive com amostra viável não reativa linha `# [motivo data] ...` e reativa a quarentena comum ao lado.
- [ ] Teste: `apply_revival` com candidata etiquetada não muda o arquivo.
- [ ] Teste: `stream_vault_unretire` de fonte etiquetada grava a linha sem a etiqueta.
- [ ] Teste: linha ativa com etiqueta fica fora das fontes carregadas e reprova o `check_sources.py`.

### Verificação em produção

- [ ] O source-health seguinte ao deploy não reativa nenhuma linha etiquetada (mensagem do Telegram e `config/sources.txt`).
- [ ] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [ ] Merge no `main` com o `CI ok` verde.

## Notas

- Achado na revisão dos runs e das mensagens do Telegram de 2026-12-11.
- Nomes e URLs das fontes afetadas ficam fora do repositório.
