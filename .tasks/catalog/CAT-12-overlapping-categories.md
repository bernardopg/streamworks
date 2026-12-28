---
id: CAT-12
title: "América Latina e Canais Oficiais deixam de ser a mesma lista"
status: To Do
assignee: bernardopg
parent: CAT-00
priority: Medium
milestone: M9
sprint: S15
tags: [catalogo, categorias]
related_tasks: [CAT-03]
last_updated: 2026-12-27
---
## Descrição

As duas categorias mostram quase os mesmos canais. (Achado 22.)

## Passos de implementação

- [ ] Medir a interseção e achar a regra larga demais em `config/profiles.json`.
- [ ] Separar as regras ou unir as categorias. A cópia do Android em `assets/profiles.json` acompanha.

## Critérios de aceite

- [ ] Teste mede a interseção das duas listas em catálogo sintético.
- [ ] Hub e Android com as mesmas categorias.
- [ ] Gates do `AGENTS.md` verdes e merge no `main` com o `CI ok`.
