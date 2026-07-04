# Commit notes — playback HLS/MPEG-TS no app Electron

## Commit sugerido

`fix(app): estabilizar playback HLS live no Electron`

## Resumo executivo

Corrige regressões de playback no app Streamworks Electron/React para fontes live que funcionavam no `mpv`, mas falhavam no player embutido. A mudança cobre três classes reais:

- URLs `.m3u8` que redirecionam para MPEG-TS contínuo (`XSports`).
- HLS/HEVC que precisa preservar o pipeline de vídeo acelerado no Electron (`Cazé TV FHD`).
- HLS com H.264 + áudio MP2, incompatível com o pipeline Chromium/hls.js/mpegts.js (`Band Sports 1080p`).

## Causa raiz

1. O probe anterior não preservava a URL final de redirects. Quando uma URL HLS redirecionava para `.ts`, o renderer continuava tentando abrir `hls.js` sobre bytes MPEG-TS.
2. O proxy `iptv://stream` podia chamar `arrayBuffer()` em streams binários infinitos ao tentar detectar manifest HLS, gerando timeout/spinner infinito.
3. O player marcava HLS/MPEG-TS como “playing” cedo demais, antes de haver frame real (`loadeddata`), produzindo falsos positivos e tela preta.
4. Band Sports usa áudio MP2 dentro de HLS TS. `mpv` suporta isso; Chromium/MSE, hls.js e mpegts.js não estabilizam de forma confiável. O fallback precisa converter o áudio para AAC.
5. Desabilitar GPU para silenciar warnings Vulkan/Wayland quebra/degrada fontes como HLS/HEVC. A correção mantém GPU e desabilita apenas Vulkan/surface problemáticos.

## Mudanças principais

### Main process Electron

Arquivo: `app/src/main/index.ts`

- Mantém flags Linux/Wayland compatíveis com vídeo acelerado:
  - `disable-vulkan`
  - `disable-vulkan-surface`
  - `disable-gpu-memory-buffer-video-frames`
- Adiciona fallback robusto de exibição de janela.
- Reescreve o probe de streams com `net.request` para resolver headers rapidamente, seguir redirects e retornar `finalUrl`.
- Evita `arrayBuffer()` em streams binários infinitos no proxy `iptv://stream`.
- Adiciona relay HLS→TS:
  - `iptv://stream?mode=hls-ts&url=...`
- Adiciona fallback com `ffmpeg`:
  - `iptv://stream?mode=hls-transcode&url=...`
  - copia vídeo (`-c:v copy`)
  - converte áudio para AAC (`-c:a aac`)
  - entrega MP4 fragmentado (`-movflags frag_keyframe+empty_moov+default_base_moof -f mp4`)

### Renderer React

Arquivo: `app/src/renderer/src/components/VideoPlayer.tsx`

- Usa `finalUrl` do probe para trocar o tipo efetivo do stream quando a origem redireciona.
- Considera HLS/MPEG-TS estável apenas após `loadeddata`.
- Adiciona timeouts de startup para HLS, MPEG-TS e player nativo.
- Implementa cadeia de fallback para HLS:
  1. `hls.js`
  2. relay HLS→TS com `mpegts.js`
  3. transcode com ffmpeg para MP4 fragmentado e player nativo

### API client e tipos

Arquivos:

- `app/src/renderer/src/api/client.ts`
- `app/src/renderer/src/types/index.ts`

Mudanças:

- adiciona `hlsTsProxyUrl()`;
- adiciona `hlsTranscodeProxyUrl()`;
- adiciona `finalUrl?: string` em `StreamProbeResult`.

### Testes

Arquivo: `app/src/renderer/src/components/VideoPlayer.test.tsx`

- Atualiza testes para `loadeddata` como critério de playback real.
- Adiciona/registra caminho de fallback HLS fatal → relay HLS→TS.
- Adiciona cobertura para `finalUrl` `.ts` sobrescrevendo URL original `.m3u8`.

### Documentação

Arquivos:

- `docs/PLAYBACK.md`
- `README.md`
- `CLAUDE.md`
- `COMMIT_NOTES.md`

Mudanças:

- documenta arquitetura do player, protocolo `iptv://stream`, fallbacks, casos reais e validação;
- atualiza o README com referência ao documento de playback;
- atualiza o CLAUDE.md com regras de engenharia para futuras alterações no app Electron.

## Validação executada

Comandos executados durante o desenvolvimento:

```bash
cd app
npm run typecheck
npm run test:unit -- --run src/renderer/src/components/VideoPlayer.test.tsx
npm run test:unit
npm run build
```

Resultados relevantes:

- TypeScript: passou.
- Unit tests específicos do `VideoPlayer`: 52/52 passaram.
- Suite unitária completa do app: 16 arquivos, 88 testes passaram.
- Build Electron/Vite: passou.

Smokes reais executados:

- `ffprobe` no Band Sports confirmou:
  - vídeo H.264 1920x1080;
  - áudio MP2 48 kHz stereo.
- `ffmpeg` com saída MP4 fragmentada gerou bytes iniciando por `ftypiso5`.
- Smoke via Electron/CDP no endpoint `hls-transcode` do Band Sports:
  - `loadedmetadata`, `loadeddata`, `canplay`, `playing`;
  - `readyState=4`;
  - `videoWidth=1920`;
  - `videoHeight=1080`;
  - sem erro de mídia.
- Smoke `./iptv-app`: backend local respondeu OK.
- Confirmação manual do usuário: XSports, Cazé TV e Band Sports funcionaram.

Após editar documentação, reexecutar verificação fresca antes do commit/push:

```bash
cd app
npm run typecheck
npm run test:unit
npm run build
cd ..
./iptv-app
```

## Segurança e privacidade

- Nenhum segredo, token, cookie ou credencial foi adicionado.
- O protocolo `iptv://stream` continua validando upstream via `safeHttpUrl`, aceitando apenas `http:`/`https:`.
- O fallback `ffmpeg` usa `spawn()` com lista de argumentos, sem shell interpolation.
- Não stagear `.env`, logs locais, caches, `data/`, `playlists/` ou `app/out/`.

## Riscos conhecidos

- O fallback `hls-transcode` exige `ffmpeg` instalado localmente.
- O fallback com `ffmpeg` consome CPU para transcodificar áudio, mas preserva vídeo por copy; custo é baixo para H.264 1080p com áudio MP2.
- Warnings Vulkan/Wayland ainda podem aparecer no stderr do Electron. Eles são menos críticos que quebrar decode/renderização por `--disable-gpu`.

## Comandos de commit/push planejados

```bash
git add \
  README.md \
  CLAUDE.md \
  COMMIT_NOTES.md \
  docs/PLAYBACK.md \
  app/src/main/index.ts \
  app/src/renderer/src/api/client.ts \
  app/src/renderer/src/components/VideoPlayer.tsx \
  app/src/renderer/src/components/VideoPlayer.test.tsx \
  app/src/renderer/src/types/index.ts

git commit -F /tmp/streamworks-playback-commit-message.txt
git push origin main
```
