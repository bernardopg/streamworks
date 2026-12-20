---
id: AUD-43
title: "Revive automático desfaz fontes arquivadas pelo operador"
status: Done
assignee: bernardopg
parent: AUD-00
priority: High
milestone: M13
sprint: S00
tags: [audit, crítico, pipeline, fontes]
related_tasks: [AUD-41, AUD-44]
last_updated: 2026-12-19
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

- [x] `_iter_quarantined_lines` pula corpo comentado que começa com etiqueta `[...]`; `suggest_revival` nunca a sonda. Evidência: `OPERATOR_ARCHIVE_TAG_RE` e `include_operator_archived` em `src/iptv_pipeline.py`.
- [x] `apply_revival` recusa linha com etiqueta, mesmo vinda de outro chamador. Evidência: `[warn] revive recusado` e `allow_operator_archived` em `src/iptv_pipeline.py`; o cofre só libera as fontes reativadas.
- [x] `stream_vault_unretire` (decisão manual) reativa a linha e tira a etiqueta do nome. Evidência: casa pelo nome sem etiqueta e grava `(reativado <data>: manual)`.
- [x] Linha ativa cujo nome começa com `[` é recusada com `[warn]` no carregamento das fontes e reprovada por `tools/ci/check_sources.py`. Evidência: `load_specs` em `src/iptv_pipeline.py`; `archived_active_lines` e exit 1 antes de sondar em `tools/ci/check_sources.py`.
- [x] Convenção da etiqueta de arquivamento documentada em `docs/reference/configuration.md`. Evidência: seção "Quarentena, revive e arquivamento pelo operador".
- [x] `tools/ci/check_sources.py` trata linha comentada com etiqueta como arquivada: não sonda nem sugere reativar. Evidência: `parse_sources` pula a etiqueta; `test_main_ignores_operator_archived_line` em `tests/test_check_sources.py`.

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [x] Teste: revive com amostra viável não reativa linha `# [motivo data] ...` e reativa a quarentena comum ao lado. Evidência: `test_revive_skips_operator_archive_and_revives_plain_quarantine` em `tests/test_source_management.py`.
- [x] Teste: `apply_revival` com candidata etiquetada não muda o arquivo. Evidência: `test_apply_revival_refuses_operator_archived_candidate`.
- [x] Teste: `stream_vault_unretire` de fonte etiquetada grava a linha sem a etiqueta. Evidência: `test_unretire_operator_archive_writes_line_without_tag`.
- [x] Teste: linha ativa com etiqueta fica fora das fontes carregadas e reprova o `check_sources.py`. Evidência: `test_active_line_with_archive_tag_is_not_loaded`; `test_archived_active_lines_flags_only_active_tagged_names` e `test_main_fails_before_probing_when_active_line_has_archive_tag` em `tests/test_check_sources.py`. Os seis falham no código anterior.

### Verificação em produção

- [x] O source-health seguinte ao deploy não reativa nenhuma linha etiquetada (mensagem do Telegram e `config/sources.txt`). Evidência: source-health de 2026-12-18 (08:15–09:13, -03, rc=0) na imagem `8ad259e`, que contém `ea1df62`. Das 297 fontes sondadas, nenhuma tinha etiqueta. As 17 reativadas ("♻️ Revive: 17 fontes") vinham de quarentena comum. `config/sources.txt` ficou com 0 linhas ativas começando com `[`. As 135 etiquetadas seguem comentadas: 123 `# [br-only 2026-12-10]` e 12 de 2026-12-12. Nenhuma reativação de 2026-12-18 veio de linha etiquetada. Sem `[warn] revive recusado`, porque `suggest_revival` já pula a etiqueta antes de sondar.
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto. Lista no PR #140: `ruff check`, `ruff format --check`, `mypy src`, ShellCheck 0.12.0, `tasks_check`, `check_agent_instructions`, `check_release_metadata`, pytest 3.11 com cobertura (3.666 passed, TOTAL 99%), Hub `lint`/`typecheck`/`test:coverage` (652 passed)/`build`, Playwright (30 passed), site `npm test`/`build` e gitleaks sem vazamento.
- [x] Merge no `main` com o `CI ok` verde. PR #140, merge `ea1df62` em 2026-12-12; `CI ok` verde no PR e no `main`.

## Notas

- Achado na revisão dos runs e das mensagens do Telegram de 2026-12-11.
- Nomes e URLs das fontes afetadas ficam fora do repositório.
- 2026-12-12: código em produção desde `ea1df62` e `config/sources.txt` restaurado (0 linhas ativas etiquetadas). Fica `To Do` até o source-health de sexta 2026-12-18 comprovar que o revive não reativa linha etiquetada.
- 2026-12-19: conferida em produção no source-health de 2026-12-18; fechada. A mensagem do source-health sai por `notify_telegram.sh` e fica em `logs/telegram-sent.log`, não em `logs/telegram-messages.jsonl`.
