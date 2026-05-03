import { nativeTheme, app, BrowserWindow, ipcMain, shell } from "electron";
import { dirname, join } from "path";
import { fileURLToPath } from "url";
import { spawn } from "child_process";
import { existsSync } from "fs";
import __cjs_mod__ from "node:module";
const __filename = import.meta.filename;
const __dirname = import.meta.dirname;
const require2 = __cjs_mod__.createRequire(import.meta.url);
const __dirname$1 = dirname(fileURLToPath(import.meta.url));
nativeTheme.themeSource = "dark";
const BACKEND_PORT = 8472;
const BACKEND_HOST = "127.0.0.1";
const ROOT = join(__dirname$1, "..", "..", "..");
const SERVER_SCRIPT = join(ROOT, "src", "control_room_server.py");
let mainWindow = null;
let pythonServer = null;
function startPythonServer() {
  return new Promise((resolve) => {
    if (!existsSync(SERVER_SCRIPT)) {
      console.error("[main] server script not found:", SERVER_SCRIPT);
      resolve();
      return;
    }
    pythonServer = spawn("python3", [SERVER_SCRIPT, "--host", BACKEND_HOST, "--port", String(BACKEND_PORT)], {
      cwd: ROOT,
      stdio: ["ignore", "pipe", "pipe"],
      detached: false
    });
    pythonServer.stdout?.on("data", (data) => {
      const line = data.toString().trim();
      if (line.startsWith("http")) {
        resolve();
      }
    });
    pythonServer.stderr?.on("data", (data) => {
      const text = data.toString().trim();
      if (text) console.log("[server]", text);
    });
    pythonServer.on("close", (code) => {
      console.log(`[main] server exited (code ${code})`);
      pythonServer = null;
    });
    setTimeout(resolve, 3e3);
  });
}
function stopPythonServer() {
  if (pythonServer) {
    pythonServer.kill("SIGTERM");
    pythonServer = null;
  }
}
function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1440,
    height: 900,
    minWidth: 1024,
    minHeight: 640,
    backgroundColor: "#07070D",
    titleBarStyle: "hidden",
    titleBarOverlay: {
      color: "#07070D",
      symbolColor: "#7C3AED",
      height: 36
    },
    webPreferences: {
      preload: join(__dirname$1, "..", "preload", "index.js"),
      contextIsolation: true,
      nodeIntegration: false,
      webSecurity: false
      // allow localhost API calls
    },
    show: false,
    icon: existsSync(join(ROOT, "assets", "icon.png")) ? join(ROOT, "assets", "icon.png") : void 0
  });
  mainWindow.once("ready-to-show", () => {
    mainWindow?.show();
  });
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    shell.openExternal(url);
    return { action: "deny" };
  });
  if (process.env.ELECTRON_RENDERER_URL) {
    mainWindow.loadURL(process.env.ELECTRON_RENDERER_URL);
  } else {
    mainWindow.loadFile(join(__dirname$1, "..", "renderer", "index.html"));
  }
}
app.whenReady().then(async () => {
  await startPythonServer();
  createWindow();
  app.on("activate", () => {
    if (BrowserWindow.getAllWindows().length === 0) {
      createWindow();
    }
  });
});
app.on("window-all-closed", () => {
  stopPythonServer();
  if (process.platform !== "darwin") {
    app.quit();
  }
});
app.on("before-quit", () => {
  stopPythonServer();
});
ipcMain.handle("mpv:play", async (_event, url, title) => {
  const mpvArgs = [
    "--title=" + title,
    "--force-media-title=" + title,
    url
  ];
  spawn("mpv", mpvArgs, { detached: true, stdio: "ignore" }).unref();
  return { ok: true };
});
ipcMain.handle("shell:open", async (_event, url) => {
  shell.openExternal(url);
  return { ok: true };
});
