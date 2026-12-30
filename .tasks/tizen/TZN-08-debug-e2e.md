---
id: TZN-08
title: "Diagnóstico e regressões de controle e reprodução"
status: To Do
assignee: bernardopg
parent: TZN-00
priority: Medium
milestone: M12
sprint: S14
tags: [tizen, tv]
related_tasks: [TZN-05, TZN-06]
last_updated: 2026-12-30
---
## Descrição

Reproduzir erros da TV com entradas sintéticas e comparar o resultado com a sessão de aparelho.

## Passos de implementação

- [x] Criar diagnóstico local com eventos sem URL ou segredo.
- [x] Rodar Playwright com catálogo local, relay HLS, MP4, controle e ciclo de vida.
- [x] Conferir callback atrasado do AVPlay e um único decodificador por vez.
- [x] Testar o instalador sem alcançar a rede e registrar os comandos de Inspector e dlog.
- [ ] Comparar os eventos com o primeiro quadro e som no firmware real.

## Critérios de aceite

- [x] Nove testes locais passam com o gateway e o Control Room isolados.
- [ ] Job da matriz no GitHub Actions aprovado e artefato inspecionado.

## Notas

2026-12-30. tools/tizen_device.sh test passou em Linux com Node 24. O teste de instalação simula CLI e SDB. O teste de distribuição compara o ZIP e o TGZ extraídos com a árvore exercitada pelos E2E. Dois builds locais produziram os mesmos SHA-256.
