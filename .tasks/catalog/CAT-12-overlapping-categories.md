---
id: CAT-12
title: "América Latina e Canais Oficiais deixam de ser a mesma lista"
status: Done
assignee: bernardopg
parent: CAT-00
priority: Medium
milestone: M9
sprint: S15
tags: [catalogo, categorias]
related_tasks: [CAT-03]
last_updated: 2026-12-28
---
## Descrição

As duas categorias mostram quase os mesmos canais. (Achado 22.)

## Passos de implementação

- [x] Medir a interseção e achar a regra larga demais em `config/profiles.json`. — `latam-sul` e `latam-priority` listavam quatro fontes de `brasil-oficiais`.
- [x] Separar as regras ou unir as categorias. A cópia do Android em `assets/profiles.json` acompanha. — nos dois `profiles.json`.

## Critérios de aceite

- [x] Teste mede a interseção das duas listas em catálogo sintético. — `tests/test_shelf_overlap.py`.
- [x] Hub e Android com as mesmas categorias. — o mesmo teste compara os perfis das duas prateleiras.
- [x] Gates do `AGENTS.md` verdes e merge no `main` com o `CI ok`. — PR #306, CI verde.
