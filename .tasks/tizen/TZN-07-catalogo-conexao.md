---
id: TZN-07
title: "Catálogo v3, autenticação de aparelho e VOD na TV"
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

Entregar o índice por partes e consultar filmes, séries e episódios sob demanda, sem misturar edições nacionais ou expor o token.

## Passos de implementação

- [x] Abrir o manifesto e as partes gzip com bearer restrito à API, recusando redirecionamentos.
- [x] Agrupar variantes por chave e país e separar favoritos por servidor.
- [x] Paginar filmes e séries e escolher a temporada.
- [x] Testar CORS e preflight de VOD no Caddy com autenticação obrigatória.
- [ ] Conferir revogação e reconexão no firmware de referência.

## Critérios de aceite

- [x] Token não aparece no armazenamento local, na tela de diagnóstico ou em links de mídia.
- [ ] Confirmar atualização do gateway e leitura de filme e série na TV.

## Notas

2026-12-30. Control Room e Caddy locais. Acesso sem bearer recusado, catálogo e MP4 reais com dados sintéticos. Temporadas simuladas. Nenhum deploy.
