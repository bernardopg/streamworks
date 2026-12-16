---
id: AUD-12
title: "Deploy contínuo derruba o serviço a cada merge"
status: Done
assignee: bernardopg
parent: AUD-00
priority: High
milestone: M13
sprint: S00
tags: [audit, alto, ops, fase-0]
related_tasks: [OPS-01, AUD-13]
last_updated: 2026-12-16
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

- [x] Filtro por caminho em `deploy_host.sh`: implanta só quando o diff entre a revisão do
      host e o `main` toca algo fora de `docs/`, `.tasks/`, `site/`, `tests/`, `apps/android/`,
      `.github/`, `tools/coverage/` e `*.md` da raiz. A lista é do que não roda no host, então
      caminho novo implanta por padrão; diff impossível também implanta.
- [x] Imagem montada no laptop e levada por `docker save | ssh docker load`. Movido para a
      AUD-40: o host monta a imagem com o override dele, e trocar isso muda o contrato do
      deploy inteiro.
- [x] `deploy_host_remote.sh` aquece `/api/catalog-v2/manifest` com o token do `.env` do host
      logo depois do healthcheck, antes de devolver sucesso. Falha no aquecimento só avisa.
- [x] Deploy em timer próprio, com lock próprio. Movido para a AUD-40: com o filtro, o deploy
      fica raro e o lock do publish deixa de ser disputado no dia a dia.

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [x] `test_deploy_skips_merges_that_do_not_touch_the_host` (`tests/test_deploy_host.py`).
- [x] `test_remote_deploy_warms_the_catalog_after_health`: token certo, rota do manifesto e
      aviso sem token. Os dois testes falham sem a correção.

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Deploys por dia | 12 (2026-12-10) | só merges que mudam o host | journal do publish; reconstituído nos 26 merges de 2026-12-10, o filtro evitaria 6 |
| Janela fria após deploy | ~530 s | 0 (aquecido antes de trocar) | latência do manifesto |
| Build no host | 80–200 s | 0 (imagem vem pronta) | journal |

- [x] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui.
      Journal do `streamworks-job@publish` de 2026-12-10 22:03 (merge do #109) a 2026-12-15:
      | Dia | Implantações | Merges pulados pelo filtro |
      |---|---|---|
      | 12-11 | 23 | 3 |
      | 12-12 | 17 | 2 |
      | 12-13 | 4 | 1 |
      | 12-14 | 10 | 7 |
      | 12-15 | 7 | 6 |
      Só merges que mudam o host implantam (19 pulados no período; 1 falha, em 12-13, com a
      versão anterior mantida). Build e troca até o healthcheck: mediana de 52 s, máximo de
      212 s, em 61 implantações (a meta de 0 depende da imagem montada no laptop, que foi para
      a AUD-40). Aquecimento do catálogo v2 depois da troca: mediana de 105 s, de 8 a 571 s;
      a janela fria não chegou a 0, porque o aquecimento roda com o contêiner novo já no
      ar. A lentidão do aquecimento é a AUD-53.
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto. No PR #109.
- [x] Merge no `main` com o `CI ok` verde. PR #109 (`49c3ef3`, 2026-12-10).

## Notas

- 2026-12-10: filtro e aquecimento no branch `fix/aud-12-deploy-disruption`. Imagem
  pronta do laptop e timer próprio ficam para a AUD-40.
- Fase 0 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
