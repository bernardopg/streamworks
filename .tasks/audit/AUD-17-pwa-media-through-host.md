---
id: AUD-17
title: "PWA passa todo vídeo e logo pelo host"
status: In Progress
assignee: bernardopg
parent: AUD-00
priority: High
milestone: M13
sprint: S00
tags: [audit, alto, delivery, fase-2]
related_tasks: [AUD-39, AUD-18]
last_updated: 2026-12-26
---
## Descrição

**Nível: Alto.** Duas PWAs tocando disputam CPU com a API no host de 2 núcleos.

Na PWA, toda reprodução passa por `/hls-proxy`; o fallback `/stream-transcode` roda ffmpeg no host. Todos os logos do Hub passam por `/api/logo-proxy`, mesmo os HTTPS que o navegador carregaria direto.

### Evidência

Auditoria de 2026-12-10 no SHA `7490c22`. [M] é medido e [I] é inferido.

- `apps/hub/.../client.ts` (`proxyUrl`) e `VideoPlayer.tsx:375` [M].
- `ChannelLogo.tsx:49` usa o proxy de logo [M].
- Android e Electron tocam direto na origem e provam que funciona [M].

### Impacto

Carga de vídeo e de 61.851 logos possíveis no host [M]; +100–300 ms por segmento na PWA [I].

### Abordagem correta

Direto na origem quando a página e a origem permitem (HTTPS com CORS). Proxy só para conteúdo misto ou sem CORS; transcode por último.

## Passos de implementação

- [x] Detectar origem HTTPS com CORS e tocar direto; fallback para o proxy em erro de rede ou CORS.
- [x] Logos direto com `onerror` caindo no proxy.
- [x] Preservar a ordem de fallbacks de `docs/architecture/playback.md`.

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [x] Teste do Hub: origem HTTPS com CORS não usa o proxy; origem HTTP em página HTTPS usa.
- [x] Teste: falha do logo direto cai no proxy.

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Bytes de vídeo pelo host por play da PWA | 100% | 0% quando a origem permite | contadores do proxy |
| Tempo até o primeiro frame na PWA | não medido | medido e menor que hoje | diagnóstico de playback |

- [ ] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui.
- [ ] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [ ] Merge no `main` com o `CI ok` verde.

## Notas

- 2026-12-26: implementado em `lib/directMedia.ts`, `VideoPlayer.tsx` e `ChannelLogo.tsx`. HTTP continua no proxy mesmo em página HTTP, para não expor caminhos e tokens na rede do aparelho. A origem passa a ver o IP do aparelho; `iptv_force_proxy=1` no `localStorage` volta ao servidor. Chromium e Firefox conservam o `Origin` nos `POST` do Hub com a política `no-referrer`. Falta medir bytes e primeiro quadro em produção.

- Fase 2 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
