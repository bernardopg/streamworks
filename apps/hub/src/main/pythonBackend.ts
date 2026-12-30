import { randomBytes } from "crypto";
import { app, net, Notification } from "electron";
import { spawn, type ChildProcess } from "child_process";
import { cpSync, existsSync, mkdirSync } from "fs";
import { join } from "path";
import { BACKEND_HOST, BACKEND_PORT, BACKEND_URL, ROOT, WINDOW_ICON_PATH, beginQuit, isQuitting, pushLog, setBackendPort } from "./runtime";
import {
  isBackendPortConflict,
  isCompatibleBackendState,
  terminateChildProcess,
} from "./backendLifecycle";
import { flatpakBackendEnvironment, flatpakBackendPort, flatpakId } from "./flatpak";
import { BOOT_ID, emitEvent, setEventsRoot } from "./events";

export const CONTROL_TOKEN = randomBytes(32).toString("base64url");
const BACKEND_WATCHDOG_INTERVAL_MS = 5000;
const BACKEND_WATCHDOG_FAILURE_LIMIT = 2;
const BACKEND_PROBE_TIMEOUT_MS = 2000;
const RUNTIME_TEMPLATE_ROOT = join(process.resourcesPath, "streamworks-template");
const PACKAGED_PYTHON_PATH = join(process.resourcesPath, "python", "bin", "python3");
let packagedWorkspaceRoot: string | null | undefined;
let pythonServer: ChildProcess | null = null;
let backendPortConflictHandled = false;
// O backend filho imprime a própria URL depois de abrir a porta. No Flatpak, só
// essa linha autoriza falar com a porta: ela prova que quem atende é o filho.
let ownBackendListening = false;
let ownBackendStarting = false;
let ownBackendFailure: string | null = null;
let ownBackendLostListener: (() => void) | null = null;
const ownBackendOrigins = new Set<string>();
const OWN_BACKEND_TIMEOUT_MS = 30_000;
// Só limita a memória de uma linha sem fim; a da URL tem uns 25 caracteres.
const OWN_BACKEND_LINE_LIMIT = 4096;
let externalBackendResponding = false;
let readyNotificationSent = false;
let backendRestartTimer: ReturnType<typeof setTimeout> | null = null;
let backendReadyTimer: ReturnType<typeof setTimeout> | null = null;
let backendReadyGeneration = 0;
let externalBackendWatchdogTimer: ReturnType<typeof setTimeout> | null = null;
let externalBackendWatchdogFailures = 0;
let backendRestartAttempts = 0;
let backendShutdownPromise: Promise<void> | null = null;

// ── Python backend (optional — needed for channel data) ────────────────────

const REQUIRED_BACKEND_API_VERSION = 2;
const REQUIRED_BACKEND_CAPABILITY = "scoped_job_control";

export async function probeExistingBackend(
  requireWebApp = false,
  requireCompatible = false,
): Promise<boolean> {
  if (flatpakId() && !ownBackendListening) return false;
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), BACKEND_PROBE_TIMEOUT_MS);
  timeout.unref();
  try {
    const resp = await net.fetch(`${BACKEND_URL}/api/state`, {
      bypassCustomProtocolHandlers: true,
      headers: { "X-IPTV-Control-Token": CONTROL_TOKEN },
      signal: controller.signal,
    } as RequestInit);
    if (!resp.ok) return false;

    const state: unknown = await resp.json();
    if (typeof state !== "object" || state === null || !("ok" in state) || state.ok !== true) {
      return false;
    }
    if (
      requireCompatible
      && !isCompatibleBackendState(
        state,
        REQUIRED_BACKEND_API_VERSION,
        REQUIRED_BACKEND_CAPABILITY,
        requireWebApp,
      )
    ) {
      return false;
    }
    return !requireWebApp || ("web_app" in state && state.web_app === true);
  } catch {
    return false;
  } finally {
    clearTimeout(timeout);
  }
}

