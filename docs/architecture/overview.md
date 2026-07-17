# Arquitetura

## Visão geral

StreamWorks possui um núcleo Python, duas aplicações distribuíveis e um único
entrypoint. O Hub Electron e a PWA compartilham integralmente o renderer React;
o Android é nativo e mantém cache próprio para funcionar sem um servidor.

```text
streamworks
  ├─ desktop ──> apps/hub ──> src/control_room_server.py
  ├─ web ──────> apps/hub/out/renderer + servidor Python
  └─ comando ──> src/iptv_ops.py ──> src/iptv_pipeline.py

apps/android ──> fontes/config embarcadas ──> catálogo/cache no dispositivo
```

## Componentes

### Hub (`apps/hub`)

Electron inicia o backend local, registra o protocolo seguro `iptv://`, expõe
somente IPCs selecionados pelo preload e apresenta o launcher central. O
renderer React contém catálogo, player, busca, favoritos, histórico,
estatísticas, configuração e diagnóstico.

O build do renderer também é servido em `/app/`, portanto não existe uma
segunda implementação web.

### Núcleo (`src`)

- `streamworks_hub.py`: orquestra desktop, PWA, instalação e CLI.
- `iptv_ops.py`: comandos de operação e integrações.
- `iptv_pipeline.py`: descoberta, fetch, merge, normalização e validação.
- `iptv_catalog.py`: catálogo SQLite/WAL, migrações, identidade canônica,
  proveniência, cache e publicação atômica de snapshots.
- `iptv_http.py`: preflight HTTP assíncrono, retries com orçamento e controle
  adaptativo por host.
- `iptv_logo.py`: coleta opcional, limitada e segura de logos.
- `control_room_server.py`: API, catálogo, proxy de mídia e automação local.
- `reporting/dashboard/`: template de relatório HTML gerado; não é um app.

### Android (`apps/android`)

Porta a normalização e categorização essenciais para Kotlin. O catálogo é
gravado atomicamente no dispositivo, favoritos e histórico são locais, e o
Media3 seleciona HLS, MPEG-TS, DASH claro ou mídia progressiva.

## Fluxo de dados

```text
config/sources.txt
  → ingestão com run_id e proveniência
  → parsing M3U
  → normalização, deduplicação auditável e taxonomia
  → validação em lote (cache/TTL e orçamento por host)
  → histórico de QoS e logos no catálogo SQLite local
  → snapshot imutável + playlists/current de compatibilidade
  → API / Hub / PWA / Kodi
```

M3U e XMLTV são contratos de saída. O catálogo é estado local e, enquanto
`IPTV_CATALOG_MODE=shadow`, não altera a exportação. `playlists/current.json`
é o ponteiro atômico para o snapshot consistente; detalhes operacionais e
recuperação estão em [Catálogo e snapshots](../operations/catalog.md).

## Estado versionado e local

Versionado: código, configuração pública, testes, documentação, assets e
packaging. Local: playlists, dados gerados, logs, caches, builds, bancos,
credenciais e artefatos de análise.

## Princípios

1. Uma implementação por capacidade e um entrypoint público.
2. Desktop e web compartilham renderer, tipos e testes.
3. O backend é local-first e rejeita mutações sem token.
4. Android não depende da estação desktop para abrir o catálogo salvo.
5. Assets derivam do master `assets/streamworks.png` por script determinístico.
