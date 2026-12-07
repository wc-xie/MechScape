const assert = require("node:assert/strict");
const { EventEmitter } = require("node:events");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const source = fs.readFileSync(process.env.MECHSCAPE_TEST_MAIN || path.join(__dirname, "../electron/main.cjs"), "utf8");
const settle = async () => { for (let index = 0; index < 20; index++) await new Promise(setImmediate); };

function boot({ locked = true, holdHealth = false, holdLoad = false, platform = "darwin" } = {}) {
  const app = new EventEmitter();
  const windows = []; const children = []; const errors = []; const health = [];
  const ipc = new Map(); const cookies = []; let cacheClears = 0;
  let ready = false; let resolveReady;
  const readiness = new Promise((resolve) => { resolveReady = resolve; });
  Object.assign(app, {
    isPackaged: true, setName() {}, requestSingleInstanceLock: () => locked,
    whenReady: () => readiness, isReady: () => ready,
    getPath: () => "/tmp/mechscape-lifecycle-test",
    quit() { app.emit("before-quit"); app.quitCount = (app.quitCount || 0) + 1; },
  });
  class Window extends EventEmitter {
    constructor(options) {
      super(); this.options = options; this.destroyed = false; this.loading = true;
      this.focusCount = 0; this.showCount = 0; this.minimized = false;
      const contents = new EventEmitter();
      Object.assign(contents, {
        destroyed: false, sent: [], isDestroyed: () => contents.destroyed,
        isLoading: () => { this.assertLive(); assert.ok(!contents.destroyed); return this.loading; },
        send: (...args) => { this.assertLive(); assert.ok(!contents.destroyed); contents.sent.push(args); },
        setWindowOpenHandler() {},
      });
      this.webContents = contents; windows.push(this);
    }
    assertLive() { if (this.destroyed) throw new TypeError("Object has been destroyed"); }
    isDestroyed() { return this.destroyed; }
    isMinimized() { this.assertLive(); return this.minimized; }
    restore() { this.assertLive(); this.minimized = false; }
    focus() { this.assertLive(); this.focusCount++; }
    show() { this.assertLive(); this.showCount++; }
    loadURL(url) {
      assert.ok(cacheClears > 0, "clear the old renderer cache before loading the app");
      this.url = url;
      this.loaded = new Promise((resolve) => { this.resolveLoad = resolve; });
      if (!holdLoad) queueMicrotask(() => this.finishLoad());
      return this.loaded;
    }
    finishLoad() {
      this.loading = false; this.webContents.emit("did-finish-load");
      this.emit("ready-to-show"); this.resolveLoad?.();
    }
    close() { this.destroyed = true; this.webContents.destroyed = true; this.emit("closed"); }
    static getAllWindows() { return windows.filter((window) => !window.destroyed); }
  }
  const modules = {
    electron: { app, BrowserWindow: Window,
      dialog: { showErrorBox: (...args) => errors.push(args),
        showOpenDialog: async (window) => { window.assertLive(); return { canceled: true }; },
        showSaveDialog: async (window) => { window.assertLive(); return { canceled: true }; } },
      ipcMain: { handle: (name, handler) => ipc.set(name, handler) },
      session: { defaultSession: { clearCache: async () => { cacheClears++; },
        cookies: { set: async (cookie) => cookies.push(cookie) } } },
    },
    child_process: { spawn: (command, args, options) => {
      const child = new EventEmitter();
      Object.assign(child, { command, args, options, exitCode: null, signalCode: null, killed: false,
        stdout: new EventEmitter(), stderr: new EventEmitter(),
        stdin: options.stdio[0] === "ignore" ? null : { end() { child.stdinEnded = true; } },
        kill() { child.killed = true; } });
      children.push(child); return child;
    } },
    fs: { existsSync: () => true },
    net: { createServer: () => {
      const server = new EventEmitter();
      server.listen = (_port, _host, callback) => { queueMicrotask(callback); return server; };
      server.close = (callback) => callback(); server.address = () => ({ port: 8760 });
      return server;
    } },
    http: { get: (_url, callback) => {
      const request = new EventEmitter(); request.setTimeout = () => request;
      request.destroy = () => {};
      const respond = () => callback({ statusCode: 200, resume() {} });
      if (holdHealth) health.push(respond); else queueMicrotask(respond);
      return request;
    } },
  };
  const context = vm.createContext({ require: (name) => modules[name] || require(name),
    __dirname: path.join(__dirname, "../electron"),
    process: { argv: ["MechScape"], platform, pid: 123, resourcesPath: "/app/Resources", env: {} },
    console: { log() {}, error() {} }, setTimeout, clearTimeout });
  vm.runInContext(source, context, { filename: "electron/main.cjs" });
  return { app, windows, children, errors, ipc, cookies, health,
    cacheClears: () => cacheClears,
    async start() { ready = true; resolveReady(); await settle(); } };
}