function stopBackendReadyPolling(): void {
  backendReadyGeneration += 1;
  if (backendReadyTimer) {
    clearTimeout(backendReadyTimer);
    backendReadyTimer = null;
  }
}

export function beginBackendReadyPolling(): void {
  stopBackendReadyPolling();
  const generation = backendReadyGeneration;
  void notifyWhenBackendReady(0, generation);
}

async function notifyWhenBackendReady(attempt: number, generation: number): Promise<void> {
  if (isQuitting || generation !== backendReadyGeneration || attempt >= 20) return;
  if (await probeExistingBackend(false, true)) {
    if (isQuitting || generation !== backendReadyGeneration) return;
    backendRestartAttempts = 0;
    if (!readyNotificationSent && Notification.isSupported()) {
      new Notification({
        title: "StreamWorks Hub",
        body: "Biblioteca e serviços locais estão prontos.",
        icon: WINDOW_ICON_PATH,
        silent: true,
      }).show();
    }
    readyNotificationSent = true;
    return;
  }
  if (isQuitting || generation !== backendReadyGeneration) return;
  backendReadyTimer = setTimeout(() => {
    backendReadyTimer = null;
    void notifyWhenBackendReady(attempt + 1, generation);
  }, 600);
  backendReadyTimer.unref();
}

function stopExternalBackendWatchdog(): void {
  if (externalBackendWatchdogTimer) {
    clearTimeout(externalBackendWatchdogTimer);
    externalBackendWatchdogTimer = null;
  }
  externalBackendWatchdogFailures = 0;
}

function scheduleExternalBackendWatchdog(): void {
  if (
    isQuitting ||
    !backendPortConflictHandled ||
    !externalBackendResponding ||
    externalBackendWatchdogTimer
  ) {
    return;
  }
  externalBackendWatchdogTimer = setTimeout(() => {
    externalBackendWatchdogTimer = null;
    void checkExternalBackendHealth();
  }, BACKEND_WATCHDOG_INTERVAL_MS);
  externalBackendWatchdogTimer.unref();
}

async function checkExternalBackendHealth(): Promise<void> {
  if (isQuitting || !backendPortConflictHandled || !externalBackendResponding) return;
  const responding = await probeExistingBackend(false, true);
  if (isQuitting || !backendPortConflictHandled || !externalBackendResponding) return;
  if (responding) {
    externalBackendWatchdogFailures = 0;
    scheduleExternalBackendWatchdog();
    return;
  }

  externalBackendWatchdogFailures += 1;
  if (externalBackendWatchdogFailures < BACKEND_WATCHDOG_FAILURE_LIMIT) {
    scheduleExternalBackendWatchdog();
    return;
  }

  pushLog(
    "main",
    "backend externo parou de responder; iniciando backend próprio",
    "warn",
  );
  stopExternalBackendWatchdog();
  backendPortConflictHandled = false;
  externalBackendResponding = false;
  scheduleBackendRestart("backend externo indisponível");
}

async function handleBackendPortConflict(): Promise<void> {
  if (backendPortConflictHandled) return;
  backendPortConflictHandled = true;

  externalBackendResponding = await probeExistingBackend();
  const compatibleBackendResponding =
    externalBackendResponding && await probeExistingBackend(false, true);
  if (compatibleBackendResponding) {
    const message =
      `porta ${BACKEND_PORT} já está em uso; reaproveitando backend existente em ${BACKEND_URL}. ` +
      "O controle será autenticado pelo cookie local emitido pelo próprio backend.";
    console.info("[main]", message);
    pushLog("main", message, "info");
    scheduleExternalBackendWatchdog();
    return;
  }

  if (externalBackendResponding) {
    const message =
      `porta ${BACKEND_PORT} ocupada por um backend StreamWorks incompatível. ` +
      "Feche a versão antiga e abra o app novamente para habilitar os controles.";
    console.error("[main]", message);
    pushLog("main", message, "error");
    return;
  }

  const message =
    `porta ${BACKEND_PORT} já está em uso, mas ${BACKEND_URL}/api/state não respondeu. ` +
    "Feche o processo que ocupa a porta 8472 e abra o app novamente.";
  console.error("[main]", message);
  pushLog("main", message, "error");
}

