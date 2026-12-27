import { net, session } from "electron";
import { spawn, execFile } from "child_process";
import { existsSync } from "fs";
import { pushLog, safeHttpUrl } from "./runtime";
import { Readable } from "node:stream";
import { PlaybackContexts, UPSTREAM_HEADERS, upstreamHeaders, sanitizePlaybackHeaders,
  rewriteHlsManifest, resolveSegmentUrl, ffmpegHeaderLines,
} from "./playbackHeaders";
import type { PlaybackHeaders } from "./playbackHeaders";
import { createStreamGate } from "./streamGate";
import { createOriginHlsNegotiator, isReconnectableLive, reconnectingLiveBody, type ReopenUpstream } from "./liveRelay";
import {
  DAMAGED_VIDEO_PROBE_SECONDS,
  damageProbeArgs,
  audioTracks,
  needsVideoReencode,
} from "./damagedVideo";

const STREAM_PROBE_TIMEOUT_MS = 8000;
let cachedFfmpegPath: string | null | undefined;
const playbackContexts = new PlaybackContexts();

function parseHlsLines(manifest: string): string[] {
  return manifest
    .split("\n")
    .map((line) => line.trim())
    .filter((line) => line.length > 0);
}

// Chromium descarta Cookie em redirects automáticos. Cada salto recebe o
// contexto declarado, sem compartilhar cookies pela session do renderer.
async function fetchUpstream(url: string, headers: PlaybackHeaders, signal?: AbortSignal): Promise<Response> {
  let current = url;
  for (let hop = 0; hop <= 8; hop++) {
    const result = await new Promise<Response | string>((resolve, reject) => {
      const req = net.request({ url: current, redirect: "manual", useSessionCookies: !headers.Cookie, referrerPolicy: headers.Referer ? "unsafe-url" : undefined });
      const abort = () => { cleanup(); req.abort(); };
      const cleanup = () => signal?.removeEventListener("abort", abort);
      // ClientRequest é Writable: close pode ocorrer após enviar o GET,
      // enquanto a resposta ainda é infinita. O cleanup pertence à resposta.
      req.on("error", (error) => { cleanup(); reject(error); });
      if (signal?.aborted) { reject(new Error("Upstream aborted")); req.abort(); return; }
      signal?.addEventListener("abort", abort, { once: true });
      for (const [name, value] of Object.entries(headers)) req.setHeader(name, value);
      req.on("redirect", (_status, _method, redirectUrl) => {
        const next = safeHttpUrl(redirectUrl);
        cleanup();
        if (next) resolve(next);
        else reject(new Error("Unsupported upstream redirect"));
        req.abort();
      });
      req.on("response", (incoming) => {
        const source = incoming as unknown as Readable;
        source.on("end", cleanup);
        source.on("close", cleanup);
        source.on("error", cleanup);
        const responseHeaders = new Headers();
        for (const [name, value] of Object.entries(incoming.headers)) {
          responseHeaders.set(name, Array.isArray(value) ? value.join(", ") : value);
        }
        const upstream = new AbortController();
        upstream.signal.addEventListener("abort", abort, { once: true });
        const nullBody = [204, 205, 304].includes(incoming.statusCode);
        if (nullBody) source.resume();
        const body = nullBody ? null : abortableBody(Readable.toWeb(source) as ReadableStream<Uint8Array>, upstream);
        const response = new Response(body, { status: incoming.statusCode, headers: responseHeaders });
        // Guarda a URL real para resolver os caminhos relativos do HLS.
        Object.defineProperty(response, "url", { value: current });
        resolve(response);
      });
      req.end();
    });
    if (typeof result !== "string") return result;
    current = result;
  }
  throw new Error("Too many upstream redirects");
}

async function fetchUpstreamText(url: string, headers: PlaybackHeaders): Promise<string> {
  const resp = await fetchUpstream(url, headers);
  return resp.text();
}

