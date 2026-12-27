---
id: COV-05
title: "Control Room: contratos HTTP compartilhados com Hub e Android"
status: Done
assignee: bernardopg
parent: COV-00
priority: Medium
milestone: M2
sprint: S05
tags: [coverage, testing, contracts, control-room]
related_tasks: [COV-07, COV-09, COV-12]
last_updated: 2026-12-27
---
## Descrição

O Control Room está em 100%, mas o Hub (TypeScript) e o Android (Kotlin) têm
modelos próprios das mesmas respostas. Divergência de campo só aparece em
runtime. Criar exemplos JSON versionados por rota (catálogo, busca, status,
jobs, playback) validados pelos três lados.

## Passos de implementação

- [x] Gerar fixtures JSON a partir das respostas reais do servidor em teste (`tests/fixtures/contracts/`).
- [x] Teste Python que confere que o servidor ainda produz cada fixture (campos e tipos).
- [x] Teste Vitest que faz parse das fixtures com os tipos e normalizadores do Hub.
- [x] Teste JVM que faz parse das fixtures com o repositório do Android.
- [x] Rodar mutação nas rotas do Control Room e fortalecer as asserções onde mutantes sobrevivem.
- [x] Registrar todo defeito achado em [BUGS.md](BUGS.md), corrigir a causa e manter o teste que o reproduz.

## Critérios de aceite

- [x] Mudar um campo de resposta no servidor sem atualizar Hub ou Android reprova algum teste.
- [x] Todas as rotas consumidas pelos clientes têm fixture.
- [x] Cada defeito achado tem teste de regressão que falha sem a correção.

Em 2026-12-23, o cliente de testes passou a fechar a conexão HTTP mesmo
quando a resposta expira. O novo caso falhava antes da correção. Os 71
testes de contratos e país passaram com avisos tratados como erros.

## Notas

- 2026-12-26: 51 respostas reais do servidor em `tests/fixtures/contracts/`, conferidas em Python e lidas pelos clientes do Hub e do Android. Rota nova sem fixture nem exceção escrita reprova. Regenerar: `UPDATE_CONTRACTS=1 pytest tests/test_contract_clients.py`. Falta a mutação nas rotas do Control Room.

- 2026-12-27: mutação nas funções de resposta e de transcode do Control Room: 154 de 162 mutantes mortos (95,1%), com `tests/test_backend_mutation.py`. O alvo `control` roda no workflow semanal `mutation.yml`.

- 2026-12-27: o workflow `mutation.yml` no `main` repetiu a taxa: 154 de 162.
