export interface PreviewState<T> {
  status: "idle" | "updating" | "ready" | "error";
  value: T | null;
  resultKey: string | null;
  error: string;
}

export const emptyPreview = <T>(): PreviewState<T> => ({ status: "idle", value: null, resultKey: null, error: "" });
export const isCurrentPreview = <T>(state: PreviewState<T>, key: string): boolean =>
  state.status === "ready" && state.value !== null && state.resultKey === key;

interface Clock {
  now(): number;
  later(callback: () => void, delay: number): unknown;
  clear(timer: unknown): void;
}

const clock: Clock = {
  now: () => performance.now(),
  later: (callback, delay) => setTimeout(callback, delay),
  clear: timer => clearTimeout(timer as ReturnType<typeof setTimeout>),
};

/** One request at a time, with throttled latest-input updates during a drag. */
export class PreviewQueue<I, O> {
  private state = emptyPreview<O>();
  private pending: { key: string; input: I } | null = null;
  private active: AbortController | null = null;
  private timer: unknown = null;
  private epoch = 0;
  private disposed = false;
  private lastStart: number;

  constructor(
    private run: (input: I, signal: AbortSignal) => Promise<O>,
    private publish: (state: PreviewState<O>) => void,
    private interval = 150,
    private timing: Clock = clock,
  ) { this.lastStart = timing.now(); }

  update(key: string, input: I, immediate = false) {
    if (this.disposed) return;
    this.pending = { key, input };
    this.emit({ ...this.state, status: "updating", error: "" });
    this.schedule(immediate);
  }

  cancel(clear = true) {
    this.stop();
    if (!this.disposed) this.emit(clear ? emptyPreview<O>() : {
      ...this.state, status: this.state.value !== null ? "ready" : "idle", error: "",
    });
  }

  dispose() { this.disposed = true; this.stop(); }

  private stop() {
    this.epoch++;
    if (this.timer !== null) this.timing.clear(this.timer);
    this.timer = null;
    this.pending = null;
    this.active?.abort();
    this.active = null;
  }

  private emit(state: PreviewState<O>) { this.state = state; this.publish(state); }
  private queuedKey() { return this.pending?.key; }

  private schedule(immediate = false) {
    if (this.active || !this.pending || this.disposed) return;
    if (this.timer !== null) {
      if (!immediate) return;
      this.timing.clear(this.timer);
    }
    const delay = immediate ? 0 : Math.max(0, this.lastStart + this.interval - this.timing.now());
    this.timer = this.timing.later(() => { this.timer = null; void this.start(); }, delay);
  }

  private async start() {
    const input = this.pending;
    if (!input || this.active || this.disposed) return;
    this.pending = null;
    const controller = new AbortController();
    const epoch = this.epoch;
    this.active = controller;
    this.lastStart = this.timing.now();
    try {
      const value = await this.run(input.input, controller.signal);
      if (epoch !== this.epoch || this.disposed) return;
      if (this.queuedKey() === input.key) this.pending = null;
      this.emit({ value, resultKey: input.key, error: "", status: this.pending ? "updating" : "ready" });
    } catch (cause) {
      if (epoch !== this.epoch || this.disposed) return;
      this.emit({ ...this.state, status: this.pending ? "updating" : "error", error: this.pending ? "" : String(cause) });
    } finally {
      if (epoch === this.epoch && this.active === controller) {
        this.active = null;
        this.schedule();
      }
    }
  }
}
