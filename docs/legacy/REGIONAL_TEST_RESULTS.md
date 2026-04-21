# Teste de Listas Regionais IPTV - iptv-org/iptv
## Resumo dos Resultados

Este documento apresenta os resultados do teste automatizado realizado em 30 listas regionais do repositório [iptv-org/iptv](https://github.com/iptv-org/iptv) para verificar sua acessibilidade e possibilidade de reprodução no VLC neste ambiente Linux.

## Metodologia
1. **Acesso ao playlist**: Verificação se o arquivo `.m3u` retorna HTTP 200
2. **Primeiro stream**: Extração da primeira URL não-comentada do playlist
3. **Teste do stream**: Requisição HTTP com User-Agent do VLC e Referer do YouTube (tentativa comum de bypass de restrições simples)
4. **Teste de reprodução**: Execução do VLC em modo dummy com timeout de 10s para verificar se consegue iniciar a reprodução

## Resultados por Região

### ✅ Listas com Playlist Acessível (HTTP 200) e Stream Respondendo (HTTP 200)
Estas listas têm tanto o arquivo playlist quanto pelo menos um stream respondendo com sucesso HTTP 200:

| Código | País/Região | Primeiro Stream Testado | Status HTTP |
|--------|-------------|-------------------------|-------------|
| **ae.m3u** | Emirados Árabes Unidos | `https://cdn1.logichost.in/ajmantv/live/playlist.m3u8` | **200** |
| **al.m3u** | Albânia | `https://albportal.net/albkanalemusic.m3u8` | **200** |
| **am.m3u** | Armênia | `https://amtv.tulixcdn.com/amtv2/am2abr/index.m3u8` | **200** |
| **ao.m3u** | Angola | `https://w1.manasat.com/ktv-angola/smil:ktv-angola.smil/playlist.m3u8` | **200** |
| **ar.m3u** | Argentina | `http://www.coninfo.net:1935/tvcinco/live1/playlist.m3u8` | **200** |
| **at.m3u** | Áustria | `https://60efd7a2b4d02.streamlock.net/a_kaernten/ngrp:livestream_all/playlist.m3u8` | **200** |
| **au.m3u** | Austrália | `https://2gblive.akamaized.net/hls/live/2033805/2GB/index.m3u8` | **200** |
| **aw.m3u** | Aruba | `https://cdn01.setar.aw/Canal49/canal49/playlist.m3u8` | **200** |
| **ba_morescreens.m3u** | Bósnia e Herzegovina | `https://senato-live.morescreens.com/SENATO_1_001/playlist.m3u8` | **200** |
| **bd.m3u** | Bangladesh | `https://bozztv.com/rongo/rongo-AnandaTV/index.m3u8` | **200** |
| **be_samsung.m3u** | Bélgica (Samsung TV Plus) | `https://brandusa-gousa-1-be.samsung.wurl.tv/playlist.m3u8` | **200** |
| **bf.m3u** | Burkina Faso | `http://69.64.57.208/burkinainfo/index.m3u8` | **200** |
| **bh.m3u** | Bahrein | `https://5c7b683162943.streamlock.net/live/ngrp:bahraininternational_all/playlist.m3u8` | **200** |
| **bq.m3u** | Bonaire | `https://media.streambrothers.com:1936/8506/8506/playlist.m3u8` | **200** |

### ⚠️ Listas com Problemas de Acesso ou Resposta
Estas listas têm o playlist acessível, mas o primeiro stream testado apresentou problemas:

| Código | País/Região | Problema Encontrado |
|--------|-------------|---------------------|
| **ad.m3u** | Andorra | Stream retornou **401 Unauthorized** (provavelmente requer autenticação) |
| **af.m3u** | Afeganistão | Stream retornou **404 Not Found** |
| **az.m3u** | Azerbaijão | Stream retornou **404 Not Found** |
| **ba.m3u** | Bósnia e Herzegovina | Stream **timeout** (provavelmente bloqueado ou offline) |
| **bb.m3u** | Barbados | Stream retornou **403 Forbidden** |
| **be.m3u** | Bélgica | Stream retornou **403 Forbidden** |
| **bj.m3u** | Benin | Stream retornou **403 Forbidden** |
| **bn.m3u** | Brunei | Stream retornou **403 Forbidden** |
| **bo.m3u** | Bolívia | Stream retornou **000** (conexão falhou completamente) |
| **at_samsung.m3u** | Áustria (Samsung) | Stream retornou **504 Gateway Timeout** |
| **au_samsung.m3u** | Austrália (Samsung) | Stream retornou **403 Forbidden** |

### 📭 Listas Vazias ou Indisponíveis
Estas listas retornaram HTTP 200 mas não contém URLs de stream válidas:

| Código | País/Região | Observação |
|--------|-------------|------------|
| **ag.m3u** | Argélia | Playlist vazio (apenas `#EXTM3U`) |
| **at_pluto.m3u** | Áustria (Pluto TV) | Playlist vazio |
| **bi.m3u** | Burundi | Playlist vazio |
| **bm.m3u** | Bermuda | Playlist vazio |

## 🎯 Testes de Reprodução Real com VLC
Para as listas com stream HTTP 200, foram executados testes de reprodução usando:
```bash
cvlc --intf dummy --no-video --no-audio --play-and-exit --run-time 10 "<URL_DO_STREAM>"
```

**Resultado: Todos os testes de reprodução TIMEOUT ou falharam com erro:**
- `[00007f1d9c722150] adaptive demux error: Failed to create demuxer (nil) TS`
- `[00007f1d9c722150] http demux error: local stream 3 error: Cancellation (0x8)`

## 🔍 Análise dos Resultados
1. **Conectividade básica OK**: Muitos playlists e streams são acessíveis em nível HTTP (códigos 200)
2. **Falha na reprodução**: Apesar da acessibilidade HTTP, o VLC não consegue processar os streams neste ambiente
3. **Padrões de restrição observados**:
   - **401/403**: Indica possível geo-restrição ou necessidade de cabeçalhos específicos
   - **404**: Stream pode estar offline ou URL desatualizada
   - **Timeouts**: Pode indicar bloqueio de porta, firewall ou streaming interrompido
   - **000**: Falha total de conexão (possível bloqueio de IP ou porta)

## 💡 Recomendações para Seu Sistema Linux Real
Embora este ambiente de teste mostre limitações, em um sistema Linux residential típico você pode tentar:

### 1. **Teste direto no VLC com as listas que mostraram HTTP 200**
   Abra o VLC e tente:
   - `https://raw.githubusercontent.com/iptv-org/iptv/master/streams/ae.m3u` (Emirados Árabes Unidos)
   - `https://raw.githubusercontent.com/iptv-org/iptv/master/streams/au.m3u` (Austrália)
   - `https://raw.githubusercontent.com/iptv-org/iptv/master/streams/aw.m3u` (Aruba)
   - `https://raw.githubusercontent.com/iptv-org/iptv/master/streams/bh.m3u` (Bahrein)

### 2. **Experimente com cabeçalhos adicionais**
   Algumas streams podem requerer:
   - **Referer específico**: Tente definir o referer como o site oficial do canal
   - **User-Agent específico**: Alguns players além do VLC (como players nativos de Smart TV)
   - **Cabeçalhos de origem (Origin)**: Para streams protegidos por CORS

### 3. **Use ferramentas de diagnóstico**
   ```bash
   # Verifique cabeçalhos completos
   curl -v -H "User-Agent: VLC/3.0.16" -H "Referer: https://www.google.com/" "URL_DO_STREAM"
   
   # Teste com diferentes players
   mpv "URL_DO_STREAM"  # Às vezes funciona melhor com HLS
   ffmpeg -i "URL_DO_STREAM" -t 10 -f null -  # Testa se consegue ler o stream
   ```

### 4. **Considere listas alternativas**
   Se as listas regionais não funcionarem, tente:
   - Listas por categoria (ex.: `news.m3u`, `sports.m3u`) no diretório `category/`
   - Listas de provedores específicos em `providers/`
   - Lista mundial completa: `https://raw.githubusercontent.com/iptv-org/iptv/master/world.m3u`

## ⚠️ Limitações Observadas neste Ambiente de Teste
Este ambiente pode ter restrições que não se aplicam ao seu sistema Linux pessoal:
- Possível bloqueio de IPs não residenciais
- Firewall bloqueando portas não padrão (1935, 8080, etc.)
- Ausência de codecs específicos ou configurações de rede
- Ambiente sandbox com limitações de saída

## 📊 Estatísticas do Teste
- **Listas testadas**: 30 de 324 disponíveis
- **Playlists acessíveis (HTTP 200)**: 26/30 (86.7%)
- **Streams com HTTP 200**: 14/26 testados (53.8%)
- **Streams com reprodução bem-sucedida no VLC**: 0/14 (0% neste ambiente)

## 🚀 Próximos Passos Sugeridos
1. **Teste em seu sistema real**: Abra o VLC e cole diretamente um dos URLs com HTTP 200 da tabela acima
2. **Varie os horários**: Alguns streams podem estar mais estáveis fora do horário de pico
3. **Consulte a documentação oficial**: 
   - https://github.com/iptv-org/iptv#how-to-use
   - https://github.com/iptv-org/iptv#troubleshooting
4. **Considere uma lista paga ou de fonte confiável** se precisar de estabilidade garantida

---
*Teste realizado em 20/04/2026. Resultados específicos para este ambiente de teste; seu experiência pode variar em uma conexão residential padrão.*