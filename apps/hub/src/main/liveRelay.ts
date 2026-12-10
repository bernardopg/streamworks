// Painéis Xtream encerram a conexão de um canal live com EOF limpo depois de
// poucos segundos (medido: 2–13 s em 149.102.252.201) e aceitam reabrir na
// hora. Repassar esse EOF ao <video> dispara `ended`, e o play seguinte volta
// ao início do buffer. Aqui a resposta ao player fica aberta e só a conexão
// upstream é refeita, como mpv/VLC fazem.

export type ReopenUpstream = (signal: AbortSignal) => Promise<ReadableStream<Uint8Array> | null>;

export interface LiveRelayOptions {
  /** Reconexões seguidas sem receber nenhum byte antes de encerrar. */
  maxFailures?: number;
  delayMs?: (attempt: number) => number;
}

const LIVE_TS_TYPES = new Set(["video/mp2t", "video/mpeg", "audio/mp2t", "application/octet-stream"]);
// (tamanho do pacote, deslocamento do 0x47): TS, M2TS com timestamp, TS+FEC.
const TS_LAYOUTS = [[188, 0], [192, 4], [204, 0]] as const;
// Sem três sync bytes em 64 KiB a resposta não é TS: repassa como veio.
const TS_SYNC_SEARCH_LIMIT = 64 * 1024;
const EMPTY: Uint8Array = new Uint8Array(0);

/** Primeiro ponto com três pacotes TS seguidos, em qualquer deslocamento. */
export function findTsSync(buf: Uint8Array): { size: number; start: number } | null {
  for (let start = 0; start < buf.length; start++) {
    for (const [size, offset] of TS_LAYOUTS) {
      const last = start + offset + size * 2;
      if (last >= buf.length) continue;
      if (buf[start + offset] === 0x47 && buf[start + offset + size] === 0x47 && buf[last] === 0x47) {
        return { size, start };
      }
    }
  }
  return null;
}

/**
 * Entrega só pacotes TS inteiros. O demuxer do mpegts.js procura o sync uma
 * única vez; uma conexão cortada no meio de um pacote deslocaria todo o resto
 * e congelaria o vídeo. Cada nova conexão volta a procurar o sync.
 */
export function tsAligner(): { push(chunk: Uint8Array): Uint8Array; reset(): void; flush(): Uint8Array } {
  let pending = EMPTY;
  let size = 0; // 0 = procurando sync; -1 = não é TS
  return {
    push(chunk) {
      if (size < 0) return chunk;
      let buf = chunk;
      if (pending.length) {
        buf = new Uint8Array(pending.length + chunk.length);
        buf.set(pending);
        buf.set(chunk, pending.length);
      }
      if (!size) {
        const sync = findTsSync(buf);
        if (!sync) {
          if (buf.length < TS_SYNC_SEARCH_LIMIT) {
            pending = buf;
            return EMPTY;
          }
          size = -1;
          pending = EMPTY;
          return buf;
        }
        size = sync.size;
        buf = buf.subarray(sync.start);
      }
      const complete = buf.length - (buf.length % size);
      pending = buf.slice(complete);
      return buf.subarray(0, complete);
    },
    // Nova conexão: a cauda cortada de um pacote é descartada e o sync é
    // procurado de novo. Sem sync ainda, os bytes ficam para o flush.
    reset() {
      if (size > 0) {
        pending = EMPTY;
        size = 0;
      }
    },
    // Resposta curta que terminou antes de achar o sync não é TS: devolve o que
    // foi retido em vez de engolir os bytes.
    flush() {
      const rest = size > 0 ? EMPTY : pending;
      pending = EMPTY;
      return rest;
    },
  };
}

/** Resposta binária sem tamanho e sem Range: um live que pode ser reaberto. */
export function isReconnectableLive(contentType: string, contentLength: string | null, rangeRequested: boolean): boolean {
  const base = contentType.toLowerCase().split(";")[0].trim();
  return !rangeRequested && !contentLength && LIVE_TS_TYPES.has(base);
}

/**
 * Corpo do player. Com `reopen`, um live: alinha pacotes TS e reabre a origem
 * após EOF. Sem `reopen`, só repassa os bytes (segmentos, chaves, VOD).
 */
