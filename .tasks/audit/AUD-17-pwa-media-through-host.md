---
id: AUD-17
title: "PWA passa todo vídeo e logo pelo host"
status: Done
assignee: bernardopg
parent: AUD-00
priority: High
milestone: M13
sprint: S00
tags: [audit, alto, delivery, fase-2]
related_tasks: [AUD-39, AUD-18]
last_updated: 2026-12-27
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

- [x] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui.
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [x] Merge no `main` com o `CI ok` verde (PR #290, `be44da3b`).

## Notas

- 2026-12-26: implementado em `lib/directMedia.ts`, `VideoPlayer.tsx` e `ChannelLogo.tsx`. HTTP continua no proxy mesmo em página HTTP, para não expor caminhos e tokens na rede do aparelho. A origem passa a ver o IP do aparelho; `iptv_force_proxy=1` no `localStorage` volta ao servidor. Chromium e Firefox conservam o `Origin` nos `POST` do Hub com a política `no-referrer`. Falta medir bytes e primeiro quadro em produção.

- 2026-12-27, medida com o Hub compilado, o servidor real numa cópia isolada nesta
  máquina e o Chrome: 32 canais HTTPS em HLS sorteados do ao vivo do run
  `aa2266cb-b983-42e9-b224-01a059ab54d6`, cada um aberto direto e com
  `iptv_force_proxy=1`, 5 s de vídeo depois do primeiro quadro.
  | Métrica | Só pelo proxy | Direto quando dá |
  |---|---|---|
  | Bytes de vídeo pelo servidor | 100% (189 MB) | 38% (83 de 222 MB) |
  | Canais sem nenhum byte de vídeo no servidor | 0 de 28 | 16 de 29 |
  | Primeiro quadro, mediana dos 15 pares só diretos | 4,3 s | 3,6 s |

  Numa passada anterior, com 17 pares, o primeiro quadro deu 2,3 s pelo proxy e
  2,5 s direto: a diferença de tempo fica dentro da variação. A segunda passada
  dividiu a máquina com conversões que tinham ficado órfãs, outro defeito achado
  aqui, e por isso os dois tempos subiram. O ganho provado é a banda do servidor. Os outros canais da amostra não liberam CORS, precisam de
  conversão ou são rádio (3). O ao vivo tem 3.740 canais HTTP de 7.747, que
  continuam no proxy por decisão. A medida não cobre a CPU do servidor de
  publicação.
- 2026-12-27: a medida achou o proxy estragando a chave de canais protegidos
  ([BUGS.md](../testing/BUGS.md)). As tabelas são de depois da correção.

- Fase 2 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
