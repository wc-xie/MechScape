const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const Module = require("node:module");
const ts = require("typescript");

const filename = path.resolve(__dirname, "../src/features/registration/PreviewQueue.ts");
const compiled = new Module(filename, module);
compiled.paths = module.paths;
compiled._compile(ts.transpileModule(fs.readFileSync(filename, "utf8"), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText, filename);
const { PreviewQueue, isCurrentPreview } = compiled.exports;

function fixture() {
  let now = 0, id = 0;
  const timers = new Map(), calls = [], states = [];
  const clock = {
    now: () => now,
    later: (callback, delay) => { timers.set(++id, { at: now + delay, callback }); return id; },
    clear: id => timers.delete(id),
  };
  const tick = milliseconds => {
    const end = now + milliseconds;
    for (;;) {
      const next = [...timers].filter(([, timer]) => timer.at <= end).sort((a, b) => a[1].at - b[1].at)[0];
      if (!next) break;
      timers.delete(next[0]); now = next[1].at; next[1].callback();
    }
    now = end;
  };
  const queue = new PreviewQueue((input, signal) => new Promise((resolve, reject) => calls.push({ input, signal, resolve, reject, at: now })), state => states.push(state), 150, clock);
  return { queue, calls, states, tick, latest: () => states.at(-1) };
}
const flush = async () => { await Promise.resolve(); await Promise.resolve(); };

test("continuous dragging is throttled, not indefinitely debounced, with one request in flight", async () => {
  const f = fixture();
  f.queue.update("a", "a"); f.tick(50);
  f.queue.update("b", "b"); f.tick(50);
  f.queue.update("c", "c"); f.tick(50);
  assert.deepEqual(f.calls.map(call => call.input), ["c"]);
  f.queue.update("d", "d"); f.tick(50);
  f.queue.update("e", "e"); f.tick(150);
  assert.equal(f.calls.length, 1);
  f.calls[0].resolve("preview-c"); await flush();
  assert.equal(f.latest().status, "updating");
  assert.equal(f.latest().value, "preview-c", "keep the last overlay visible while the latest input is queued");
  assert.equal(isCurrentPreview(f.latest(), "e"), false);
  f.tick(0);
  assert.deepEqual(f.calls.map(call => call.input), ["c", "e"]);
  f.calls[1].resolve("preview-e"); await flush();
  assert.equal(isCurrentPreview(f.latest(), "e"), true);
});

test("fast responses still respect the request interval and invalidate commit immediately", async () => {
  const f = fixture();
  f.queue.update("a", "a", true); f.tick(0);
  f.calls[0].resolve("preview-a"); await flush();
  assert.equal(isCurrentPreview(f.latest(), "a"), true);
  f.tick(20); f.queue.update("b", "b");
  assert.equal(isCurrentPreview(f.latest(), "b"), false);
  f.tick(129); assert.equal(f.calls.length, 1);
  f.tick(1); assert.equal(f.calls[1].at, 150);
});

test("method changes and cancellation abort old requests and reject late responses", async () => {
  const f = fixture();
  f.queue.update("old", "old", true); f.tick(0);
  f.queue.cancel();
  assert.equal(f.calls[0].signal.aborted, true);
  f.queue.update("new", "new", true); f.tick(0);
  f.calls[1].resolve("new-result"); await flush();
  f.calls[0].resolve("late-old-result"); await flush();
  assert.equal(f.latest().value, "new-result");
  assert.equal(isCurrentPreview(f.latest(), "new"), true);
});

test("transient invalid drag geometry does not overwrite a newer pending preview with an error", async () => {
  const f = fixture();
  f.queue.update("invalid", "invalid", true); f.tick(0);
  f.queue.update("valid", "valid");
  f.calls[0].reject(new Error("non-collinear landmarks required")); await flush();
  assert.equal(f.latest().error, "");
  f.tick(150);
  f.calls[1].resolve("recovered"); await flush();
  assert.equal(isCurrentPreview(f.latest(), "valid"), true);
});

test("latest preview errors retain the previous overlay but never a committable candidate", async () => {
  const f = fixture();
  f.queue.update("good", "good", true); f.tick(0);
  f.calls[0].resolve("good-result"); await flush();
  f.queue.update("bad", "bad"); f.tick(150);
  f.calls[1].reject(new Error("duplicate landmarks")); await flush();
  assert.equal(f.latest().status, "error");
  assert.match(f.latest().error, /duplicate landmarks/);
  assert.equal(f.latest().value, "good-result");
  assert.equal(isCurrentPreview(f.latest(), "bad"), false);
  assert.equal(isCurrentPreview(f.latest(), "good"), false);
});

test("closing clears queued work and ignores in-flight results without post-unmount updates", async () => {
  const f = fixture();
  f.queue.update("a", "a", true); f.tick(0);
  f.queue.update("b", "b");
  const count = f.states.length;
  f.queue.dispose();
  assert.equal(f.calls[0].signal.aborted, true);
  f.calls[0].resolve("closed"); await flush(); f.tick(1000);
  assert.equal(f.states.length, count);
  assert.equal(f.calls.length, 1);
  const queued = fixture();
  queued.queue.update("a", "a"); queued.queue.dispose(); queued.tick(1000);
  assert.equal(queued.calls.length, 0);
});

test("turning live mode off can keep a current result without accepting a different parameter key", async () => {
  const f = fixture();
  f.queue.update("a", "a", true); f.tick(0);
  f.calls[0].resolve(0); await flush();
  f.queue.cancel(false);
  assert.equal(isCurrentPreview(f.latest(), "a"), true);
  assert.equal(isCurrentPreview(f.latest(), "changed"), false);
  f.queue.cancel();
  assert.equal(f.latest().value, null);
  assert.equal(f.latest().status, "idle");
});