function scheduleBackendRestart(reason: string): void {
  if (isQuitting || backendPortConflictHandled || backendRestartTimer || pythonServer) return;
  const delay = Math.min(10_000, 750 * (2 ** Math.min(backendRestartAttempts, 4)));
  backendRestartAttempts += 1;
  pushLog("main", `reiniciando backend em ${delay}ms (${reason})`, "warn");
  backendRestartTimer = setTimeout(() => {
    backendRestartTimer = null;
    if (isQuitting || backendPortConflictHandled) return;
    // Escolhe a porta de novo: outro programa pode ter ficado com ela.
    if (flatpakId()) {
      void startOwnBackend();
      return;
    }
    startPythonServer();
    beginBackendReadyPolling();
  }, delay);
  backendRestartTimer.unref();
}

function prepareBackendWorkspace(): string | null {
  // A raiz também define onde a trilha de eventos é gravada, para que Hub e
  // backend escrevam no mesmo arquivo.
  if (!app.isPackaged) {
    setEventsRoot(ROOT);
    return ROOT;
  }
  if (packagedWorkspaceRoot !== undefined) {
    setEventsRoot(packagedWorkspaceRoot);
    return packagedWorkspaceRoot;
  }

  if (!existsSync(RUNTIME_TEMPLATE_ROOT)) {
    const message = `runtime template not found: ${RUNTIME_TEMPLATE_ROOT}`;
    console.error("[main]", message);
    pushLog("main", message, "error");
    packagedWorkspaceRoot = null;
    return null;
  }

  const workspace = join(app.getPath("userData"), "workspace");
  try {
    mkdirSync(workspace, { recursive: true });
    // Código e renderer acompanham cada atualização. Na config do operador só
    // entra o arquivo que falta, para a versão nova trazer listas novas sem
    // sobrescrever fontes e preferências locais.
    for (const entry of ["src", "apps"]) {
      cpSync(join(RUNTIME_TEMPLATE_ROOT, entry), join(workspace, entry), {
        recursive: true,
        force: true,
      });
    }
    cpSync(join(RUNTIME_TEMPLATE_ROOT, "config"), join(workspace, "config"), {
      recursive: true,
      force: false,
    });
    cpSync(join(RUNTIME_TEMPLATE_ROOT, "streamworks"), join(workspace, "streamworks"), {
      force: true,
    });
    packagedWorkspaceRoot = workspace;
    setEventsRoot(workspace);
    return workspace;
  } catch (err: unknown) {
    const detail = err instanceof Error ? err.message : String(err);
    const message = `failed to prepare packaged workspace: ${detail}`;
    console.error("[main]", message);
    pushLog("main", message, "error");
    packagedWorkspaceRoot = null;
    return null;
  }
}

/** Flatpak: escolhe uma porta só deste app e sobe o backend nela. */
export async function startOwnBackend(): Promise<void> {
  if (isQuitting || pythonServer || ownBackendStarting) return;
  ownBackendStarting = true;
  ownBackendFailure = null;
  // Uma falha ao preparar a pasta não pode valer para a nova tentativa.
  if (packagedWorkspaceRoot === null) packagedWorkspaceRoot = undefined;
  try {
    setBackendPort(await flatpakBackendPort(app.getPath("userData")));
    ownBackendOrigins.add(BACKEND_URL);
    if (isQuitting) return;
    startPythonServer();
    if (!pythonServer) throw new Error("os arquivos do servidor não puderam ser preparados");
    beginBackendReadyPolling();
  } catch (err: unknown) {
    ownBackendFailure = err instanceof Error ? err.message : String(err);
    pushLog("main", `backend não iniciado: ${ownBackendFailure}`, "error");
  } finally {
    ownBackendStarting = false;
  }
}

