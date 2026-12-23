---
id: COV-05
title: "Control Room: contratos HTTP compartilhados com Hub e Android"
status: To Do
assignee: bernardopg
parent: COV-00
priority: Medium
milestone: M2
sprint: S05
tags: [coverage, testing, contracts, control-room]
related_tasks: [COV-07, COV-09, COV-12]
last_updated: 2026-12-23
---
## Descrição

O Control Room está em 100%, mas o Hub (TypeScript) e o Android (Kotlin) têm
modelos próprios das mesmas respostas. Divergência de campo só aparece em
runtime. Criar exemplos JSON versionados por rota (catálogo, busca, status,
jobs, playback) validados pelos três lados.

## Passos de implementação

- [ ] Gerar fixtures JSON a partir das respostas reais do servidor em teste (`tests/fixtures/contracts/`).
- [ ] Teste Python que confere que o servidor ainda produz cada fixture (campos e tipos).
- [ ] Teste Vitest que faz parse das fixtures com os tipos e normalizadores do Hub.
- [ ] Teste JVM que faz parse das fixtures com o repositório do Android.
- [ ] Rodar mutação nas rotas do Control Room e fortalecer as asserções onde mutantes sobrevivem.
- [ ] Registrar todo defeito achado em [BUGS.md](BUGS.md), corrigir a causa e manter o teste que o reproduz.

## Critérios de aceite

- [ ] Mudar um campo de resposta no servidor sem atualizar Hub ou Android reprova algum teste.
- [ ] Todas as rotas consumidas pelos clientes têm fixture.
- [ ] Cada defeito achado tem teste de regressão que falha sem a correção.

Em 2026-12-23, o cliente de testes passou a fechar a conexão HTTP mesmo
quando a resposta expira. O novo caso falhava antes da correção. Os 71
testes de contratos e país passaram com avisos tratados como erros.
