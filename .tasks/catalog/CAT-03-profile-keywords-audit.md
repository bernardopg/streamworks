---
id: CAT-03
title: "Palavras-chave dos perfis e auditoria de classificação a cada run"
status: To Do
assignee: bernardopg
parent: CAT-00
priority: Medium
milestone: M9
sprint: S03
tags: [catalog, classification, pipeline, audit]
related_tasks: [OPS-02]
last_updated: 2026-12-09
---
## Descrição

Os perfis de produção têm palavras-chave genéricas que puxam canais para a
prateleira errada: "cultura" no perfil de notícias e documentários levava
Animal Planet para Notícias, "bbc" pegava BBC History, e "vida" casava com o
grupo "VIDAA" de uma plataforma de TV. O índice já dá precedência ao gênero
específico do pipeline, mas o perfil continua errado, e
`tools/audit_channel_classification.py` só roda à mão.

## Passos de implementação

- [ ] Auditoria no `post_publish.sh`, gravando o relatório em `data/reports/`.
- [ ] Achados novos da auditoria: palavra-chave que casa mais de N canais de
      outra categoria da referência, e famílias fora da prateleira.
- [ ] Revisar os perfis de exemplo em `config/` e documentar a regra de
      palavra inteira e de família dona da palavra.
- [ ] Teste da auditoria com fixture sintética.

## Critérios de aceite

- [ ] Um run publicado grava o relatório de auditoria, e o Control Room mostra
      o total de achados.
- [ ] Nenhum perfil de exemplo casa Animal Planet, BBC History ou um grupo
      "VIDAA" fora da prateleira certa.
