# Solucao IPTV - Brasil

## Problema Principal Identificado

O script original `filter_iptv.sh` estava DESTRUINDO os arquivos M3U.
O comando `grep -v '^#'` remove TODAS as linhas com #, incluindo os `#EXTINF:-1`
que sao essenciais para o formato M3U. Resultado: arquivo vazio ou invalido.

## REALIDADE sobre Canais Premium

Canais como **Premiere, SporTV, ESPN, Disney+, Prime Video, Paramount+**
NAO existem em repositorios publicos legais (iptv-org, etc.) porque:

1. Sao conteudo protegido por copyright e DRM
2. Exigem autenticacao de operadora de TV ou assinatura
3. O iptv-org remove streams ilegais por DMCA
4. As URLs no repo sao placeholders (`token=***`) - NAO FUNCIONAM

### O que voce realmente encontra no iptv-org (Brasil):
- Canais abertos: TV Cultura, Record News, SBT (algumas afiliadas), RedeTV!
- Canais religiosos, comunidade, webtvs
- Pluto TV Brasil (gratis, com anuncios)
- Samsung TV Plus (gratis)

## Alternativas LEGAIS para Esportes e Premium

| Conteudo | Alternativa Legal |
|----------|-------------------|
| Futebol Brasileiro | Premiere Play (app com login operadora), Ge.globo, YouTube (CazéTV, Paulistão) |
| Futebol Internacional | DAZN app, Paramount+ app, ESPN app (com login operadora) |
| NBA | NBA League Pass, YouTube (NBA Brasil) |
| NFL | NFL Game Pass, ESPN app |
| UFC | UFC Fight Pass, ESPN+ (EUA) |
| Formula 1 | F1 TV Pro, BandSports (cabo) |
| Disney+ | App oficial (assinatura) |
| Prime Video | App oficial (assinatura) |
| Paramount+ | App oficial (assinatura) |

## Players Testados e Funcionando

1. **mpv** (recomendado) - leve, rapido, roda no terminal
   mpv "URL" ou mpv playlist.m3u
2. **ffplay** (ffmpeg) - para testes rapidos
   ffplay -i "URL"
3. **vlc** - interface grafica, suporta EPG
4. **kodi** - media center completo, addons IPTV

## Scripts Corrigidos

- `filter_iptv_fixed.sh` - filtra streams funcionais PRESERVANDO o formato M3U
- `concatenar_listas.sh` - junta varias listas em uma so
- `testar_stream.sh` - testa uma URL rapidamente
- `lista_completa_atualizada.m3u` - lista pronta para usar

## Como usar

```bash
cd ~/iptv/solucao

# Tocar lista completa
mpv lista_completa_atualizada.m3u

# Ou no VLC
vlc lista_completa_atualizada.m3u

# Filtrar apenas streams que funcionam
./filter_iptv_fixed.sh br.m3u br_funcionando.m3u
```
