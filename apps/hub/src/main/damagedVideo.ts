/**
 * Diagnóstico de bitstream H.264 corrompido na origem.
 *
 * O transcode é o último recurso do player: hls.js e o relay MPEG-TS já
 * falharam. Ele usa `-c:v copy` para poupar CPU, o que é correto quando o
 * problema é só o áudio — mas copiar não conserta vídeo quebrado. Com a origem
 * danificada o Chromium recusa os mesmos bytes de novo (`bufferAppendError` no
 * MSE, `MEDIA_ERR_DECODE` no <video>) e o fallback morre pelo motivo exato que
 * derrubou o caminho direto. Medido com o Sport TV + FHD: só toca após
 * `-c:v libx264`.
 */

/** Queixas que o decodificador H.264 do ffmpeg emite com bitstream quebrado. */
export const DAMAGED_VIDEO_MARKERS = [
  "mmco: unref",
  "exceeds max",
  "corrupt",
  "no frame!",
  "non-existing pps",
  "decode_slice_header",
  "invalid nal",
  "error while decoding mb",
] as const;

/**
 * Uma queixa isolada é rotina em IPTV ao vivo e não justifica recodificar 1080p;
 * fonte realmente quebrada reclama continuamente. Medido: 6 ocorrências em 4 s
 * no canal defeituoso contra 0 nos saudáveis.
 */
export const DAMAGED_VIDEO_THRESHOLD = 3;

/** Janela de decodificação do diagnóstico, em segundos. */
export const DAMAGED_VIDEO_PROBE_SECONDS = 4;

/**
 * Conta queixas do decodificador, expandindo o resumo do ffmpeg.
 *
 * O ffmpeg colapsa repetições em "Last message repeated N times"; ignorar isso
 * subcontaria justamente as fontes mais quebradas, que é quando o reparo importa.
 */
export function countDamageMarkers(stderr: string): number {
  let total = 0;
  let previousWasMarker = false;
  for (const line of stderr.split("\n")) {
    const lowered = line.toLowerCase();
    const repeated = /last message repeated (\d+) times/.exec(lowered);
    if (repeated) {
      if (previousWasMarker) total += Number(repeated[1]);
      continue;
    }
    previousWasMarker = DAMAGED_VIDEO_MARKERS.some((m) => lowered.includes(m));
    if (previousWasMarker) total += 1;
  }
  return total;
}

/** Decide se vale recodificar o vídeo a partir do stderr do diagnóstico. */
export function isDamagedVideo(stderr: string): boolean {
  return countDamageMarkers(stderr) >= DAMAGED_VIDEO_THRESHOLD;
}

/** Vídeo que cabe em MP4 e o Chromium decodifica por software em qualquer máquina. */
const COPYABLE_VIDEO = new Set(["h264", "vp9", "av1"]);

/**
 * Considera só a trilha selecionada por -map 0:v:0, não capas ou variantes extras.
 * Copiar MPEG-2 (canal SD antigo) ou MPEG-4 parte 2 deixaria só o som.
 */
export function needsVideoReencode(stderr: string): boolean {
  const codec = /Stream #\d+:\d+[^\n]*?Video: (\w+)/i.exec(stderr)?.[1]
  return Boolean(codec && !COPYABLE_VIDEO.has(codec.toLowerCase())) || isDamagedVideo(stderr)
}

/** Argumentos do ffmpeg que decodificam a janela de diagnóstico e descartam a saída. */
export function damageProbeArgs(targetUrl: string, headerLines: string, userAgent: string): string[] {
  return [
    "-hide_banner",
    "-loglevel", "info",
    "-nostdin",
    "-fflags", "+discardcorrupt+genpts+igndts+ignidx",
    "-err_detect", "ignore_err",
    "-user_agent", userAgent,
    "-headers", `${headerLines}\r\n`,
    "-i", targetUrl,
    "-map", "0:v:0",
    "-t", String(DAMAGED_VIDEO_PROBE_SECONDS),
    "-f", "null",
    "-",
  ];
}

/** Faixas de áudio que o FFmpeg descreve ao abrir a entrada, na ordem de `0:a:N`. */
export function audioTracks(stderr: string): Array<{ lang: string; name: string }> {
  const input = stderr.split(/^Output #/m)[0]
  return input.split(/^\s*(?=Stream #)/m)
    .map(block => ({
      stream: /^Stream #\d+:\d+(?:\[[^\]]*\])?(?:\((\w+)\))?: Audio:/.exec(block),
      name: /^\s+title\s*: (.+)$/m.exec(block)?.[1].trim() ?? "",
    }))
    .filter(track => track.stream)
    .map(track => ({ lang: track.stream?.[1] ?? "", name: track.name }));
}
