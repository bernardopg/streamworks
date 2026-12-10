---
id: CAT-03
title: "Palavras-chave dos perfis e auditoria de classificação a cada run"
status: Done
assignee: bernardopg
parent: CAT-00
priority: Medium
milestone: M9
sprint: S01
tags: [catalog, classification, pipeline, audit]
related_tasks: [OPS-02]
last_updated: 2026-12-10
---
## Descrição

Os perfis de produção têm palavras-chave genéricas que puxam canais para a
prateleira errada: "cultura" no perfil de notícias e documentários levava
Animal Planet para Notícias, "bbc" pegava BBC History, e "vida" casava com o
grupo "VIDAA" de uma plataforma de TV. O índice já dá precedência ao gênero
específico do pipeline, mas o perfil continua errado, e
`tools/audit_channel_classification.py` só roda à mão.

## Passos de implementação

- [x] Auditoria no `post_publish.sh`, gravando o relatório em `data/reports/`:
      passo `classification-audit` (registrado no run-state como os outros),
      `tools/audit_channel_classification.py --index` sobre o índice único,
      saída em `data/reports/classification-audit.json`, que a publicação já
      leva ao host (arquivos soltos de `data/reports/`).
- [x] Achados novos da auditoria: `keyword_cross_category` (palavra-chave que
      casa mais de `--keyword-threshold`, padrão 5, cards de outra categoria)
      e `index_family_outside_genre` (família com gênero fora da prateleira).
- [x] Revisar os perfis de exemplo em `config/` e documentar a regra de
      palavra inteira e de família dona da palavra: `cultura`/`culture` saem
      de news-and-docs, `bbc` vira `bbc news`/`bbc world`, `vida` vira
      `rede vida`; regra em `docs/operations/catalog.md`.
- [x] Teste da auditoria com fixture sintética
      (`tests/test_audit_channel_classification.py`), e card "Classificação"
      na aba Operações (`classification` em `/api/operations/overview`).

## Critérios de aceite

- [x] Um run publicado grava o relatório de auditoria, e o Control Room mostra
      o total de achados. Run `48dc5477` (2026-12-10): o daily rodou na imagem
      `57c63c5`, anterior ao passo; o `post_publish.sh` do mesmo run rodou de
      novo na imagem `7085184` e gravou `classification-audit.json` (118.257
      cards, 46 achados `keyword_cross_category`, nenhuma família fora do
      gênero). A publicação o levou ao host, e
      `/api/operations/overview` mostra `classification.total = 46` para o
      run publicado.
- [x] Nenhum perfil de exemplo casa Animal Planet, BBC History ou um grupo
      "VIDAA" fora da prateleira certa:
      `test_example_profiles_keep_known_channels_on_the_right_shelf`, que
      reprova com os perfis antigos (Animal Planet no grupo "Cultura" ia para
      Notícias).
