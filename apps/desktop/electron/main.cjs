const { app, BrowserWindow, dialog, ipcMain, session } = require("electron");
const { spawn } = require("child_process");
const crypto = require("crypto");
const fs = require("fs");
const http = require("http");
const net = require("net");
const path = require("path");

let mainWindow = null;
let sidecar = null;
let sidecarUrl = null;
let openingWindow = null;
let sidecarError = null;
let pendingSnapshot = process.argv.find((arg) => arg.toLowerCase().endsWith(".mscape")) || null;
const isDev = Boolean(process.env.VITE_DEV_SERVER_URL);

app.setName("MechScape");
const hasInstanceLock = app.requestSingleInstanceLock();
if (!hasInstanceLock) app.quit();

app.on("second-instance", (_event, argv) => {
  const snapshot = argv.find((arg) => arg.toLowerCase().endsWith(".mscape"));
  if (snapshot) deliverSnapshot(snapshot);
  void openMainWindow();
});

app.on("open-file", (event, filePath) => {
  event.preventDefault();
  deliverSnapshot(filePath);
  if (app.isReady()) void openMainWindow();
});

function liveMainWindow() {
  if (mainWindow?.isDestroyed()) mainWindow = null;
  return mainWindow;
}

function liveWebContents() {
  const contents = liveMainWindow()?.webContents;
  return contents && !contents.isDestroyed() ? contents : null;
}

function deliverSnapshot(filePath) {
  const contents = liveWebContents();
  if (contents && !contents.isLoading() && !app.isQuitting) {
    contents.send("snapshot:open", filePath);
    pendingSnapshot = null;
  } else {
    pendingSnapshot = filePath;
  }
}

function freePort(preferred = 8760) {
  return new Promise((resolve) => {
    const probe = net.createServer();
    probe.once("error", () => {
      const fallback = net.createServer();
      fallback.listen(0, "127.0.0.1", () => {
        const address = fallback.address();
        const port = typeof address === "object" && address ? address.port : 0;
        fallback.close(() => resolve(port));
      });
    });
    probe.listen(preferred, "127.0.0.1", () => probe.close(() => resolve(preferred)));
  });
}

function pythonCommand() {
  if (process.env.MECHSCAPE_PYTHON) return process.env.MECHSCAPE_PYTHON;
  const repository = path.resolve(__dirname, "..", "..", "..");
  const candidates = process.platform === "win32"
    ? [path.join(repository, ".venv", "Scripts", "python.exe"),
       ...(process.env.CONDA_PREFIX ? [path.join(process.env.CONDA_PREFIX, "python.exe")] : [])]
    : [path.join(repository, ".venv", "bin", "python"),
       ...(process.env.VIRTUAL_ENV ? [path.join(process.env.VIRTUAL_ENV, "bin", "python")] : []),
       ...(process.env.CONDA_PREFIX ? [path.join(process.env.CONDA_PREFIX, "bin", "python")] : [])];
  return candidates.find((candidate) => fs.existsSync(candidate)) || (process.platform === "win32" ? "python" : "python3");
}

function spawnSidecar(port, token) {
  const repository = path.resolve(__dirname, "..", "..", "..");
  const executableName = process.platform === "win32" ? "mechscape-server.exe" : "mechscape-server";
  const packagedCandidates = [path.join(
    process.resourcesPath,
    "sidecar",
    "mechscape-server",
    executableName,
  ), path.join(process.resourcesPath, "sidecar", executableName)];
  const packaged = packagedCandidates.find((candidate) => fs.existsSync(candidate));
  const usingPackaged = app.isPackaged && Boolean(packaged);
  const command = usingPackaged ? packaged : pythonCommand();
  const args = usingPackaged
    ? ["--port", String(port), "--token", token]
    : ["-m", "mechscape.cli", "serve", "--port", String(port), "--token", token];
  const environment = {
    ...process.env,
    PYTHONUNBUFFERED: "1",
    ...(!app.isPackaged ? { PYTHONPATH: path.join(repository, "src") } : {}),
    // The server watches this pipe and exits if Electron crashes or is force-killed.
    MECHSCAPE_PARENT_PIPE: "1",
    // Windows sidecars watch this process handle instead of reading stdin.
    MECHSCAPE_PARENT_PID: String(process.pid),
    MPLCONFIGDIR: path.join(app.getPath("userData"), "matplotlib"),
    MECHSCAPE_WEB_DIST: app.isPackaged
      ? path.join(process.resourcesPath, "web")
      : path.join(__dirname, "..", "dist"),
  };
  sidecarError = null;
  const child = spawn(command, args, {
    cwd: usingPackaged ? process.resourcesPath : repository,
    env: environment,
    // On Windows a blocked stdin read in the sidecar stalls other handle
    // operations, so the sidecar gets no stdin and watches our PID instead.
    stdio: [process.platform === "win32" ? "ignore" : "pipe", "pipe", "pipe"],
    windowsHide: true,
  });
  sidecar = child;
  child.stdout.on("data", (chunk) => console.log(`[sidecar] ${chunk}`));
  child.stderr.on("data", (chunk) => console.error(`[sidecar] ${chunk}`));
  child.on("error", (error) => { if (sidecar === child) sidecarError = error; });
  child.on("exit", (code, signal) => {
    if (!app.isQuitting && sidecar === child) {
      liveWebContents()?.send("sidecar:crashed", { code, signal });
    }
  });
}