test("second launch after closing the macOS window recreates it without another sidecar", async () => {
  const host = boot(); await host.start(); host.windows[0].close();
  assert.doesNotThrow(() => host.app.emit("second-instance", {}, [])); await settle();
  assert.equal(host.windows.length, 2); assert.equal(host.children.length, 1);
  assert.deepEqual(host.errors, []);
});

test("destroyed window handles are rejected even without a closed callback", async () => {
  const host = boot(); await host.start(); host.windows[0].destroyed = true;
  assert.doesNotThrow(() => host.app.emit("second-instance", {}, [])); await settle();
  assert.equal(host.windows.length, 2);
});

test("Dock activation reuses the running sidecar and restores minimized windows", async () => {
  const host = boot(); await host.start(); host.windows[0].minimized = true;
  host.app.emit("second-instance", {}, []); assert.equal(host.windows[0].minimized, false);
  host.windows[0].close(); host.app.emit("activate"); await settle();
  assert.equal(host.windows.length, 2); assert.equal(host.children.length, 1);
});

test("startup and repeated activation share one service/window creation", async () => {
  const host = boot({ holdHealth: true }); await host.start();
  host.app.emit("activate"); host.app.emit("second-instance", {}, []); await settle();
  assert.equal(host.children.length, 1);
  host.health.splice(0).forEach((respond) => respond()); await settle();
  assert.equal(host.windows.length, 1); assert.equal(host.children.length, 1);
});

test("opening a snapshot with no window queues it for the replacement renderer", async () => {
  const host = boot(); await host.start(); const old = host.windows[0]; old.close();
  assert.doesNotThrow(() => host.app.emit("open-file", { preventDefault() {} }, "/data/sample.mscape"));
  await settle(); assert.equal(host.windows.length, 2);
  assert.deepEqual(host.windows[1].webContents.sent, [["snapshot:open", "/data/sample.mscape"]]);
  assert.deepEqual(old.webContents.sent, []);
});

test("snapshot delivery waits for a loading renderer and skips destroyed webContents", async () => {
  const host = boot({ holdLoad: true }); await host.start(); const window = host.windows[0];
  host.app.emit("open-file", { preventDefault() {} }, "/data/loading.mscape");
  assert.equal(window.webContents.sent.length, 0); window.finishLoad(); await settle();
  assert.deepEqual(window.webContents.sent, [["snapshot:open", "/data/loading.mscape"]]);
  window.webContents.destroyed = true;
  assert.doesNotThrow(() => host.children[0].emit("exit", 1, null));
  assert.doesNotThrow(() => host.app.emit("open-file", { preventDefault() {} }, "/data/later.mscape"));
});

test("closing during renderer load makes late ready/load callbacks harmless", async () => {
  const host = boot({ holdLoad: true }); await host.start(); const window = host.windows[0];
  window.close(); assert.doesNotThrow(() => window.finishLoad()); await settle();
  assert.equal(window.showCount, 0); assert.deepEqual(host.errors, []);
});

test("sidecar exit with no window is safe and reopening restarts only the dead service", async () => {
  const host = boot(); await host.start(); host.windows[0].close();
  host.children[0].exitCode = 1;
  assert.doesNotThrow(() => host.children[0].emit("exit", 1, null));
  host.app.emit("activate"); await settle();
  assert.equal(host.children.length, 2); assert.equal(host.windows.length, 2);
});

test("quitting during service startup does not create a late window", async () => {
  const host = boot({ holdHealth: true }); await host.start(); host.app.quit();
  host.health.splice(0).forEach((respond) => respond()); await settle();
  assert.equal(host.windows.length, 0); assert.equal(host.children[0].killed, true);
});

test("a secondary process never starts a service or creates a window", async () => {
  const host = boot({ locked: false }); await host.start();
  assert.equal(host.children.length, 0); assert.equal(host.windows.length, 0);
});

test("queued native dialogs reject a closed parent without calling Electron", async () => {
  const host = boot(); await host.start(); host.windows[0].close();
  assert.equal(await host.ipc.get("dialog:open")({}, "project"), null);
  assert.equal(await host.ipc.get("dialog:save-snapshot")({}, "test"), null);
  assert.equal(await host.ipc.get("dialog:editable-copy")({}), null);
});

