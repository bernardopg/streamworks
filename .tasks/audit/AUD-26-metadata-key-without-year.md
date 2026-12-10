---
id: AUD-26
title: "Chave da ficha VOD ignora o ano"
status: To Do
assignee: bernardopg
parent: AUD-00
priority: Medium
milestone: M13
sprint: S00
tags: [audit, medio, vod, fase-1]
related_tasks: [AUD-28, AUD-32]
last_updated: 2026-12-10
---
## Descrição

**Nível: Médio.** Homônimos recebem a ficha errada, e a ponte IMDb dos addons erra junto.

`match_key` remove o ano do título, então "Ben-Hur" de 1959 e de 2016 dividem a mesma ficha.

### Evidência

Auditoria de 2026-12-10 no SHA `7490c22`. [M] é medido e [I] é inferido.

- `src/iptv_vod_metadata.py:79-93` remove o ano [M].
- 197 chaves com anos a mais de 2 anos de distância (Anaconda, Ben-Hur, A Múmia, Hércules) [M], e isso é só o piso.

### Impacto

Ao menos 197 títulos com ficha errada, pôster e sinopse incluídos [M].

### Abordagem correta

Chave (título, ano) quando há ano, e a ficha armazenada por `tmdb_id`, com o título apontando para ela.

## Passos de implementação

- [ ] Chave composta (título, ano) com fallback para título quando não há ano.
- [ ] Tabela de fichas por `tmdb_id`; tabela de vínculo chave → `tmdb_id`.
- [ ] Migração do cache existente sem perder fichas.

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [ ] Teste: dois títulos homônimos com anos diferentes recebem fichas diferentes.
- [ ] Teste de migração: cache antigo sintético migra sem perda.

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Chaves com anos divergentes | 197 | 0 | consulta no cache de fichas |

- [ ] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui.
- [ ] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [ ] Merge no `main` com o `CI ok` verde.

## Notas

- Fase 1 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