/**
 * "Tentar de novo": um filho vivo que não confirmou a porta é encerrado antes,
 * senão a nova tentativa só esperaria por ele outra vez.
 */
export async function retryOwnBackend(): Promise<void> {
  const child = pythonServer;
  if (child && !ownBackendListening) {
    // O filho continua em `pythonServer` até sair de verdade: enquanto isso
    // nenhum outro começa, e o encerramento do app ainda o alcança.
    await terminateChildProcess(child, { kill: signal => signalBackendGroup(child, signal) });
    if (pythonServer === child) {
      if (child.exitCode === null && child.signalCode === null) {
        ownBackendFailure = "o servidor anterior ainda não encerrou";
        pushLog("main", `backend não iniciado: ${ownBackendFailure}`, "error");
        return;
      }
      // Saiu, mas um neto segura o pipe e o `close` não vem.
      pythonServer = null;
    }
  }
  await startOwnBackend();
}

/** Espera o filho abrir a porta. Devolve o motivo quando isso não acontece. */
export async function waitForOwnBackend(): Promise<string | null> {
  for (let waited = 0; waited < OWN_BACKEND_TIMEOUT_MS; waited += 100) {
    if (ownBackendListening) return null;
    if (ownBackendFailure) return ownBackendFailure;
    await new Promise(resolve => setTimeout(resolve, 100));
  }
  return "o servidor local não respondeu";
}

/** Avisa quando o filho que atendia sai: a janela aberta precisa de outro. */
export function onOwnBackendLost(listener: () => void): void {
  ownBackendLostListener = listener;
}

export function isOwnBackendListening(): boolean {
  return ownBackendListening;
}

/**
 * Flatpak: a página já aberta só fala com o endereço do backend enquanto o filho
 * atende. Se ele cair, outro programa pode ficar com a porta e receberia o token.
 */
export function isOwnBackendRequestAllowed(url: string): boolean {
  const { origin } = new URL(url);
  return !ownBackendOrigins.has(origin) || (origin === BACKEND_URL && ownBackendListening);
}

