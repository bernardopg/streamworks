---
id: ATV-14
title: "Catálogo com escopo de país no modo conectado (Brasil primeiro)"
status: To Do
assignee: bernardopg
parent: ATV-00
priority: High
milestone: M4
sprint: S02
tags: [android, tv, catalog, memory]
related_tasks: [CAT-02, AUD-15, ATV-09]
last_updated: 2026-12-13
---
## Descrição

Na caixa de 1 GB o catálogo completo (22.275 cards, 49.399 fontes) custa
143 MB de PSS, 105 MB de heap Java e 10,5 s entre a tela inicial e o
catálogo inteiro. O mesmo app com um recorte só de cards do Brasil (1.288
cards, 1.958 fontes) fica em 50 MB de PSS, 15 MB de heap e 1,3 s (medido em
2026-12-13, release 1.24.0; tabela em
[android-benchmarks.md](../../docs/platforms/android-benchmarks.md)). A
fluidez não muda: p50 de 19–20 ms nos dois.

O servidor não tem filtro de país no `catalog-v2`. Esta tarefa entrega o
recorte por país antes da troca maior de armazenamento
([AUD-15](../audit/AUD-15-android-catalog-in-heap.md)) e da migração para o
índice único ([CAT-02](../catalog/CAT-02-android-index.md)), e deixa de
existir como caminho próprio quando a CAT-02 entrar.

## Passos de implementação

- [ ] Servidor: `GET /api/catalog-v2/manifest?country=XX` gera (e guarda por run) o manifesto e os chunks só com cards que têm edição do país, com as mesmas regras de país do índice único; sem o parâmetro, nada muda.
- [ ] ETag e cache por `(run_id, país)`; país desconhecido responde 400.
- [ ] Android: preferência "Catálogo" (Brasil, Brasil e sem país, Tudo) em Configurações, operável pelo D-pad; padrão "Brasil" no tier `LOW` de TV e "Tudo" nos demais.
- [ ] Trocar o escopo apaga o ETag do manifesto e sincroniza de novo; o cache de chunks do escopo antigo é podado.
- [ ] Busca avisa quando o escopo esconde resultados ("Buscar em todos os países").
- [ ] Testes: servidor (filtro, ETag, 400) e cliente (parâmetro, troca de escopo, poda).

## Critérios de aceite

- [ ] Na caixa, escopo Brasil: PSS na tela inicial ≤ 70 MB e catálogo inteiro em ≤ 3 s depois da tela inicial, medidos pela bancada da ATV-13.
- [ ] Escopo "Tudo" continua com os mesmos números de antes (sem regressão).
- [ ] Celular sem mudança de comportamento com o padrão "Tudo".
- [ ] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [ ] Merge no `main` com o `CI ok` verde.
