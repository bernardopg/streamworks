import { existsSync, mkdirSync, rmSync } from "fs";
import { join } from "path";

/**
 * ID do app quando o Hub roda dentro do Flatpak; `null` fora dele.
 *
 * `/.flatpak-info` é montado pelo próprio Flatpak. A variável sozinha não
 * basta: um programa aberto por outro app em Flatpak pode herdá-la.
 */
export function flatpakId(): string | null {
  return (existsSync("/.flatpak-info") && process.env.FLATPAK_ID) || null;
}

let temporaryCleared = false;

/**
 * Onde o backend grava arquivos temporários dentro do Flatpak; vazio fora dele.
 *
 * `/tmp` e `$XDG_RUNTIME_DIR` são tmpfs no sandbox: a conversão de vídeo e a
 * coleta de filmes ocupariam a memória. O cache do app fica em disco. A trava do
 * pipeline sai de `/run/lock`, que não existe no sandbox.
 *
 * O disco não se limpa sozinho como o tmpfs, então a sobra de um encerramento
 * abrupto é apagada uma vez por abertura. Reinício do backend não apaga: uma
 * etapa do pipeline pode estar usando a pasta.
 */
export function flatpakBackendEnvironment(): Record<string, string> {
  const cache = process.env.XDG_CACHE_HOME;
  if (!flatpakId() || !cache) return {};
  const temporary = join(cache, "streamworks-tmp");
  if (!temporaryCleared) rmSync(temporary, { recursive: true, force: true });
  temporaryCleared = true;
  mkdirSync(temporary, { recursive: true });
  return {
    TMPDIR: temporary,
    IPTV_TRANSCODE_HLS_DIR: join(temporary, "transcode"),
    STREAMWORKS_PIPELINE_LOCK: join(temporary, "pipeline.lock"),
  };
}