export function startPythonServer(): void {
  if (pythonServer) return;
  stopExternalBackendWatchdog();
  backendPortConflictHandled = false;
  externalBackendResponding = false;

  const workspace = prepareBackendWorkspace();
  if (!workspace) return;
  const serverScript = join(workspace, "src", "control_room_server.py");
  if (!existsSync(serverScript)) {
    console.warn("[main] server script not found:", serverScript);
    return;
  }

  let pythonExecutable = "python3";
  if (app.isPackaged && existsSync(PACKAGED_PYTHON_PATH)) {
    pythonExecutable = PACKAGED_PYTHON_PATH;
    const message = `usando runtime Python portátil: ${pythonExecutable}`;
    console.log("[main]", message);
    pushLog("main", message);
  } else if (app.isPackaged) {
    const message =
      `runtime Python portátil ausente em ${PACKAGED_PYTHON_PATH}; ` +
      "usando python3 do PATH como fallback";
    console.warn("[main]", message);
    pushLog("main", message, "warn");
  }

  const child = spawn(
    pythonExecutable,
    [
      "-I",
      "-u",
      serverScript,
      "--host",
      BACKEND_HOST,
      "--port",
      String(BACKEND_PORT),
    ],
    {
      cwd: workspace,
      stdio: ["ignore", "pipe", "pipe"],
      // Process group próprio: se o Electron morrer abruptamente (SIGKILL/
      // GPU crash), o Python filho seria reparentado para init e continuaria
      // ocupando a porta 8472, confundindo o próximo lançamento (entra no
      // branch "reaproveitando backend" com estado inconsistente → tela
      // preta). Com detached=true podemos matar todo o grupo (-pid) no
      // shutdown. O `child.unref()` fica de fora: precisamos do PID vivo.
      detached: true,
      env: sanitizedPythonEnvironment(),
    },
  );
  pythonServer = child;
  ownBackendListening = false;
  const spawnedAt = Date.now();
  emitEvent("process", "backend_spawn", {
    ok: true,
    component: "hub",
    port: BACKEND_PORT,
    packaged: app.isPackaged,
  });

  // A confirmação é deste filho: depois que ele sai, a porta pode ser de outro
  // programa, e a saída que ainda estava no pipe não autoriza mais nada.
  let gone = false;
  let pendingLine = "";
  const revoke = (): void => {
    gone = true;
    if (pythonServer !== child || !ownBackendListening) return;
    ownBackendListening = false;
    ownBackendLostListener?.();
  };
  const confirmListening = (chunk: string): void => {
    if (gone || pythonServer !== child || ownBackendListening) return;
    // O pipe pode entregar a linha em pedaços.
    const lines = (pendingLine + chunk).split("\n");
    pendingLine = lines.pop()!.slice(-OWN_BACKEND_LINE_LIMIT);
    if (!lines.some(line => line.trim() === `${BACKEND_URL}/`)) return;
    ownBackendListening = true;
  };

  child.stdout?.on("data", (data) => {
    confirmListening(data.toString());
    const line = data.toString().trim();
    if (line) {
      console.log("[server]", line);
      pushLog("server", line);
    }
  });
  child.stderr?.on("data", (data) => {
    const text = data.toString().trim();
    if (!text) return;

    // EADDRINUSE é um fluxo recuperável: o Hub reaproveita o backend já ativo.
    // Não espelhar a linha crua "[error]" no Debug evita um falso alarme e a
    // mensagem consolidada abaixo descreve o estado que realmente importa.
    if (!flatpakId() && isBackendPortConflict(null, text)) {
      console.info("[server] backend já ativo; verificando instância existente");
      void handleBackendPortConflict();
      return;
    }

    console.log("[server]", text);
    // stderr do pipeline traz [info]/[warn]/[error] — classifyLevel resolve.
    pushLog("server", text);
  });
  child.on("error", (err) => {
    const message = `falha ao iniciar backend Python: ${err.message}`;
    console.error("[main]", message);
    pushLog("main", message, "error");
    emitEvent("process", "backend_spawn", {
      ok: false,
      component: "hub",
      error: err.message,
    });
  });
  // `exit` vem antes de `close`: a porta fica livre assim que o processo sai.
  child.on("exit", revoke);
  child.on("close", (code) => {
    revoke();
    // No Flatpak, porta ocupada é falha comum: reinicia em vez de reaproveitar.
    const portConflict = !flatpakId() && isBackendPortConflict(code);
    console.log(
      portConflict
        ? `[main] backend filho encerrou: porta ${BACKEND_PORT} já atendida`
        : `[main] server exited (code ${code})`,
    );
    emitEvent("process", "backend_exit", {
      ok: code === 0 || portConflict,
      component: "hub",
      durationMs: Date.now() - spawnedAt,
      code,
      port_conflict: portConflict,
    });
    // A mensagem consolidada de handleBackendPortConflict é o único log do
    // caso recuperável; não duplicar a saída do filho no painel Debug.
    if (portConflict) {
      void handleBackendPortConflict();
    } else if (backendPortConflictHandled) {
      const level = externalBackendResponding ? "warn" : "error";
      pushLog("main", `server exited (code ${code})`, level);
    } else {
      pushLog("main", `server exited (code ${code})`, "warn");
    }
    const wasCurrentServer = pythonServer === child;
    if (wasCurrentServer) pythonServer = null;
    if (wasCurrentServer && !backendPortConflictHandled) {
      scheduleBackendRestart(`saída ${code ?? "desconhecida"}`);
    }
  });
}

// Backend é spawnado com detached:true (process group próprio). Matar só o
// PID deixaria netos (ex.: mpv spawnado pelo servidor) vivos. Mata o grupo
// inteiro (-pid) para garantir liberação da porta e limpeza completa.
function signalBackendGroup(child: ChildProcess, signal: NodeJS.Signals): boolean {
  if (!child.pid) return false;
  try {
    process.kill(-child.pid, signal);
    return true;
  } catch {
    // Grupo pode já ter saído; cai de volta para o kill direto do child.
    return child.kill(signal);
  }
}