function pickHlsVariant(manifest: string, baseUrl: string): string {
  const lines = parseHlsLines(manifest);
  let pendingBandwidth = -1;
  let bestBandwidth = -1;
  let bestUrl = "";

  for (const line of lines) {
    if (line.startsWith("#EXT-X-STREAM-INF")) {
      const match = /(?:^#EXT-X-STREAM-INF:|,)BANDWIDTH=(\d+)/.exec(line);
      pendingBandwidth = match ? Number(match[1]) : 0;
      continue;
    }
    if (line.startsWith("#")) continue;
    if (pendingBandwidth >= 0) {
      if (pendingBandwidth >= bestBandwidth) {
        bestBandwidth = pendingBandwidth;
        bestUrl = resolveSegmentUrl(line, new URL(baseUrl));
      }
      pendingBandwidth = -1;
    }
  }

  return bestUrl || baseUrl;
}

function parseHlsTargetDuration(manifest: string): number {
  const match = /^#EXT-X-TARGETDURATION:(\d+)/m.exec(manifest);
  return match ? Math.max(1, Number(match[1])) : 6;
}

function parseHlsSegments(manifest: string, baseUrl: string): string[] {
  const base = new URL(baseUrl);
  return parseHlsLines(manifest)
    .filter((line) => !line.startsWith("#"))
    .map((line) => resolveSegmentUrl(line, base));
}

async function createHlsTsRelayResponse(targetUrl: string, headers: PlaybackHeaders): Promise<Response> {
  let mediaUrl = targetUrl;
  const initialManifest = await fetchUpstreamText(targetUrl, headers);
  if (initialManifest.includes("#EXT-X-STREAM-INF")) {
    mediaUrl = pickHlsVariant(initialManifest, targetUrl);
  }

  const sent = new Set<string>();
  let cancelled = false;
  const gate = createStreamGate<Uint8Array>();
  const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

  const body = new ReadableStream<Uint8Array>({
    async start(controller) {
      gate.attach(controller);
      let failures = 0;
      try {
        while (!cancelled) {
          let manifest: string;
          try {
            manifest = await fetchUpstreamText(mediaUrl, headers);
            failures = 0;
          } catch (err) {
            // Uma playlist que falha uma vez não encerra o live; o player
            // ainda tem buffer para cobrir alguns segundos de retentativa.
            if (++failures > 5) throw err;
            await sleep(1000 * failures);
            continue;
          }
          const targetDuration = parseHlsTargetDuration(manifest);
          const segments = parseHlsSegments(manifest, mediaUrl);
          const pending = segments.filter((segment) => !sent.has(segment));
          const batch = sent.size === 0 ? pending.slice(-2) : pending;

          for (const segment of batch) {
            if (cancelled) break;
            sent.add(segment);
            try {
              const resp = await fetchUpstream(segment, headers);
              if (!resp.ok) continue;
              gate.enqueue(new Uint8Array(await resp.arrayBuffer()));
            } catch {
              // segmento perdido vira um salto curto; o gap é pulado no renderer
            }
          }

          if (manifest.includes("#EXT-X-ENDLIST")) break;
          await sleep(Math.max(1000, targetDuration * 500));
        }
        gate.close();
      } catch (err) {
        gate.error(err);
      }
    },
    cancel() {
      cancelled = true;
      gate.release();
    },
  });

  return new Response(body, {
    status: 200,
    headers: {
      "Access-Control-Allow-Origin": "*",
      "Content-Type": "video/mp2t",
    },
  });
}

async function findFfmpegPath(): Promise<string | null> {
  if (cachedFfmpegPath !== undefined) return cachedFfmpegPath;

  const candidates = ["/usr/bin/ffmpeg", "/bin/ffmpeg", "/usr/local/bin/ffmpeg"];
  for (const candidate of candidates) {
    if (existsSync(candidate)) {
      cachedFfmpegPath = candidate;
      return candidate;
    }
  }

  cachedFfmpegPath = await new Promise<string | null>((resolve) => {
    execFile("which", ["ffmpeg"], (err, stdout) => {
      const found = stdout.toString().trim();
      resolve(err || !found ? null : found);
    });
  });
  return cachedFfmpegPath;
}

let liveRate: Promise<string[]> | undefined;

/**
 * Limita a leitura do MPEG-TS ao vivo a 4x. `reconnect_at_eof` reabre a origem
 * sem pausa, e um painel que responde com um clipe curto ("canal fora do ar")
 * recebia centenas de pedidos por segundo. O FFmpeg 4 não tem a opção.
 */
function liveRateArgs(ffmpegPath: string): Promise<string[]> {
  liveRate ??= new Promise((resolve) => {
    execFile(ffmpegPath, ["-hide_banner", "-h", "long"], { timeout: 5000, maxBuffer: 4 << 20 }, (_err, stdout) => {
      resolve(String(stdout).includes("-readrate") ? ["-readrate", "4"] : []);
    });
  });
  return liveRate;
}

/**
 * Roda a janela de diagnóstico e diz se o vídeo precisa ser recodificado.
 *
 * Best-effort: qualquer falha responde `false` e mantém o caminho barato
 * (`-c:v copy`). Um diagnóstico que trava não pode segurar o fallback.
 */
async function probeVideoReencode(
  ffmpegPath: string,
  targetUrl: string,
  headerLines: string,
  userAgent: string,
): Promise<{ reencode: boolean; duration: number | null; audio: ReturnType<typeof audioTracks> }> {
  return new Promise((resolve) => {
    let stderr = "";
    let settled = false;
    const finish = (damaged: boolean) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      try { probe.kill("SIGKILL"); } catch { /* já encerrado */ }
      const match = /Duration: (\d+):(\d+):(\d+(?:\.\d+)?)/.exec(stderr);
      const duration = match ? Number(match[1]) * 3600 + Number(match[2]) * 60 + Number(match[3]) : null;
      resolve({ reencode: damaged, duration, audio: audioTracks(stderr) });
    };
    const probe = spawn(
      ffmpegPath,
      damageProbeArgs(targetUrl, headerLines, userAgent),
      { stdio: ["ignore", "ignore", "pipe"] },
    );
    // Teto duro: origem que nunca responde não pode adiar o fallback para sempre.
    const timer = setTimeout(() => finish(false), DAMAGED_VIDEO_PROBE_SECONDS * 4000);
    probe.stderr?.on("data", (chunk: Buffer) => { stderr += chunk.toString("utf-8"); });
    probe.on("error", () => finish(false));
    probe.on("close", () => finish(needsVideoReencode(stderr)));
  });
}

