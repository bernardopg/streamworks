---
id: AUD-39
title: "Contrato de entrega v3: snapshot compacto, API com ETag e play direto"
status: To Do
assignee: bernardopg
parent: AUD-00
priority: High
milestone: M13
sprint: S00
tags: [audit, critico, delivery, fase-2]
related_tasks: [AUD-06, AUD-14, AUD-15, AUD-17, AUD-18, CAT-02, CAT-06]
last_updated: 2026-12-27
---
## Descrição

**Nível: Crítico.** É a decisão de arquitetura que resolve os defeitos de entrega de uma vez; sem ela cada cliente continua com seu catálogo.

Hoje há dois contratos (índice para o Hub, ChannelStore e v2 para o Android), payloads de ~40 MiB por sync, montagem e gzip em Python no host a cada pedido e vídeo da PWA passando pelo host. A decisão de 2026-12-10 escolheu o modelo híbrido, descrito no documento da auditoria.

### Evidência

Auditoria de 2026-12-10 no SHA `7490c22`. [M] é medido e [I] é inferido.

- Card enxuto sem URL e logos em dicionário: 13,9 MiB, 3,2 MiB gz, mais 1,2 MiB gz de 61.851 logos [M].
- Só cards funcionando com top-3 variantes: 75.790 cards, 31,6 MiB, 5,1 MiB gz [M].
- Todos os cards com todas as variantes: 127 MiB, 16,2 MiB gz [M].
- `ChannelIndex.load` 4,45 s e 613 MiB de RSS; `query({})` 0,65 s nesta máquina, ~2–2,5 s estimados no host [M]/[I].

### Impacto

Sync de ~40 MiB para ~5 MiB, abertura instantânea, app funcionando com o host fora do ar e host servindo arquivo estático [I].

### Abordagem correta

Snapshot gerado no cálculo, dentro do pacote do run, servido pelo Caddy como arquivo pré-comprimido. O manifesto lista abas como filtros e as partes por hash. Cards e variantes em 64 buckets por `hash(key) % 64`, arquivos `<sha256>.json.gz` imutáveis. Índice de títulos VOD (sem episódios) no snapshot. A API serve o resto com ETag. O playback e os addons vão direto.

## Passos de implementação

- [x] ADR em `docs/architecture/` com o schema `streamworks_catalog_v3` (manifesto, cards, variants, logos, vod_titles).
- [x] Gerador no cálculo (`src/catalog_v3.py`, no pós-publicação) com testes de schema.
- [x] Publicação no pacote do run. O Control Room, que já confere o token, serve o gzip pronto; o Caddy só encaminha.
- [x] Vetores de contrato compartilhados (`tests/fixtures/catalog_v3`) lidos pelos testes de Python e Kotlin. O Hub não usa o v3.
- [ ] Clientes migram por AUD-06 (abas), AUD-15 (Android em SQLite) e AUD-17 (play direto).
- [ ] Desligar `/api/catalog-snapshot` e o v2 quando o Android mínimo suportar o v3.

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [x] Teste de schema do manifesto e das partes com o índice sintético.
- [x] Teste: mudar um canal muda exatamente um bucket de cards e um de variants.
- [x] Teste: hash do arquivo confere com o manifesto; arquivo imutável não é reescrito.
- [x] Teste de contrato nos clientes do v3 com os mesmos vetores.

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Bytes por sync completo (Android) | ~40 MiB para 46 mil canais | ≤ 6 MiB para 75 mil canais | diagnóstico de sync no app |
| Bytes por sync sem mudança | ~40 MiB [I] | ~300 bytes (304) | idem |
| CPU do host por sync | gzip em Python por chunk | 0 (arquivo estático) | `route_latency` |
| Tempo até a home no Android | não medido | < 1 s com snapshot local | diagnóstico do app |

- [ ] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui.
- [ ] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [ ] Merge no `main` com o `CI ok` verde.

## Notas

- Fase 2 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
- 2026-12-26: decisão em [catalog-v3.md](../../docs/architecture/catalog-v3.md).
  Com 7.310 cards, o catálogo completo tem 1,5 MB e a mudança de um canal 92 KB.
  Por isso o formato usa um só tipo de parte, em 16 arquivos, em vez de quatro
  tipos e 64 partes. Gerador em `src/catalog_v3.py`.
- 2026-12-26 (fase 2): o pós-publicação gera e confere o v3 global e de até dois países recentes; o Control Room serve `/api/catalog-v3/manifest` e `/parts/<sha256>` com ETag, 304 e gzip já pronto, e o gateway libera as duas rotas para o bearer do aparelho. Falha no v3 não derruba o resto da publicação. Falta a adoção no Hub e no Android.
- 2026-12-26: o Hub não vai adotar o v3. Ele já usa páginas de 8 a 60 grupos do índice e baixa zero bytes de v1 e v2; o v3 acrescentaria 1,5 MB. A adoção que resta é a do Android (AUD-15).
- 2026-12-27: um sync completo baixa 1,32 MiB (7.035 cards), abaixo da meta de
  6 MiB, e a troca de run baixa o mesmo ([AUD-14](AUD-14-chunk-delta-illusory.md)).
  O control-room no host de publicação ocupa 133 MiB, contra 613 MiB só do
  índice na auditoria. Falta medir a abertura da home no aparelho e desligar o
  v1 e o v2 quando a release com v3 for a mínima.
- 2026-12-27, caixa: com o snapshot local, o recorte da home fica pronto de
  0,80 a 0,86 s depois de o processo iniciar (meta: menos de 1 s), em cinco
  aberturas do build release com o v3. O catálogo completo entra 4,7 s depois.
  Falta só desligar o v1 e o v2 quando a release com v3 for a mínima.
