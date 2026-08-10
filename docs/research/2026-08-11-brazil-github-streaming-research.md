# Pesquisa GitHub: fontes brasileiras e protocolos — 2026-08-11

Escopo: descobrir fontes públicas brasileiras e verificar a compatibilidade com
o pipeline e com o player. Nenhuma fonte foi promovida sem o gate de validação
local.

## Prioridade para teste no droplet

| Prioridade | Repositório / artefato | Sinal observado | Ação proposta |
| --- | --- | --- | --- |
| Alta | [lls-ws/iptv](https://github.com/lls-ws/iptv) — `LLS_TV_br.m3u` | Respondeu `200`, `audio/x-mpegurl`; reúne FAST BR (Pluto, Samsung, LG, TCL e Soul). O arquivo começa em `#EXTINF`, sem cabeçalho `#EXTM3U`. | Rodar parser e amostra no droplet antes de ativar; confirmar que a ausência de cabeçalho não descarta entradas. |
| Alta | [miyasatojp/L2019](https://github.com/miyasatojp/L2019) — `GARDENOL-IPTV-LITE.m3u` | Branch `master`; resposta no droplet: 200, 229 KB, 1.147 entradas e cabeçalho M3U. | Fazer fetch/amostra e comparar duplicação com as fontes atuais. |
| Alta | [iptv-com/iptv](https://github.com/iptv-com/iptv) | Curadoria brasileira de FTA, regionais e legislativos. | Já está em `sources.txt` como `br-iptv-com`; manter e medir no próximo run. |
| Média | [joaoguidugli/FTA-IPTV-Brasil](https://github.com/joaoguidugli/FTA-IPTV-Brasil) | Lista FTA, com `tvg-id`, país e grupos bem preenchidos. | Já está configurada como `br-joaoguidugli`; manter como referência de metadados. |
| Média | [Free-TV/IPTV](https://github.com/Free-TV/IPTV) e [iptv-org/iptv](https://github.com/iptv-org/iptv) | Catálogos FTA/manutenção comunitária e streams BR individuais. | Já ativos; são a base com menor risco de metadados opacos. |
| Solicitada | [xKzin/IPTV-Brazuka](https://github.com/xKzin/IPTV-Brazuka) | Doze playlists diretas, incluindo seis de VOD. | Incluídas no full-validation por solicitação explícita do mantenedor; nenhuma credencial de EPG foi copiada. |
| Solicitada | [Ramys/Iptv-Brasil-2026](https://github.com/Ramys/Iptv-Brasil-2026) | Listas BR, italiana e mundiais; alguns artefatos têm centenas de milhares de entradas. | Todas as variantes encontradas foram incluídas no full-validation, mesmo as antes em quarentena. |

## Triagem complementar — 2026-08-11

| Repositório / artefato | Resultado da inspeção | Decisão |
| --- | --- | --- |
| [SamuelSantos-R/cattv-playlist](https://github.com/SamuelSantos-R/cattv-playlist) — `playlist/br.m3u` | 200 entradas; README declara que é derivada de `iptv-org`. Há rótulos ESPN, ESPN 3/4, SporTV 3 e Band Sports, mas não é uma origem independente. | Não promover: `iptv-org-br` já é fonte direta e evita duplicar a mesma curadoria. |
| [dsgeletrobancada-dotcom/iptv-brasil](https://github.com/dsgeletrobancada-dotcom/iptv-brasil) — `lista.m3u` | 102 entradas, 63 domínios; sem rótulos ESPN/SporTV/Premiere/Band Sports. | Não priorizar para este objetivo; somente reconsiderar se a cobertura de abertos regionais for necessária. |
| [gustavopereiracarvalho2000-rgb/freetv.m3u](https://github.com/gustavopereiracarvalho2000-rgb/freetv.m3u) — `Brasil_Esportes.m3u8` | 64 entradas, 48 dos rótulos-alvo; o conteúdo usa URLs de terceiros, encurtadores e endereços/portas de origem não atribuída. | Candidato de baixa confiança. Não promover sem uma validação isolada que confirme taxa útil, estabilidade e proveniência aceitável. |
| [galsfw/epg-brasil](https://github.com/galsfw/epg-brasil) — `canais_ao_vivo.m3u8` / EPG | Playlist com 3.285 entradas e 279 rótulos-alvo, mas só três domínios de origem; inclui variantes comerciais e fontes de atribuição incerta. O repositório também publica XMLTV BR. | Não importar as URLs de streams. Avaliar o XMLTV separadamente, sem copiar dados de acesso, se a cobertura dos EPGs já ativos não for suficiente. |

## Rejeitados por enquanto

- URLs de EPG com credenciais publicadas no README do
  [xKzin/IPTV-Brazuka](https://github.com/xKzin/IPTV-Brazuka) continuam fora da
  configuração e dos logs. Isto não impede testar as playlists raw do projeto.
- [iptv-com/epg](https://github.com/iptv-com/epg): `guides/brazil.xml` retornou
  erro HTTP na auditoria, mas foi incluído para a revalidação completa
  solicitada.
- Gists e listas antigas: úteis apenas para histórico de nomes/IDs, não como
  fonte viva.

## Protocolos e compatibilidade

| Formato de entrada | Tratamento recomendado |
| --- | --- |
| HLS (`.m3u8`) | Caminho principal; `hls.js` no navegador e reprodução nativa onde suportada. |
| MPEG-TS direto (`.ts`, UDP/RTSP) | Usar caminho `mpegts.js`/mpv; navegador não deve tratá-lo como DASH. |
| DASH (`.mpd`) | Usar `dash.js` quando segmentos são ISO-BMFF/fMP4. [dash.js #483](https://github.com/Dash-Industry-Forum/dash.js/issues/483) documenta que TS não é formato suportado pela camada MSE para DASH. |
| Transcode/repack | `ffprobe` primeiro; remux (`-c copy`) quando H.264/AAC já for compatível. Transcode só como fallback, pois multiplica custo e latência. |

Referências de implementação: [nginx-ts-module](https://github.com/vinwareznic/nginx-ts-module)
exemplifica TS→HLS/DASH; [ott-packager](https://github.com/cannonbeach/ott-packager)
descreve HLS TS, HLS fMP4/CMAF e DASH fMP4 com opção de transcode.