function stopPythonServer(): Promise<void> {
  stopBackendReadyPolling();
  stopExternalBackendWatchdog();
  if (backendRestartTimer) {
    clearTimeout(backendRestartTimer);
    backendRestartTimer = null;
  }
  if (backendShutdownPromise) return backendShutdownPromise;
  const child = pythonServer;
  pythonServer = null;
  if (!child) return Promise.resolve();

  const shutdown = terminateChildProcess(child, {
    kill: signal => signalBackendGroup(child, signal),
  }).then((result) => {
    const level = result === "killed" || result === "force-timeout" ? "warn" : "info";
    pushLog("main", `backend shutdown: ${result}`, level);
  });
  const trackedShutdown = shutdown.finally(() => {
    if (backendShutdownPromise === trackedShutdown) backendShutdownPromise = null;
  });
  backendShutdownPromise = trackedShutdown;
  return trackedShutdown;
}

function sanitizedPythonEnvironment(): NodeJS.ProcessEnv {
  const env: NodeJS.ProcessEnv = { ...process.env };
  const unsafePythonKeys = new Set(["PYTHONHOME", "PYTHONPATH", "PYTHONUSERBASE"]);
  for (const key of Object.keys(env)) {
    if (unsafePythonKeys.has(key.toUpperCase())) delete env[key];
  }
  env.PYTHONNOUSERSITE = "1";
  env.PYTHONUNBUFFERED = "1";
  env.IPTV_CONTROL_TOKEN = CONTROL_TOKEN;
  // Backend herda o boot_id do Hub: os eventos dos dois processos ficam na
  // mesma linha do tempo do diagnóstico.
  env.IPTV_BOOT_ID = BOOT_ID;
  return { ...env, ...flatpakBackendEnvironment() };
}

// ── Rede de segurança para o backend Python órfão ───────────────────────────
// `before-quit` só roda em saídas normais. Se o Electron morrer de
// forma abrupta (SIGKILL, GPU crash via SIGTRAP, OOM kill), o Node não passa
// pelo `before-quit` e o filho Python — spawnado com `detached: true` — fica
// reparentado para init, mantendo a porta 8472 ocupada e corrompendo o próximo
// lançamento. Estes handlers cobrem os caminhos restantes.
function killBackendProcessGroupSync(): void {
  const child = pythonServer as (ChildProcess & { pid?: number }) | null;
  if (!child || child.exitCode !== null || child.signalCode !== null) return;
  const pid = child.pid;
  pythonServer = null;
  if (!pid) return;
  try {
    // SIGTERM para o grupo inteiro; força saída limpa do servidor (libera porta).
    process.kill(-pid, "SIGTERM");
  } catch {
    /* grupo já saiu */
  }
}


export function installBackendShutdown(): void {
  // `exit` roda em TUDO que não seja SIGKILL/SIGSEGV não-tratado (incluindo
  // SIGTRAP do GPU crash, SIGINT, SIGTERM, app.exit()). Síncrono, sem async.
  process.on("exit", killBackendProcessGroupSync);
  // Sinais fatais: disparam app.quit() (que aciona before-quit) mas registramos
  // também para garantir execução mesmo se before-quit for interrompido.
  for (const signal of ["SIGINT", "SIGTERM", "SIGHUP"] as NodeJS.Signals[]) {
    process.on(signal, () => {
      killBackendProcessGroupSync();
      app.quit();
    });
  }

  let exitAfterBackendShutdown = false;
  app.on("before-quit", (event) => {
    beginQuit();
    if (exitAfterBackendShutdown) {
      return;
    }
    if (!pythonServer) {
      void stopPythonServer();
      return;
    }
    event.preventDefault();
    exitAfterBackendShutdown = true;
    void stopPythonServer().finally(() => app.exit(0));
  });
}