test("quitting stops the service and suppresses later activation/crash callbacks", async () => {
  const host = boot(); await host.start(); const window = host.windows[0];
  host.app.quit(); window.close(); host.app.emit("activate"); await settle();
  assert.doesNotThrow(() => host.children[0].emit("exit", 0, null));
  assert.equal(host.children[0].killed, true); assert.equal(host.windows.length, 1);
});

test("activation while the closing window is still loading opens its replacement", async () => {
  const host = boot({ holdLoad: true }); await host.start(); const old = host.windows[0];
  old.close(); host.app.emit("activate"); old.finishLoad(); await settle();
  assert.equal(host.windows.length, 2); assert.equal(host.children.length, 1);
  host.windows[1].finishLoad(); await settle(); assert.deepEqual(host.errors, []);
});

test("a delayed old-window closed event cannot clear the replacement window", async () => {
  const host = boot(); await host.start(); const old = host.windows[0];
  old.destroyed = true; host.app.emit("second-instance", {}, []); await settle();
  old.emit("closed"); host.app.emit("activate"); await settle();
  assert.equal(host.windows.length, 2); assert.ok(host.windows[1].focusCount > 0);
});

test("a snapshot received before app readiness is delivered once after startup", async () => {
  const host = boot();
  host.app.emit("open-file", { preventDefault() {} }, "/data/early.mscape");
  assert.equal(host.children.length, 0); await host.start();
  assert.deepEqual(host.windows[0].webContents.sent, [["snapshot:open", "/data/early.mscape"]]);
});

test("a live renderer still receives service-crash notifications", async () => {
  const host = boot(); await host.start(); host.children[0].exitCode = 1;
  host.children[0].emit("exit", 1, null);
  const message = host.windows[0].webContents.sent[0];
  assert.equal(message[0], "sidecar:crashed"); assert.equal(message[1].code, 1);
});

test("opening and reopening bypass stale HTTP cache without replacing the session cookie", async () => {
  const host = boot(); await host.start();
  assert.equal(host.cacheClears(), 1); assert.equal(host.cookies.length, 1);
  host.windows[0].close(); host.app.emit("activate"); await settle();
  assert.equal(host.cacheClears(), 2); assert.equal(host.cookies.length, 1);
  assert.equal(host.children.length, 1);
});

test("Windows launches the bundled executable without stdin and watches Electron's PID", async () => {
  const host = boot({ platform: "win32" }); await host.start();
  const child = host.children[0];
  assert.equal(child.command, path.join("/app/Resources", "sidecar", "mechscape-server", "mechscape-server.exe"));
  assert.deepEqual(Array.from(child.args.slice(0, 3)), ["--port", "8760", "--token"]);
  assert.ok(child.args[3].length > 32);
  assert.equal(child.options.windowsHide, true);
  assert.deepEqual(Array.from(child.options.stdio), ["ignore", "pipe", "pipe"]);
  assert.equal(child.stdin, null);
  assert.equal(child.options.env.MECHSCAPE_PARENT_PID, "123");
  assert.equal(child.options.env.MECHSCAPE_WEB_DIST, path.join("/app/Resources", "web"));
  assert.equal(host.windows[0].options.titleBarStyle, "default");
  assert.equal(host.cookies[0].httpOnly, true);
  assert.deepEqual(host.errors, []);
});

test("closing the last Windows window exits and stops the sidecar without an stdin handle", async () => {
  const host = boot({ platform: "win32" }); await host.start();
  host.windows[0].close();
  assert.doesNotThrow(() => host.app.emit("window-all-closed"));
  assert.equal(host.app.quitCount, 1);
  assert.equal(host.children[0].killed, true);
  host.app.emit("activate"); await settle();
  assert.equal(host.windows.length, 1);
  assert.equal(host.children.length, 1);
  assert.deepEqual(host.errors, []);
});

test("a Windows snapshot association focuses the existing window and delivers the path", async () => {
  const host = boot({ platform: "win32" }); await host.start();
  const snapshot = "C:\\Users\\Researcher\\My Experiments\\Kidney.MSCAPE";
  host.windows[0].minimized = true;
  host.app.emit("second-instance", {}, ["C:\\Program Files\\MechScape\\MechScape.exe", snapshot]);
  await settle();
  assert.equal(host.windows[0].minimized, false);
  assert.equal(host.windows[0].focusCount, 1);
  assert.deepEqual(host.windows[0].webContents.sent, [["snapshot:open", snapshot]]);
  assert.equal(host.children.length, 1);
  assert.equal(host.windows.length, 1);
});
