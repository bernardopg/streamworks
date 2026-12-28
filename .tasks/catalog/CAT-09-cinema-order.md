---
id: CAT-09
title: "Cinema e Programas abrem pelo que interessa, não por símbolos"
status: To Do
assignee: bernardopg
parent: CAT-00
priority: High
milestone: M9
sprint: S15
tags: [catalogo, vod]
related_tasks: [ADD-23, AUD-28]
last_updated: 2026-12-27
---
## Descrição

Cinema abre em ordem alfabética, começando por títulos com "#". Programas começa por comerciais dos anos 50. (Achado 18.)

## Passos de implementação

- [ ] Definir a ordem padrão com o que o catálogo já tem: capa, nota, ano e data de entrada. Título que começa por símbolo não ganha a frente.
- [ ] Aplicar no servidor, para Hub e Android receberem a mesma ordem.
- [ ] Manter a ordem A–Z como opção e a paginação estável.

## Critérios de aceite

- [ ] Teste: a primeira página só tem título com capa, quando houver bastante.
- [ ] Teste: nenhuma repetição ou falta entre páginas.
- [ ] Hub e Android mostram a mesma primeira página.
- [ ] Gates do `AGENTS.md` verdes e merge no `main` com o `CI ok`.
