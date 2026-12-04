---
id: ATV-07
title: "Sincronização com prazo: sem spinner eterno quando o servidor não responde"
status: To Do
assignee: bernardopg
parent: ATV-00
priority: High
milestone: M4
tags: [android, tv, sync, bug]
related_tasks: [ATV-09, ATV-10]
last_updated: 2026-12-04
---
## Descrição

Com o servidor configurado fora do ar, o indicador circular do topo gira sem
parar. O catálogo local funciona, mas o app nunca diz que o servidor falhou, e
a animação infinita impede o `uiautomator dump` e gasta quadros na caixa
fraca. O indicador parado no topo também aparece no emulador API 24.

## Passos de implementação

- [ ] Teste que falha hoje: servidor que não responde → estado de erro em ≤ 30 s.
- [ ] Prazo na sincronização remota (conexão, leitura e total), cancelável.
- [ ] Estado "sem servidor, catálogo local de <data>" com ação "Tentar de novo" focável.
- [ ] Animação contínua só enquanto há trabalho real; nenhum `rememberInfiniteTransition` ocioso.

## Critérios de aceite

- [ ] Servidor parado: erro visível em ≤ 30 s e nenhuma animação depois disso.
- [ ] `uiautomator dump` termina com a tela inicial aberta.
