# Acesso via iOS (iPad / iPhone) — sem macOS

O Streamworks não precisa de app nativo iOS nem de Xcode/macOS: o mesmo
renderer React do app Electron é servido como **PWA** pelo backend Python
(`control_room_server.py`) e roda no Safari. No iPad ele pode ser instalado
na Tela de Início e se comporta como app standalone (fullscreen, ícone
próprio, sem barra do navegador).

Alvo suportado e testado: iPad 6ª geração, iPadOS 17.7.11 (Safari), retrato
`768x1024` e paisagem `1024x768`. Ver `docs/ELECTRON_IPAD_RESPONSIVE_PLAN.md`.

---

## Início rápido

No Linux (máquina de desenvolvimento):

```bash
cd /home/bitter/iptv
./iptv-web
```

O script:

1. Instala dependências npm na primeira execução.
2. Compila o renderer (`app/out/renderer/`) se ainda não existir
   (`--build` força rebuild).
3. Sobe o `control_room_server.py` em `0.0.0.0:8472` e imprime a URL LAN.

No iPad/iPhone (mesma rede Wi-Fi), abra no **Safari**:

```
http://<IP-da-máquina>:8472/app/
```

Exemplo desta máquina: `http://192.168.15.19:8472/app/`

Para descobrir o IP a qualquer momento:

```bash
ip -4 route get 1.1.1.1 | grep -oP 'src \K[0-9.]+'
```

### Instalar como app (PWA)

No Safari do iPad: **Compartilhar → Adicionar à Tela de Início**.
O `manifest.webmanifest` define nome, ícone e modo standalone; o app abre
fullscreen sem UI do Safari.

Em Chromium (Android, desktop e ChromeOS), instalação promovida pelo navegador
exige um **contexto seguro**. `localhost` é seguro para desenvolvimento (inclusive
via `adb reverse`); para distribuir pela LAN ou Internet, publique `/app/` atrás
de HTTPS/reverse proxy. No HTTP da LAN o player continua funcional e o Safari
pode usar “Adicionar à Tela de Início”, mas Chrome não oferece instalação PWA.
Em contexto seguro, o service worker mantém o shell já visitado disponível
offline; catálogo e streams continuam intencionalmente network-first.

### Flags do launcher

| Comando | Efeito |
| ------- | ------ |
| `./iptv-web` | Sobe em `0.0.0.0:8472` (acessível na LAN) |
| `./iptv-web --build` | Força rebuild do renderer antes de subir |
| `./iptv-web --local` | Escuta só em `127.0.0.1` (sem acesso LAN) |
| `IPTV_WEB_PORT=9000 ./iptv-web` | Porta customizada |

---

## Acesso fora de casa (Tailscale)

O servidor confia em IPs do range CGNAT `100.64.0.0/10` (RFC 6598) e no ULA
IPv6 da Tailscale, então um iPad com Tailscale instalado acessa de qualquer
lugar:

```
http://100.120.92.69:8472/app/
```

(Substitua pelo IP Tailscale da máquina — `tailscale ip -4`.)

---

## Como o playback funciona no Safari

O `VideoPlayer.tsx` detecta o ambiente e escolhe a estratégia. No Safari/iPad:

1. **HLS nativo** falha em muitos streams IPTV (HEVC, áudio MP2, TS exótico).
2. O fallback usa o endpoint `/stream-transcode` do backend: `ffmpeg`
   converte para **H.264 + AAC em HLS segmentado**, formato que o Safari
   reproduz nativamente.
3. Streams MPEG-TS crus também passam pelo transcode (Safari não tem MSE
   para TS).

Consequências práticas:

- **`ffmpeg` precisa estar instalado** na máquina Linux — é ela quem
  transcodifica, não o iPad.
- Transcode consome CPU no host; múltiplos streams simultâneos no iPad
  multiplicam esse custo.
