import { describe, expect, it } from "vitest";
import {
  audioTracks,
  DAMAGED_VIDEO_THRESHOLD,
  countDamageMarkers,
  damageProbeArgs,
  isDamagedVideo,
  needsVideoReencode,
} from "./damagedVideo";

// stderr real do Sport TV + FHD, o canal que falhava em todos os caminhos.
const STDERR_CANAL_QUEBRADO = [
  "[h264 @ 0x561ac12da580] mmco: unref short failure",
  "    Last message repeated 1 times",
  "[h264 @ 0x561ac12da580] number of reference frames (0+5) exceeds max (4; probably corrupt input), discarding one",
  "[h264 @ 0x561ac12da580] mmco: unref short failure",
  "    Last message repeated 1 times",
].join("\n");

// stderr dos canais saudáveis (Sport TV 02 FHD, Premiere 01 Clubes FHD).
const STDERR_CANAL_SAUDAVEL = [
  "[hls @ 0x55] Opening 'http://origem.test/seg_1.ts' for reading",
  "[hls @ 0x55] Opening 'http://origem.test/seg_2.ts' for reading",
].join("\n");

describe("diagnóstico de vídeo corrompido", () => {
  it("classifica a origem quebrada acima do limiar", () => {
    // 2 'mmco' + 2 repetições + 1 'exceeds max' = 5, acima do limiar de 3.
    expect(countDamageMarkers(STDERR_CANAL_QUEBRADO)).toBe(5);
    expect(isDamagedVideo(STDERR_CANAL_QUEBRADO)).toBe(true);
  });

  it("não recodifica origem saudável", () => {
    expect(countDamageMarkers(STDERR_CANAL_SAUDAVEL)).toBe(0);
    expect(isDamagedVideo(STDERR_CANAL_SAUDAVEL)).toBe(false);
  });

  it("tolera queixa isolada sem pagar recodificação de 1080p", () => {
    const ruidoNormal = "[h264 @ 0x1] mmco: unref short failure";
    expect(countDamageMarkers(ruidoNormal)).toBe(1);
    expect(isDamagedVideo(ruidoNormal)).toBe(false);
  });

  it("expande o resumo de repetição do ffmpeg", () => {
    // Sem expandir, a fonte mais quebrada contaria como uma única queixa.
    const colapsado = [
      "[h264 @ 0x1] mmco: unref short failure",
      "Last message repeated 40 times",
    ].join("\n");
    expect(countDamageMarkers(colapsado)).toBe(41);
    expect(isDamagedVideo(colapsado)).toBe(true);
  });

  it("ignora repetição que não segue uma queixa de decodificação", () => {
    const naoRelacionado = [
      "[hls @ 0x55] Opening 'http://origem.test/seg_1.ts' for reading",
      "Last message repeated 90 times",
    ].join("\n");
    expect(countDamageMarkers(naoRelacionado)).toBe(0);
  });

  it("stderr vazio (ffmpeg ausente ou timeout) mantém o caminho barato", () => {
    expect(isDamagedVideo("")).toBe(false);
  });

  it("o limiar declarado é o que a decisão usa", () => {
    const noLimiar = Array(DAMAGED_VIDEO_THRESHOLD).fill("mmco: unref").join("\n");
    const abaixo = Array(DAMAGED_VIDEO_THRESHOLD - 1).fill("mmco: unref").join("\n");
    expect(isDamagedVideo(noLimiar)).toBe(true);
    expect(isDamagedVideo(abaixo)).toBe(false);
  });

  it("o probe descarta a saída e limita a janela decodificada", () => {
    const args = damageProbeArgs("http://origem.test/live.m3u8", "X: 1", "UA/1.0");
    expect(args).toContain("http://origem.test/live.m3u8");
    // Sem -f null o diagnóstico gravaria arquivo; sem -t rodaria para sempre.
    expect(args.slice(args.indexOf("-f"))).toEqual(["-f", "null", "-"]);
    expect(args).toContain("-t");
    // Só o vídeo interessa: decodificar áudio junto dobraria o custo à toa.
    expect(args.slice(args.indexOf("-map"), args.indexOf("-map") + 2)).toEqual([
      "-map",
      "0:v:0",
    ]);
  });
});

describe("needsVideoReencode", () => {
  it("recodifica o que o Chromium não decodifica, sem depender de corrupção ou da extensão da URL", () => {
    expect(needsVideoReencode("Stream #0:0[0x100](und): Video: hevc (Main), yuv420p")).toBe(true)
    expect(needsVideoReencode("Stream #0:0: Video: h264\nStream #0:1: Video: hevc")).toBe(false)
    expect(needsVideoReencode("Stream #0:0[0x100]: Video: mpeg2video (Main), yuv420p(tv)")).toBe(true)
    expect(needsVideoReencode("Stream #0:0: Video: vp9 (Profile 0), yuv420p")).toBe(false)
    expect(needsVideoReencode("")).toBe(false)
  })
})

describe("audioTracks", () => {
  // Saída real do FFmpeg 8 para um MKV com duas faixas de áudio.
  const stderr = `Input #0, matroska,webm, from 'x.mkv':
  Metadata:
    title           : Filme
  Duration: 00:00:02.01, start: 0.000000, bitrate: 238 kb/s
  Stream #0:0: Video: h264 (High), yuv420p, 25 fps
    Metadata:
      title           : Imagem
  Stream #0:1(por): Audio: ac3, 44100 Hz, mono, fltp, 96 kb/s (default)
    Metadata:
      title           : Dublado
      ENCODER         : Lavc63.24.100 ac3
  Stream #0:2[0x101]: Audio: ac3, 44100 Hz, mono, fltp, 96 kb/s
  Stream #0:3(por): Subtitle: subrip
Stream mapping:
  Stream #0:0 -> #0:0 (h264 (native) -> wrapped_avframe (native))
Output #0, null, to 'pipe:':
  Stream #0:0(eng): Audio: pcm_s16le`;

  it("lista só as faixas da entrada, com a língua e o nome de cada uma", () => {
    expect(audioTracks(stderr)).toEqual([{ lang: "por", name: "Dublado" }, { lang: "", name: "" }]);
    expect(audioTracks("")).toEqual([]);
  });
});