function waitForSidecar(url, timeoutMs = 120000) {
  const started = Date.now();
  const child = sidecar;
  return new Promise((resolve, reject) => {
    const poll = () => {
      const request = http.get(url, (response) => {
        response.resume();
        if (response.statusCode === 200) resolve();
        else retry();
      });
      request.on("error", retry);
      request.setTimeout(1000, () => request.destroy());
    };
    const retry = () => {
      if (app.isQuitting) return resolve();
      if (sidecar === child && sidecarError) return reject(sidecarError);
      if (!child || child.exitCode !== null || child.signalCode != null) return reject(new Error(`MechScape service exited with code ${child?.exitCode}`));
      if (Date.now() - started > timeoutMs) return reject(new Error("MechScape service did not start in time"));
      setTimeout(poll, 250);
    };
    poll();
  });
}

async function setSessionCookie(url, token) {
  await session.defaultSession.cookies.set({
    url,
    name: "mechscape_session",
    value: token,
    httpOnly: true,
    secure: false,
    sameSite: "strict",
  });
}

function openMainWindow() {
  if (!hasInstanceLock || app.isQuitting) return Promise.resolve(null);
  const existing = liveMainWindow();
  if (existing) {
    if (existing.isMinimized()) existing.restore();
    existing.focus();
    return Promise.resolve(existing);
  }
  // Startup, Dock activation, and second-instance events can arrive together.
  if (openingWindow) return openingWindow.then(() => openMainWindow());
  openingWindow = createWindow().catch((error) => {
    if (!app.isQuitting) {
      dialog.showErrorBox("MechScape could not start", error.stack || String(error));
      app.quit();
    }
    return null;
  }).finally(() => { openingWindow = null; });
  return openingWindow;
}

async function createWindow() {
  // macOS keeps the app and its service alive after the last window closes.
  if (!sidecar || sidecar.exitCode !== null || sidecar.signalCode != null || sidecar.killed || sidecarError) {
    const port = await freePort(Number(process.env.MECHSCAPE_PORT || 8760));
    if (app.isQuitting) return null;
    const token = crypto.randomBytes(32).toString("base64url");
    sidecarUrl = `http://127.0.0.1:${port}`;
    spawnSidecar(port, token);
    await waitForSidecar(`${sidecarUrl}/`);
    if (app.isQuitting) return null;
    await setSessionCookie(sidecarUrl, token);
    if (isDev) await setSessionCookie(process.env.VITE_DEV_SERVER_URL, token);
  }
  // Keep persisted projects and login state, but never reuse an older app shell.
  await session.defaultSession.clearCache();
  if (app.isQuitting) return null;
  const url = sidecarUrl;
  const window = new BrowserWindow({
    width: 1480,
    height: 940,
    minWidth: 1080,
    minHeight: 680,
    backgroundColor: "#111719",
    titleBarStyle: process.platform === "darwin" ? "hiddenInset" : "default",
    show: false,
    webPreferences: {
      preload: path.join(__dirname, "preload.cjs"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });
  mainWindow = window;
  window.on("closed", () => { if (mainWindow === window) mainWindow = null; });

  window.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
  window.webContents.on("will-navigate", (event, destination) => {
    const allowed = destination.startsWith(url) || (isDev && destination.startsWith(process.env.VITE_DEV_SERVER_URL));
    if (!allowed) event.preventDefault();
  });
  window.once("ready-to-show", () => {
    if (!window.isDestroyed() && !app.isQuitting) window.show();
  });
  window.webContents.on("did-finish-load", () => {
    if (mainWindow === window && !window.isDestroyed() && pendingSnapshot) {
      deliverSnapshot(pendingSnapshot);
    }
  });
  try {
    await window.loadURL(isDev ? process.env.VITE_DEV_SERVER_URL : `${url}/app/index.html`);
  } catch (error) {
    if (!window.isDestroyed() && !app.isQuitting) throw error;
  }
  return window.isDestroyed() ? null : window;
}

ipcMain.handle("dialog:open", async (_event, kind) => {
  const window = liveMainWindow();
  if (!window || app.isQuitting) return null;
  const filters = kind === "snapshot"
    ? [{ name: "MechScape snapshots", extensions: ["mscape"] }]
    : kind === "plugin"
      ? [{ name: "MechScape plugins", extensions: ["mscape-plugin"] }]
    : kind === "recipe"
      ? [{ name: "Force processing recipes", extensions: ["jpk-proc-force", "zip", "json"] }]
    : kind === "project"
      ? [{ name: "MechScape projects", extensions: ["yaml", "yml"] }]
      : [];
  const result = await dialog.showOpenDialog(window, {
    properties: kind === "folder"
      ? ["openDirectory"]
      : kind === "project"
        ? ["openFile", "openDirectory"]
        : ["openFile"],
    filters,
  });
  return result.canceled ? null : result.filePaths[0];
});

ipcMain.handle("dialog:save-snapshot", async (_event, suggestedName) => {
  const window = liveMainWindow();
  if (!window || app.isQuitting) return null;
  const result = await dialog.showSaveDialog(window, {
    defaultPath: suggestedName || "experiment.mscape",
    filters: [{ name: "MechScape snapshot", extensions: ["mscape"] }],
  });
  return result.canceled ? null : result.filePath;
});

ipcMain.handle("dialog:editable-copy", async () => {
  const window = liveMainWindow();
  if (!window || app.isQuitting) return null;
  const result = await dialog.showOpenDialog(window, {
    title: "Choose a folder for the editable project",
    properties: ["openDirectory", "createDirectory"],
  });
  return result.canceled ? null : result.filePaths[0];
});

app.whenReady().then(openMainWindow).catch((error) => {
  dialog.showErrorBox("MechScape could not start", error.stack || String(error));
  app.quit();
});

app.on("window-all-closed", () => {
  if (process.platform !== "darwin") app.quit();
});

app.on("activate", () => {
  void openMainWindow();
});

app.on("before-quit", () => {
  app.isQuitting = true;
  if (sidecar && sidecar.exitCode === null) {
    sidecar.stdin?.end();
    sidecar.kill();
  }
});
