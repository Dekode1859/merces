// Session memory only. No invoice/profile data is persisted in browser storage.
export class PrivateCache {
  private account: string | null = null;
  private session = 0;
  private revision = 0;
  private entries = new Map<string, { expires: number; value: Promise<unknown> }>();

  private clock: () => number;
  constructor(clock: () => number = Date.now) { this.clock = clock; }

  get sessionVersion() {
    return this.session;
  }

  reset() {
    this.account = null;
    this.session++;
    this.invalidate();
  }

  bind(account: string) {
    if (account !== this.account) {
      this.reset();
      this.account = account;
    }
  }

  invalidate() {
    this.revision++;
    this.entries.clear();
  }

  async load<T>(path: string, load: () => Promise<T>, cache = true): Promise<T> {
    const session = this.session;
    const revision = this.revision;
    const key = JSON.stringify([this.account, path]);
    const cached = this.account && cache ? this.entries.get(key) : undefined;
    if (cached && cached.expires > this.clock()) return cached.value as Promise<T>;
    const value = load().then((result) => {
      if (session !== this.session) throw new Error("Account session changed.");
      return result;
    });
    if (this.account && cache) {
      this.entries.set(key, { expires: this.clock() + 60_000, value });
      while (this.entries.size > 128) this.entries.delete(this.entries.keys().next().value!);
      void value.catch(() => {
        if (revision === this.revision) this.entries.delete(key);
      });
    }
    return value;
  }
}

export const privateCache = new PrivateCache();
