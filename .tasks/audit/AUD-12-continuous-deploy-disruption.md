---
id: AUD-12
title: "Deploy contínuo derruba o serviço a cada merge"
status: To Do
assignee: bernardopg
parent: AUD-00
priority: High
milestone: M13
sprint: S00
tags: [audit, alto, ops, fase-0]
related_tasks: [OPS-01, AUD-13]
last_updated: 2026-12-10
---
## Descrição

**Nível: Alto.** Doze vezes por dia o catálogo v2 some da memória e os apps sincronizam em vão.

Todo merge no `main`, até de documentação, dispara build da imagem no host de 2 núcleos e recria o control-room, que perde o catálogo v2 da memória. O deploy não aquece o catálogo depois. Deploy e aquecimento rodam sob o lock do publish e bloqueiam a publicação do daily.

### Evidência

Auditoria de 2026-12-10 no SHA `7490c22`. [M] é medido e [I] é inferido.

- 12 deploys em 2026-12-10, inclusive de commits só de documentação [M].
- Build no host: 80–200 s; catálogo v2 remontado em 530 s [M].
- `deploy_host_remote.sh` só espera o healthcheck [M].
- 2026-12-10 04:10: publish do daily caiu em "outra publicação em andamento" [M].

### Impacto

Até 12 janelas de ~9 min por dia com o catálogo frio, e publicação atrasada [M].

### Abordagem correta

Deploy só quando muda o que roda no host, com imagem montada no laptop e aquecimento antes de liberar o tráfego, fora do lock do publish.

## Passos de implementação

- [ ] Filtro por caminho: deploy só se mudou `src/`, `apps/hub/`, `deploy/` ou `requirements-*`.
- [ ] Imagem montada no laptop e levada por `docker save | ssh docker load`.
- [ ] Aquecer o catálogo depois do deploy, antes de considerar o deploy concluído.
- [ ] Deploy em timer próprio, com lock próprio.

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [ ] Teste do filtro: commit só em `docs/` não dispara deploy; commit em `src/` dispara.
- [ ] Teste de script: deploy chama o aquecimento e espera a resposta do manifesto.

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Deploys por dia | 12 (2026-12-10) | só merges que mudam o host | journal do publish |
| Janela fria após deploy | ~530 s | 0 (aquecido antes de trocar) | latência do manifesto |
| Build no host | 80–200 s | 0 (imagem vem pronta) | journal |

- [ ] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui.
- [ ] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [ ] Merge no `main` com o `CI ok` verde.

## Notas

- Fase 0 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