async function createHlsTranscodeResponse(targetUrl: string, headers: PlaybackHeaders, startMs: number, audio: number, metadata: boolean, signal: AbortSignal): Promise<Response> {
  const ffmpegPath = await findFfmpegPath();
  if (!ffmpegPath) {
    return new Response("ffmpeg não encontrado para transcodificar áudio incompatível", { status: 503 });
  }

  const headerLines = ffmpegHeaderLines(headers);

  // Este é o último recurso: hls.js e o relay TS já falharam. Se o vídeo chega
  // corrompido da origem, `-c:v copy` propaga o defeito e o Chromium devolve
  // MEDIA_ERR_DECODE — o fallback falharia pelo mesmo motivo do caminho direto.
  const diagnostic = startMs ? null : await probeVideoReencode(ffmpegPath, targetUrl, headerLines, headers["User-Agent"]);
  if (metadata) {
    return Response.json({ duration: diagnostic?.duration, audio: diagnostic?.audio }, { headers: { "Access-Control-Allow-Origin": "*" } });
  }
  if (signal.aborted) return new Response(null, { status: 499 });
  // A cópia após -ss inclui o GOP anterior. Descarte-o para respeitar o destino.
  const reencode = startMs > 0 || diagnostic?.reencode;
  const videoArgs = reencode
    ? ["-c:v", "libx264", "-preset", "veryfast", "-b:v", "2M", "-maxrate", "2.5M",
       "-bufsize", "4M", "-profile:v", "high", "-pix_fmt", "yuv420p"]
    : ["-c:v", "copy"];
  if (reencode) {
    pushLog("main", "[ffmpeg] convertendo vídeo para H.264", "info");
  }

  const liveTs = /\.(ts|m2ts|mpegts)($|\?)/i.test(new URL(targetUrl).pathname)
    ? ["-reconnect_streamed", "1", "-reconnect_at_eof", "1", ...await liveRateArgs(ffmpegPath)]
    : [];
  const child = spawn(
    ffmpegPath,
    [
      "-hide_banner",
      "-loglevel", "warning",
      // Input MPEG-TS de IPTV costuma vir com PTS faltante e frames AAC
      // truncados; sem isto o re-codificador (-c:a aac) morre em exit 255.
      // Sem o índice do MKV, -ss pode ler minutos de vídeo pela rede
      // antes de alcançar o primeiro quadro solicitado.
      "-fflags", startMs ? "+discardcorrupt+genpts+igndts" : "+discardcorrupt+genpts+igndts+ignidx",
      "-err_detect", "ignore_err",
      "-user_agent", headers["User-Agent"],
      "-headers", `${headerLines}\r\n`,
      // Origem live que fecha a conexão não pode encerrar o fMP4 do player.
      // reconnect_at_eof só vale para TS live: em HLS refaria cada segmento e
      // num arquivo (mp4/mkv) reabriria o VOD em loop infinito no fim.
      // reconnect_streamed segue a mesma regra: em lista HLS sem Content-Length
      // o FFmpeg a pediria de novo sem pausa.
      "-reconnect", "1", "-reconnect_delay_max", "5",
      ...liveTs,
      ...(startMs ? ["-ss", (startMs / 1000).toFixed(3)] : []),
      "-i", targetUrl,
      "-map", "0:v:0",
      "-map", `0:a:${audio}?`,
      ...videoArgs,
      "-c:a", "aac",
      "-b:a", "128k",
      "-movflags", "frag_keyframe+empty_moov+default_base_moof",
      "-f", "mp4",
      "pipe:1",
    ],
    { stdio: ["ignore", "pipe", "pipe"] },
  );

  child.stderr?.on("data", (chunk: Buffer) => {
    const text = chunk.toString("utf-8").trim();
    if (text) pushLog("main", `[ffmpeg] ${text}`, "warn");
  });

  // ffmpeg segue drenando stdout depois que o consumidor cancela; sem o portão,
  // o enqueue tardio roda dentro de um handler síncrono de socket e derruba o
  // main process com ERR_INVALID_STATE.
  const gate = createStreamGate<Uint8Array>();

  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      gate.attach(controller);
      child.stdout?.on("data", (chunk: Buffer) => gate.enqueue(new Uint8Array(chunk)));
      child.stdout?.on("end", () => gate.close());
      child.stdout?.on("error", (err: Error) => gate.error(err));
      child.on("error", (err: Error) => gate.error(err));
      child.on("close", (code) => {
        if (code && code !== 0) pushLog("main", `[ffmpeg] transcode exited with code ${code}`, "warn");
        gate.close();
      });
    },
    cancel() {
      gate.release();
      if (!child.killed) child.kill("SIGTERM");
    },
  });

  return new Response(body, {
    status: 200,
    headers: {
      "Access-Control-Allow-Origin": "*",
      "Content-Type": "video/mp4",
    },
  });
}

