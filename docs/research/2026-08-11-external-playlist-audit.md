# Auditoria de fontes externas — 2026-08-11

Objetivo: ampliar a superfície de descoberta sem promover streams sem a
validação ativa do StreamWorks. Leituras foram feitas nos repositórios e gist
indicados; URLs diretas foram verificadas no droplet antes de entrar em
`config/sources.txt`.

## Fontes ativadas

| Origem | Artefato configurado | Auditoria no droplet | Decisão |
| --- | --- | ---: | --- |
| [ParaTV](https://github.com/Paradise-91/ParaTV) | `paratv-highest.m3u` | 445 entradas, 147 KB | Fonte alternativa, uma variante de maior resolução por canal. |
| [BUG TV / Zaman Topu](https://github.com/Zaman-Topu/Ip-tv-Collection) | `FINAL_IPTV_ACTIVE.m3u` | 12.208 entradas, 2,6 MB | Somente a base Active; o veredito upstream não substitui a validação local. |
| [sportlive18](https://github.com/sportlive18/All-Playlist) | `combined.m3u` | 1.495 entradas, 969 KB | Fonte comunitária submetida ao gate local. |
| [iprtl/m3u](https://github.com/iprtl/m3u) | `Freetv.m3u`, `Pluto.m3u` | 403 e 833 entradas | Recortes já configurados; foram revalidados e incluídos no perfil alternativo, sem adicionar encurtadores não auditados. |
| [doms9/iptv](https://github.com/doms9/iptv) | `M3U8/base.m3u8`, `M3U8/TV.xml` | 544 linhas M3U; XMLTV presente | Fonte e EPG diretos por `raw.githubusercontent.com`, sem usar os links curtos do README. |

Todos usam URLs raw estáveis e hosts já autorizados. O perfil
`global-alternatives` limita a exposição no catálogo a entradas da playlist
funcional publicada.

## Fontes usadas como descoberta, não como playlist direta

- [ParaTV](https://github.com/Paradise-91/ParaTV),
  [BUG TV](https://github.com/Zaman-Topu/Ip-tv-Collection),
  [doms9/iptv](https://github.com/doms9/iptv),
  [iprtl/m3u](https://github.com/iprtl/m3u) e
  [sportlive18/All-Playlist](https://github.com/sportlive18/All-Playlist)
  ganharam seeds `crawl`. Links encontrados ainda passam por allowlist,
  normalização e validação.
- [Free-TV/IPTV](https://github.com/Free-TV/IPTV) já era fonte e seed ativos;
  [glotovpa/Free-TV-IPTV](https://github.com/glotovpa/Free-TV-IPTV) é um fork
  do mesmo formato, portanto não foi duplicado.
- [m3u8-xtream-playlist](https://github.com/m3u8-xtream/m3u8-xtream-playlist)
  e [Easy-Web-TV-M3u8](https://github.com/zhangboheng/Easy-Web-TV-M3u8)
  referenciam principalmente iptv-org, já ingerido.

## Repositórios não ativados como fonte estática

| Origem | Motivo |
| --- | --- |
| [BBC HLS gist](https://gist.github.com/random-robbie/e56919b5603ecc87af885391e7331657) | Gist de 2016; URLs são históricas e sem manutenção de playlist. |
| [Mravuri96/IPTV-Player](https://github.com/Mravuri96/IPTV-Player) | Player web, não fornece feed independente documentado. |
| [Inside4ndroid/M3U-XCAPI-EPG-IPTV-Stremio](https://github.com/Inside4ndroid/M3U-XCAPI-EPG-IPTV-Stremio) | Integração de player/EPG e Xtream com configuração do usuário, não uma fonte pública. |
| [OMG-Premium-TV](https://github.com/mccoy88f/OMG-Premium-TV) | Add-on que consome M3U/EPG configurados pelo usuário; sem feed público próprio. |
| [pluto_tv_scraper](https://github.com/4v3ngR/pluto_tv_scraper) | Exige JWT renovado a cada 24 h e servidor local; uma URL estática no droplet expiraria. Candidato futuro a sidecar dedicado, não a `sources.txt`. |
| [rafikb/M3U_Manager-v3](https://github.com/rafikb/M3U_Manager-v3) | Gerenciador/validador de playlists, não um catálogo. |

## EPG

O EPG XMLTV de doms9 foi incluído por URL raw direta. O `epg.json` do BUG TV
não foi incluído porque o pipeline/Kodi consomem XMLTV. Os encurtadores de EPG
citados por iprtl e doms9 não foram usados: a URL raw é auditável, menos opaca
e não introduz um novo domínio de redirecionamento.
