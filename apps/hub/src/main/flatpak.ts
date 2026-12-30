import { existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "fs";
import { createServer } from "net";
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

/** Fora da 8472, que é dos outros pacotes e do servidor em Docker. */
const PREFERRED_PORT = 18472;

function freePort(port: number): Promise<number | null> {
  return new Promise(resolve => {
    const server = createServer();
    server.once("error", () => resolve(null));
    server.listen(port, "127.0.0.1", () => {
      const address = server.address();
      server.close(() => resolve(typeof address === "object" && address ? address.port : null));
    });
  });
}

/**
 * Porta do backend deste Flatpak. O sandbox divide o 127.0.0.1 com o sistema:
 * na porta comum, o Hub usaria o backend, e os dados, de outra instalação.
 *
 * A escolha fica no perfil porque o navegador separa as preferências locais por
 * porta. Se ela estiver ocupada, o sistema dá outra.
 */
export async function flatpakBackendPort(profile: string): Promise<number> {
  const file = join(profile, "backend-port");
  let saved = PREFERRED_PORT;
  try {
    const stored = Number(readFileSync(file, "utf8"));
    if (Number.isInteger(stored) && stored > 1023 && stored < 65536) saved = stored;
  } catch {
    // Primeira abertura.
  }
  const port = (await freePort(saved)) ?? (await freePort(0));
  if (port === null) throw new Error("nenhuma porta local livre para o backend");
  try {
    mkdirSync(profile, { recursive: true });
    writeFileSync(file, String(port));
  } catch (err: unknown) {
    // A porta vale nesta abertura; só as preferências da tela não a acompanham.
    console.warn("[main] porta do backend não foi guardada:", err);
  }
  return port;
}
