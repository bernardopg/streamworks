# Dashboard do control-room

O dashboard HTML do pipeline é servido na raiz do control-room
(`http://127.0.0.1:8472/`). É o relatório do último run publicado, com uma
biblioteca para conferir canais e tocá-los no navegador. É independente da PWA
do Hub em `/app/`, que continua sendo a interface completa (guia, favoritos,
VOD e operações).

## Seções

Cada seção tem URL própria, compatível com recarregar, Voltar e Avançar:

| Seção | Hash | Conteúdo |
| --- | --- | --- |
| Visão geral | `#visao` (padrão) | Run, saúde, indicadores, funil do catálogo, tempo por etapa e principais motivos de falha |
| Canais | `#canais` | Busca e categoria via `/api/channels`, paginação e player (relay HLS, mpv/Kodi quando existirem) |
| Playlists | `#playlists` | Playlists publicadas por seção (`/api/playlists`), com copiar link e baixar `.m3u` |
| Fontes | `#fontes` | Ranking de validação e downloads, com busca, ordenação e filtro de problemas |
| Performance | `#performance` | Comparação com o run anterior e a mediana, alertas, maiores quedas e ganhos por fonte |
| Histórico | `#historico` | Gráficos de sucesso, streams válidos, falhas de fontes e logos |

Hashes antigos (`#controle`, `#search`, `#player` e `#library`) abrem Canais.
A tecla `/` abre a busca de canais; as setas só trocam de canal com o foco na
lista.

## Servidor e modo offline

- A página detecta o servidor por `/api/state` e mostra o estado no topo.
- Com servidor, a biblioteca, as categorias e as playlists vêm das APIs, os
  logos passam por `/api/logo-proxy` e o player usa o `/hls-proxy`.
- mpv e Kodi só aparecem quando o servidor os oferece. `mpv_available` e o
  binário do Kodi existem no desktop, mas não no contêiner.
- Aberto como arquivo, ou com a API fora do ar, Canais usa a amostra de
  `DASHBOARD_EMBED_ENTRIES` (300) canais embutida no payload. Playlists usa a
  lista do relatório, sem links.

## Frescor do host de publicação

Desde 2026-12-10 (AUD-10), o control-room mede a idade de quatro artefatos pelo
`mtime`, que a publicação preserva. O padrão de cada limite pode ser trocado
pela variável indicada.

| Artefato | Arquivo | Limite | Variável |
| --- | --- | --- | --- |
| publicação | `data/dashboard/pipeline-status.json` | 1 h | `STREAMWORKS_FRESHNESS_PUBLISH_HOURS` |
| canais | `playlists/current.json` | 30 h | `STREAMWORKS_FRESHNESS_LIVE_HOURS` |
| guia | `data/guide/index.json.gz` | 12 h | `STREAMWORKS_FRESHNESS_GUIDE_HOURS` |
| filmes e séries | `playlists/vod-current.json` | 8 dias | `STREAMWORKS_FRESHNESS_VOD_HOURS` |

- `GET /api/freshness` devolve a idade de cada um, com HTTP 200 quando tudo
  está em dia e 503 quando algo passou do limite. O uptime-kuma do host monitora
  essa rota.
- No contêiner `docker-local` com Telegram configurado, uma thread confere a
  cada 10 min e avisa pelo `notify_telegram.sh`. A chave de evento muda só
  quando o arquivo volta a ser atualizado, então a outbox entrega um aviso por
  incidente. `STREAMWORKS_FRESHNESS_ALERTS=0` desliga.
- O aviso sai do host porque a máquina de cálculo é quem falha: com ela
  desligada ou com o disco em erro, nada do lado dela consegue avisar. Em
  2026-12-06, 44 publicações falharam sem nenhum alerta.

## Payload

`render_dashboard` (`src/iptv_pipeline.py`) embute em base64 só o que a página
lê:

- métricas;
- escalares da validação, com as 15 principais falhas;
- ranking por fonte, até 300 linhas com as colunas usadas;
- todos os downloads, compactados;
- perfis, histórico e saúde das fontes;
- a amostra de canais.

Listas por host e relatórios aninhados ficam nos JSON de `data/reports/`.

Em 2026-12-01, o `index.html` caiu de 59 MB para cerca de 1,2 MB, e a etapa
`dashboard` de 19,7 s para 0,3 s. A primeira carga caiu de 4,9 s para 0,55 s, e
o heap do navegador de 109 MB para 22 MB.

## Assets e validação

Os arquivos editáveis são `src/reporting/dashboard/index.html`, `styles.css` e
`app.js`. A renderização resolve os placeholders (`__STYLES_HREF__`,
`__APP_HREF__`, `__GENERATED_AT__` e `__PAYLOAD_B64__`), embute o payload e
copia os assets para `data/dashboard/`. Esses arquivos gerados não são
versionados. Os fallbacks de [playback](../architecture/playback.md)
permanecem inalterados.

Os testes de browser executam os assets reais com um payload determinístico e
uma API dublada, sem acessar streams nem o backend de produção:

```bash
cd apps/hub
npx playwright test e2e/dashboard.spec.ts
```

Eles cobrem:

- navegação, histórico do browser e hashes antigos;
- números em pt-BR;
- busca, paginação e playback pelo relay;
- modo offline e playlists pendentes;
- ordenação e cores semânticas das tabelas;
- layout de 360 a 1440 px sem rolagem horizontal.

O desenho real dos gráficos também deve ser conferido no browser; os testes
isolam o Chart.js com um dublê do contrato de resize.