- O proxy `/hls-proxy` do backend resolve CORS e redirects (casos tipo
  XSPorts `.m3u8` → `.ts`), então o Safari nunca fala direto com a origem.

Referência completa: `docs/PLAYBACK.md`.

---

## Segurança

- O servidor escuta em `0.0.0.0`, mas **só aceita requests de IPs literais
  privados** (RFC 1918), loopback, link-local e ranges Tailscale — nomes DNS
  são rejeitados de propósito para bloquear DNS rebinding
  (`_is_trusted_client_host` em `src/control_room_server.py`).
- Endpoints de controle (play/stop, pipeline, config) exigem token. No modo
  web o token chega automaticamente via cookie `iptv_control_token`
  (HttpOnly, SameSite=Lax) no primeiro GET de `/app/`.
- Para fixar o token entre restarts: `IPTV_CONTROL_TOKEN=<valor> ./iptv-web`.

---

## Logs e diagnóstico

### Logs do servidor

O servidor registra inicialização e erros em stdout/stderr. Para registrar cada
request de API, proxy e transcode, ative `IPTV_LOG_REQUESTS=1`. Para rodar em
background com log em arquivo:

```bash
IPTV_LOG_REQUESTS=1 nohup ./iptv-web > data/control_room_server.log 2>&1 &
tail -f data/control_room_server.log
```

### Página de diagnóstico no iPad

```
http://<IP>:8472/app/diag.html
```

Página estática de diagnóstico servida junto com a PWA — útil para inspecionar
o ambiente do Safari (user agent, codecs suportados, conectividade) sem
DevTools, já que o iPad sem macOS não tem Web Inspector remoto.

### Estado do backend

```bash
curl http://127.0.0.1:8472/api/state
# {"ok": true, "mpv": {...}, "hls_proxy": true, "web_app": true}
```

`"web_app": true` confirma que o build do renderer foi encontrado em
`app/out/renderer/`.

### Console do Safari sem macOS

Sem Mac não há Web Inspector remoto. Alternativas:

1. `diag.html` (acima) para checks de ambiente.
2. Logs do lado servidor: com `IPTV_LOG_REQUESTS=1`, toda chamada de API,
   proxy e transcode aparece no log do `control_room_server`.
3. Testar a mesma URL num Chrome desktop com viewport 768x1024 (DevTools →
   device toolbar) reproduz o layout; playback difere (Chrome usa hls.js,
   Safari usa HLS nativo/transcode).

---

## Troubleshooting

| Sintoma | Causa provável | Correção |
| ------- | -------------- | -------- |
| Página não abre no iPad | IP errado ou redes diferentes | Confirmar mesmo Wi-Fi; `ip -4 route get 1.1.1.1` |
| Página não abre, rede ok | Firewall bloqueando 8472 | `ss -tln \| grep 8472` no host; liberar porta |
| 403 em endpoints | Acesso por hostname (DNS) em vez de IP | Usar IP literal na URL |
| `/app/` retorna 404 | Renderer não compilado | `./iptv-web --build` |
| Canal não toca, spinner infinito | Codec fora do suporte + transcode falhou | Checar `ffmpeg` instalado; ver log do servidor |
| Vídeo trava/buffering no transcode | CPU do host saturada | Um stream por vez; preferir canais H.264 |
| Lista de canais vazia | `functional.m3u` inexistente | `./iptv validate` ou usar aba Validar no próprio app |
| Token inválido após restart | Token regenerado a cada boot | Recarregar `/app/` (cookie novo) ou fixar `IPTV_CONTROL_TOKEN` |

---

## Limitações conhecidas (vs. Electron)

- Sem relay HLS→TS (`mpegts.js`): no browser o fallback pula direto para o
  transcode ffmpeg.
- Sem "Abrir no mpv" local ao iPad — o botão mpv toca na tela conectada ao
  host Linux (comportamento de controle remoto).
- Picture-in-Picture e AirPlay funcionam pelo `<video>` nativo do Safari,
  inclusive nos streams transcodificados.