export function reconnectingLiveBody(
  reader: ReadableStreamDefaultReader<Uint8Array>,
  reopen: ReopenUpstream | null,
  upstream: AbortController,
  head: Uint8Array | null = null,
  { maxFailures = 6, delayMs = (n) => Math.min(3000, 250 * 2 ** (n - 1)) }: LiveRelayOptions = {},
): ReadableStream<Uint8Array> {
  let current: ReadableStreamDefaultReader<Uint8Array> | null = reader;
  let failures = 0;
  const aligner = reopen ? tsAligner() : { push: (chunk: Uint8Array) => chunk, reset() {}, flush: () => EMPTY };
  const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

  return new ReadableStream<Uint8Array>({
    start(controller) {
      const first = head?.length ? aligner.push(head) : EMPTY;
      if (first.length) controller.enqueue(first);
    },
    async pull(controller) {
      while (!upstream.signal.aborted) {
        if (current) {
          try {
            const next = await current.read();
            if (!next.done) {
              if (next.value?.length) {
                failures = 0;
                const packets = aligner.push(next.value);
                if (packets.length) {
                  controller.enqueue(packets);
                  return;
                }
              }
              continue;
            }
          } catch {
            // conexão caiu no meio; reabre abaixo como no EOF
          }
          current = null;
          aligner.reset();
        }
        failures += 1;
        if (!reopen || failures > maxFailures) break;
        await sleep(delayMs(failures));
        if (upstream.signal.aborted) return;
        try {
          const body = await reopen(upstream.signal);
          if (body) current = body.getReader();
        } catch {
          // falha de rede conta como tentativa sem bytes
        }
      }
      if (!upstream.signal.aborted) {
        const rest = aligner.flush();
        if (rest.length) controller.enqueue(rest);
        controller.close();
      }
    },
    cancel(reason) {
      upstream.abort(reason);
      current?.cancel(reason).catch(() => {});
    },
  });
}

// O mesmo painel que derruba o TS em segundos (conta com mais conexões ativas
// que o limite) sustenta o .m3u8: medido 90 s, 23 segmentos, zero falhas.
const XTREAM_LIVE_TS = /^\/(?:live\/)?[^/]+\/[^/]+\/\d+\.ts$/i;
const HLS_HOST_TTL_MS = 30 * 60 * 1000;

/** URL `.m3u8` equivalente de um live Xtream `/[live/]usuario/senha/id.ts`. */
export function xtreamHlsCandidate(url: string): string | null {
  try {
    const parsed = new URL(url);
    if (!["http:", "https:"].includes(parsed.protocol) || !XTREAM_LIVE_TS.test(parsed.pathname)) return null;
    parsed.pathname = parsed.pathname.slice(0, -3) + ".m3u8";
    return parsed.toString();
  } catch {
    return null;
  }
}

/** Manifesto HLS real (master ou media), não uma página de erro 200. */
export function isHlsManifest(text: string): boolean {
  const body = text.replace(/^\uFEFF/, "").trimStart();
  return body.startsWith("#EXTM3U")
    && (body.includes("#EXT-X-STREAM-INF:") || (body.includes("#EXT-X-TARGETDURATION:") && body.includes("#EXTINF:")));
}

/**
 * Prefere o HLS da própria origem. O resultado vale por host durante 30 min:
 * só o primeiro canal de um painel sem HLS paga o timeout da tentativa.
 */
/**
 * Prazo da negociação inteira (HUB-03). O `fetchManifestHead` aborta a
 * requisição em 3 s, mas a leitura do corpo de uma origem que manda os headers
 * e para nem sempre termina com o abort; sem este prazo, a IPC `stream:probe`
 * ficava sem resposta e o player parado em "Validando origem".
 */
export const HLS_NEGOTIATION_TIMEOUT_MS = 4000;

export function createOriginHlsNegotiator(
  fetchHead: (url: string) => Promise<string | null>,
  now: () => number = Date.now,
  timeoutMs: number = HLS_NEGOTIATION_TIMEOUT_MS,
): (url: string) => Promise<string | null> {
  const hosts = new Map<string, { hls: boolean; expires: number }>();
  const bounded = (candidate: string): Promise<string | null> => {
    let timer: ReturnType<typeof setTimeout> | undefined;
    const timeout = new Promise<null>((resolve) => {
      timer = setTimeout(() => resolve(null), timeoutMs);
    });
    return Promise.race([fetchHead(candidate).catch(() => null), timeout]).finally(() =>
      clearTimeout(timer),
    );
  };
  return async (url) => {
    const candidate = xtreamHlsCandidate(url);
    if (!candidate) return null;
    const host = new URL(url).host;
    const known = hosts.get(host);
    if (known && known.expires > now() && !known.hls) return null;
    const head = await bounded(candidate);
    const hls = head != null && isHlsManifest(head);
    hosts.set(host, { hls, expires: now() + HLS_HOST_TTL_MS });
    return hls ? candidate : null;
  };
}
