# Busca reversa de fontes a partir do catálogo — 2026-08-11

## Método

A busca partiu de fontes já configuradas: foram inspecionadas as árvores Git
(`git ls-tree`) e os READMEs dos repositórios de origem. Links de playlist
foram normalizados para URLs raw, comparados com `config/sources.txt` e
baixados diretamente do droplet. Isto encontrou variantes e catálogos que os
repositórios atuais publicam, não apenas resultados de busca textual.

As métricas abaixo são o tamanho e o número de `#EXTINF` no download de
2026-08-11; não são uma alegação de que os streams internos funcionam.

## Candidatos que responderam

| Origem atual → origem derivada | URL direta candidata | Resultado no droplet | Observação |
| --- | --- | ---: | --- |
| [Zaman Topu / BUG TV](https://github.com/Zaman-Topu/Ip-tv-Collection) → Geo | `https://raw.githubusercontent.com/Zaman-Topu/Ip-tv-Collection/main/FINAL_IPTV_GEO.m3u` | 200; 364 KB; 1.618 | Recorte geográfico além da lista `ACTIVE` já configurada. |
| BUG TV → Complete | `https://raw.githubusercontent.com/Zaman-Topu/Ip-tv-Collection/main/FINAL_IPTV_COMPLETE.m3u` | 200; 4,1 MB; 19.330 | Superset ativo+inativo; alto potencial de duplicação, mas solicitado para teste amplo. |
| [doms9/iptv](https://github.com/doms9/iptv) → TV | `https://raw.githubusercontent.com/doms9/iptv/refs/heads/default/M3U8/TV.m3u8` | 200; 160 KB; 344 | Variante específica do mesmo repositório que já fornece `base`. |
| doms9 → events | `https://raw.githubusercontent.com/doms9/iptv/refs/heads/default/M3U8/events.m3u8` | 200; 108 KB; 163 | Lista de eventos separada. |
| [Paradise-91/ParaTV](https://github.com/Paradise-91/ParaTV) → padrão | `https://raw.githubusercontent.com/Paradise-91/ParaTV/main/playlists/paratv/main/paratv.m3u` | 200; 146 KB; 445 | Mesmo número de entradas de `paratv-highest`, mas com variantes de URL diferentes. |
| [miyasatojp/L2019](https://github.com/miyasatojp/L2019) → Hermes | `https://raw.githubusercontent.com/miyasatojp/L2019/master/Hermes.m3u` | 200; 628 B; 1 | Complemento mínimo ao Gardenol. |
| [YanG-1989/m3u](https://github.com/YanG-1989/m3u) → Live | `https://live.yang-1989.eu.org/Live.m3u` | 200; 42 KB; 258 | Link publicado pelo README; host novo, exigirá allowlist se promovido. |
| YanG → Migu | `https://raw.githubusercontent.com/YanG-1989/m3u/main/Migu.m3u` | 200; 14 KB; 45 | Lista adicional no mesmo repositório cujo `Gather` já é usado. |
| [Romaxa55/world_ip_tv](https://github.com/Romaxa55/world_ip_tv) → índice | `https://romaxa55.github.io/world_ip_tv/output/index.m3u` | 200; 2,9 MB; 14.197 | Rollup de todos os recortes por país/estado que o repositório publica. |
| [cs3306/IPTV-Sources](https://github.com/cs3306/IPTV-Sources) → [zbefine/iptv](https://github.com/zbefine/iptv) | `https://raw.githubusercontent.com/zbefine/iptv/main/iptv.m3u` | 200; 137 KB; 1.286 | Repositório referenciado diretamente pelo README de uma fonte já ativa. |
| cs3306 → [wwb521/live](https://github.com/wwb521/live) | `https://raw.githubusercontent.com/wwb521/live/main/tv.m3u` | 200; 17 KB; 140 | Mesmo caminho de descoberta reversa. |
| [John4787/IPTV](https://github.com/John4787/IPTV) → World mais recente | `https://raw.githubusercontent.com/John4787/IPTV/main/World%20-%20August%209.m3u` | 200; 52 KB; 189 | A fonte configurada usa um nome datado antigo; a árvore atual contém variantes posteriores. Nome rotativo: não é URL permanente. |
| [yIsus-mEx/Sports.M3U8](https://github.com/yIsus-mEx/Sports.M3U8) → Roxie datado | `https://raw.githubusercontent.com/yIsus-mEx/Sports.M3U8/main/Roxie.10.08.2026.m3u8` | 200; 3 KB; 6 | Snapshot datado; útil para teste, mas inferior ao nome estável `Roxie.m3u8`. |

## Links encontrados que não são candidatos úteis agora

| Origem | Resultado | Decisão |
| --- | --- | --- |
| [joevess/IPTV](https://github.com/joevess/IPTV) `m3u/iptv.m3u` e `m3u/home.m3u` | Ambos responderam 200, porém tinham apenas 8 bytes e zero `#EXTINF`. | Não promover. |
| yIsus `TVTVHD.10.08.2026.m3u8` | 200, 7 bytes e zero entradas. | Não promover. |
| BUG TV `FINAL_IPTV_DEAD.m3u` | A própria árvore o identifica como coleção morta. | Manter apenas como pista de análise, não como fonte. |
| ParaTV filtros `raw`, `id_off`, `logo_off`, etc. | São projeções da mesma playlist, não novas origens. | Usar só a variante padrão/maior resolução para evitar multiplicação de duplicatas. |
| `cs3306` arquivos em `data/sources/` | São snapshots com carimbo de execução, não endpoints estáveis. | Usar os repositórios de origem indicados pelo README, não esses arquivos. |

## Outros caminhos derivados

- A árvore de ParaTV também publica listas por grupo e país e um catálogo
  Samsung TV Plus por país. Elas podem ser usadas para recuperar lacunas de
  país, mas são recortes do mesmo grafo de streams.
- A árvore de `iprtl/m3u` contém recortes por canal (`Streams/`), além de
  `Freetv.m3u` e `Pluto.m3u` já configurados.
- `doms9` oferece ainda `TV.xml`, já configurado como XMLTV.
- O README de `cs3306/IPTV-Sources` também aponta para `Guovin/TV`; a árvore
  atual não expõe uma playlist M3U/MPD/XML direta, portanto não foi promovido.

## Próximo lote sugerido

Os 13 candidatos que responderam foram acrescentados ao lote pendente, com
`live.yang-1989.eu.org` e `romaxa55.github.io` acrescentados à allowlist. O
launcher de full-validation lê esse staging somente depois de o pipeline diário
atual liberar o lock; portanto a execução exaustiva os testará junto com as
fontes já enfileiradas.