// Mantém o probe como fallback para respostas sem URL final. O transporte
// controlado já conserva a base real, inclusive os headers em cada redirect.
async function resolveFinalUrl(url: string, headers: PlaybackHeaders): Promise<string> {
  return (await probeStream(url, headers)).finalUrl || url;
}

// ── iptv:// protocol handler (native Electron, usa net.request) ─────────────

function abortableBody(
  source: ReadableStream<Uint8Array> | null,
  upstream: AbortController,
): ReadableStream<Uint8Array> | null {
  if (!source) return null;
  const reader = source.getReader();
  return new ReadableStream<Uint8Array>({
    async pull(controller) {
      try {
        const next = await reader.read();
        if (next.done) controller.close();
        else controller.enqueue(next.value);
      } catch (err) {
        controller.error(err);
      }
    },
    cancel(reason) {
      upstream.abort(reason);
    },
  });
}

export function setupIptvProtocol(): void {
  session.defaultSession.protocol.handle("iptv", async (request) => {
    let targetUrl: string;
    let context: string | undefined;
    let headers = upstreamHeaders({});
    try {
      const parsed = new URL(request.url);
      context = parsed.searchParams.get("context") || undefined;
      if (context) {
        const specific = playbackContexts.get(context);
        if (!specific) return new Response("Unknown playback context", { status: 403 });
        headers = upstreamHeaders(specific);
      }
      const urlParam = parsed.searchParams.get("url");
      if (!urlParam)
        return new Response("Missing url parameter", { status: 400 });
      const safeUrl = safeHttpUrl(urlParam);
      if (!safeUrl)
        return new Response("Unsupported upstream protocol", { status: 400 });
      targetUrl = safeUrl;
      if (parsed.searchParams.get("mode") === "hls-ts") {
        return createHlsTsRelayResponse(targetUrl, headers);
      }
      if (parsed.searchParams.get("mode") === "hls-transcode") {
        const start = parsed.searchParams.get("startMs") ?? "0";
        const audio = parsed.searchParams.get("audio") ?? "0";
        if (!/^\d{1,8}$/.test(start) || Number(start) > 86400000 || !/^\d{1,2}$/.test(audio)) return new Response(null, { status: 400 });
        return createHlsTranscodeResponse(targetUrl, headers, Number(start), Number(audio), parsed.searchParams.get("metadata") === "1", request.signal);
      }
    } catch {
      return new Response("Bad request", { status: 400 });
    }

    // VOD progressivo (MP4/MKV) só é seekable se o Range do <video> chegar ao
    // upstream e o 206 voltar com Content-Range. Sem isso o Chromium recebe o
    // arquivo desde o byte 0 a cada seek e o filme reinicia em 00:00.
    const range = request.headers.get("range");
    // Quando o <video> aborta a requisição (seek, troca de canal), o Electron
    // cancela o stream devolvido pelo handler, mas não repassa isso ao corpo do
    // net.fetch. Sem abortar à mão a conexão upstream segue aberta; seis delas
    // esgotam o pool por host do Chromium e todo stream daquele host trava.
    const upstream = new AbortController();
    const liveHint = new URL(request.url).searchParams.get("live") === "1";
    const reopenLive: ReopenUpstream = async (signal) => {
      const next = await fetchUpstream(targetUrl, headers, signal);
      // 502 de limite de conexões ou página HTML não são mídia: conta como falha.
      if (next.ok && !/^text\//i.test(next.headers.get("content-type") ?? "")) return next.body;
      await next.body?.cancel().catch(() => {});
      return null;
    };
    try {
      const resp = await fetchUpstream(targetUrl, range ? { ...headers, Range: range } : headers, upstream.signal);

      const contentType = resp.headers.get("content-type") ?? "";
      const ctBase = contentType.toLowerCase().split(";")[0].trim();
      const responseUrl = resp.url || targetUrl;

      // Content-Type binário de mídia tem prioridade absoluta: alguns servidores
      // entregam MPEG-TS cru numa URL terminada em .m3u8 (ex: shorteners que
      // redirecionam para video/mp2t). Reescrever esses bytes como texto de
      // manifest os corrompe → tela preta. Nunca tratar como HLS nesse caso.
      const BINARY_MEDIA_CT = new Set([
        "video/mp2t",
        "video/mpeg",
        "audio/mp2t",
        "video/mp4",
        "application/mp4",
        "video/webm",
        "video/ogg",
      ]);
      const ctIsBinaryMedia = BINARY_MEDIA_CT.has(ctBase);
      const ctIsHls =
        ctBase.includes("mpegurl") || ctBase.includes("x-mpegurl");

      const outHeaders: Record<string, string> = {
        "Access-Control-Allow-Origin": "*",
        "Access-Control-Allow-Methods": "GET, HEAD, OPTIONS",
      };

      // Heurística por extensão só vale quando o servidor não declarou um
      // content-type de mídia binária explícito.
      const extLooksHls =
        /\.m3u8?($|\?)/i.test(targetUrl) || /\.m3u8?($|\?)/i.test(responseUrl);
      // Há servidor de filmes que entrega o manifesto como `text/plain`, com
      // nome `.txt` ou sem extensão nenhuma. O sniff abaixo confirma.
      const textBody = ctBase === "text/plain" && !range && resp.status === 200;
      const maybeHls = !ctIsBinaryMedia && (ctIsHls || extLooksHls || textBody);

      if (maybeHls) {
        // Confirma por sniff dos primeiros bytes: HLS real começa com #EXTM3U.
        // Não use arrayBuffer() antes de confirmar: alguns shorteners anunciam
        // .m3u8 mas redirecionam para MPEG-TS contínuo; bufferizar isso trava
        // para sempre e o player fica carregando.
        const reader = resp.body?.getReader();
        if (!reader) {
          outHeaders["Content-Type"] = contentType || "application/octet-stream";
          return new Response(null, { status: resp.status, headers: outHeaders });
        }
        const firstRead = await reader.read();
        const firstChunk = firstRead.value ?? new Uint8Array();
        const head = Buffer.from(firstChunk.subarray(0, 16)).toString("utf-8").trimStart();
        if (head.startsWith("#EXTM3U")) {
          const chunks = [firstChunk];
          let done = firstRead.done;
          while (!done) {
            const next = await reader.read();
            done = next.done;
            if (next.value) chunks.push(next.value);
          }
          // Transportes antigos podem deixar resp.url vazio; sem a URL final,
          // segmentos relativos resolvem no host errado. O probe usa o
          // mesmo contexto para obter a base correta do rewrite.
          let baseUrl = responseUrl;
          if (!resp.url) {
            const finalUrl = await resolveFinalUrl(targetUrl, headers);
            if (finalUrl) baseUrl = finalUrl;
          }
          const buf = Buffer.concat(chunks.map((chunk) => Buffer.from(chunk)));
          const rewritten = rewriteHlsManifest(buf.toString("utf-8"), baseUrl, context);
          outHeaders["Content-Type"] =
            "application/vnd.apple.mpegurl; charset=utf-8";
          return new Response(rewritten, {
            status: resp.status,
            headers: outHeaders,
          });
        }
        // Não era manifest — repassa o primeiro chunk já lido e continua o
        // stream sem bufferizar. Isso cobre .m3u8 que vira MPEG-TS live.
        outHeaders["Content-Type"] = contentType || "application/octet-stream";
        const body = reconnectingLiveBody(reader, liveHint ? reopenLive : null, upstream, firstChunk);
        return new Response(body, { status: resp.status, headers: outHeaders });
      }

      outHeaders["Content-Type"] = contentType || "application/octet-stream";
      for (const name of ["Content-Length", "Content-Range", "Accept-Ranges"]) {
        const value = resp.headers.get(name);
        if (value) outHeaders[name] = value;
      }
      // Só o stream principal marcado pelo renderer (live=1) é religado: um
      // segmento, chave ou init em octet-stream chunked também chega sem
      // Content-Length e não pode ser reaberto nem alinhado como TS.
      const live = liveHint && resp.status === 200 && resp.body
        && isReconnectableLive(contentType, resp.headers.get("content-length"), Boolean(range));
      return new Response(live ? reconnectingLiveBody(resp.body!.getReader(), reopenLive, upstream) : abortableBody(resp.body, upstream), {
        status: resp.status,
        headers: outHeaders,
      });
    } catch (err: unknown) {
      // A mensagem vem do upstream: sem quebra de linha, não forja entrada no log.
      // Remover (e não trocar por espaço) é a forma que a query js/log-injection
      // do CodeQL reconhece como sanitização.
      const msg = (err instanceof Error ? err.message : String(err)).replace(/\n|\r/g, "");
      console.error("[iptv-proto] upstream error:", msg);
      return new Response(`Proxy error: ${msg}`, { status: 502 });
    }
  });

  console.log("[proto] iptv:// handler registrado");
}

async function probeStream(
  url: string,
  headers: PlaybackHeaders = UPSTREAM_HEADERS,
): Promise<{
  ok: boolean;
  status?: number;
  contentType?: string;
  finalUrl?: string;
  error?: string;
  errorCode?: string;
}> {
  let parsed: URL;
  try {
    parsed = new URL(url);
  } catch {
    return { ok: false, error: "URL malformada — impossível conectar", errorCode: "bad_url" };
  }

  if (!["http:", "https:"].includes(parsed.protocol)) {
    // RTMP/RTSP/outros — não há como fazer probe HTTP; assume alive para o player tentar
    return { ok: true };
  }

  try {
    // Probe por headers via net.request. net.fetch pode ficar preso em origens
    // live que redirecionam para MPEG-TS infinito; aqui resolvemos assim que os
    // headers chegam e abortamos o corpo.
    return await new Promise<{
      ok: boolean;
      status?: number;
      contentType?: string;
      finalUrl?: string;
      error?: string;
      errorCode?: string;
    }>((resolve) => {
      let finalUrl = url;
      let settled = false;
      let req: ReturnType<typeof net.request> | null = null;
      const timer = setTimeout(() => {
        settle({ ok: false, error: "Timeout — origem não respondeu no prazo", errorCode: "timeout" });
      }, STREAM_PROBE_TIMEOUT_MS);
      const settle = (result: {
        ok: boolean;
        status?: number;
        contentType?: string;
        finalUrl?: string;
        error?: string;
        errorCode?: string;
      }): void => {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        try { req?.abort(); } catch { /* noop */ }
        resolve(result);
      };
      const open = (requestUrl: string, hop: number): void => {
        try {
          const activeReq = net.request({ url: requestUrl, redirect: "manual", referrerPolicy: headers.Referer ? "unsafe-url" : undefined });
          req = activeReq;
          for (const [k, v] of Object.entries(headers)) activeReq.setHeader(k, v);
          activeReq.on("redirect", (_status, _method, redirectUrl) => {
            const safe = safeHttpUrl(redirectUrl);
            if (!safe || hop >= 8) {
              settle({ ok: false, error: "Redirect inválido ou cadeia longa", errorCode: "redirect" });
              return;
            }
            finalUrl = safe;
            req = null;
            activeReq.abort();
            open(safe, hop + 1);
          });
          activeReq.on("response", (resp) => {
            const status = resp.statusCode;
            const header = resp.headers["content-type"];
            const contentType = Array.isArray(header) ? header[0] : (header ?? "");
            const alive =
              (status >= 200 && status < 400) ||
              status === 416 ||
              status === 405;
            resp.on("data", () => {});
            resp.on("error", () => {});
            settle({ ok: alive, status, contentType, finalUrl });
          });
          activeReq.on("error", (err) => {
            if (req === activeReq) settle({ ok: false, error: err.message, errorCode: "network" });
          });
          activeReq.end();
        } catch (err) {
          const msg = err instanceof Error ? err.message : String(err);
          settle({ ok: false, error: msg, errorCode: "network" });
        }
      };
      open(url, 0);
    });
  } catch (err) {
    const msg = err instanceof Error ? err.message : String(err);
    const lower = msg.toLowerCase();

    // Categorização de falhas de rede para mensagens mais úteis no renderer
    if (lower.includes("abort") || lower.includes("timed out")) {
      return { ok: false, error: "Timeout — origem não respondeu no prazo", errorCode: "timeout" };
    }
    if (lower.includes("econnrefused") || lower.includes("connection refused")) {
      return { ok: false, error: "Conexão recusada — servidor não está ouvindo nessa porta", errorCode: "refused" };
    }
    if (lower.includes("enotfound") || lower.includes("getaddrinfo") || lower.includes("dns")) {
      return { ok: false, error: "Host não encontrado — falha de DNS ou domínio inválido", errorCode: "dns" };
    }
    if (lower.includes("econnreset") || lower.includes("connection reset")) {
      return { ok: false, error: "Conexão resetada pelo servidor", errorCode: "reset" };
    }
    if (lower.includes("certificate") || lower.includes("ssl") || lower.includes("tls")) {
      return { ok: false, error: "Erro de certificado TLS — servidor com HTTPS inválido", errorCode: "tls" };
    }
    return { ok: false, error: msg, errorCode: "network" };
  }
}

// Lê só o começo do candidato .m3u8; 3 s bastam para um manifesto pequeno.
async function fetchManifestHead(url: string, headers: PlaybackHeaders): Promise<string | null> {
  const upstream = new AbortController();
  const timer = setTimeout(() => upstream.abort(), 3000);
  try {
    const resp = await fetchUpstream(url, headers, upstream.signal);
    if (!resp.ok || !resp.body) return null;
    const reader = resp.body.getReader();
    const chunks: Uint8Array[] = [];
    let size = 0;
    while (size < 8192) {
      const next = await reader.read();
      if (next.done) break;
      chunks.push(next.value);
      size += next.value.length;
    }
    return Buffer.concat(chunks).subarray(0, 8192).toString("utf8");
  } finally {
    clearTimeout(timer);
    upstream.abort();
  }
}

const negotiateOriginHls = createOriginHlsNegotiator((url) => fetchManifestHead(url, UPSTREAM_HEADERS));

export async function probePlayback(url: string, input: unknown) {
  const headers = sanitizePlaybackHeaders(input);
  const upstream = upstreamHeaders(headers);
  // Headers privados da fonte mudam a resposta; o cache por host não os conhece.
  const playbackUrl = Object.keys(headers).length ? null : await negotiateOriginHls(url);
  const result = playbackUrl
    ? { ok: true, status: 200, contentType: "application/x-mpegurl", finalUrl: playbackUrl }
    : await probeStream(url, upstream);
  return {
    ...result,
    playbackUrl: playbackUrl ?? undefined,
    playbackContext: result.ok ? playbackContexts.create(headers) : undefined,
  };
}
