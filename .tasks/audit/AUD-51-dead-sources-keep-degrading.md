---
id: AUD-51
title: "Fonte morta de vez continua no fetch e deixa todo daily degradado"
status: To Do
assignee: bernardopg
parent: AUD-00
priority: Medium
milestone: M13
sprint: S00
tags: [audit, médio, ops, fontes]
related_tasks: [AUD-41, AUD-43, AUD-44]
last_updated: 2026-12-12
---
## Descrição

**Nível: Médio.** Depois da AUD-41 (só fontes brasileiras), 12 de 172 fontes falhavam no fetch todos os dias: 7,0%, acima do piso de aviso de 3%, e todo daily saía "degradado". Antes as mesmas 12 falhas diluíam em 1.751 fontes.

A conferência manual de 2026-12-12 mostrou que nenhuma voltaria sozinha: três de um repositório bloqueado por DMCA (HTTP 451), uma de um repositório apagado, seis arquivos removidos pelo dono, um arquivo vazio e um arquivo renomeado. Foram arquivadas à mão com a etiqueta da AUD-43, e a renomeada teve a URL corrigida.

A quarentena automática olha a taxa de válidos; não há regra para "o fetch falha há N dias com erro permanente".

### Evidência

- `fetch.tsv` de 2026-12-10 a 2026-12-12: as mesmas fontes com `http_4xx: http=404` nos três dias [M].
- API do GitHub em 2026-12-12: HTTP 451 (DMCA) num repositório e 404 em outro [M].

### Impacto

O status "degradado" vira ruído diário e esconde uma degradação nova. O operador precisa conferir à mão o que é permanente.

### Abordagem correta

O source-health classifica a falha de fetch: permanente (404, 410, 451, corpo vazio) por N execuções seguidas vira proposta de arquivamento com o motivo; transitória (timeout, 5xx, DNS) segue no backoff. Arquivamento automático só com a etiqueta de operador da AUD-43, para o revive não desfazer.

## Passos de implementação

- [ ] Histórico de falha de fetch por fonte com a classe do erro (permanente ou transitória) e a sequência de dias.
- [ ] Source-health: fonte com erro permanente por N dias (padrão 5) entra na mensagem como "arquivar: motivo"; com a flag de aplicar, é comentada com `# [motivo data]`.
- [ ] O aviso `source_fetch_failures` desconta as fontes já propostas para arquivamento, para o status não ficar degradado por causa conhecida.
- [ ] Fonte com nome de arquivo versionado (ex.: `…_v17.m3u`) que passa a dar 404: a mensagem sugere conferir a versão seguinte.

## Critérios de aceite

### Testes

- [ ] Teste: 404 por 5 dias vira proposta de arquivamento; timeout por 5 dias não vira.
- [ ] Teste: fonte arquivada assim não é reativada pelo revive (etiqueta da AUD-43).
- [ ] Teste: com as falhas permanentes propostas, o status do run não é `degraded` só por elas.

### Verificação em produção

- [ ] O source-health seguinte ao deploy lista as propostas com o motivo, sem nome de fonte no repositório.
- [ ] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [ ] Merge no `main` com o `CI ok` verde.

## Notas

- Limpeza manual de 2026-12-12: 12 fontes arquivadas, 1 URL corrigida e 3 fontes novas; 93 fontes ativas configuradas. Backup do arquivo anterior ao lado do `sources.txt` de produção.
- Nomes e URLs das fontes ficam fora do repositório.
