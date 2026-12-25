import { readFile, rename, writeFile } from 'node:fs/promises';

/** A completed (or changed) sale sent by the client's own code. */
export interface Sale {
  id: string;
  date?: string | Date;
  status?: string;
  items: { productId: string; quantity: number; price: number; discount?: number; cost?: number; name?: string }[];
}

/** Field names are dot paths into the client's own JSON, e.g. "customer.total". */
export interface OrderMap {
  id: string;
  date: string;
  status?: string;
  items: string;
  item: { productId: string; quantity: string; price: string; discount?: string; cost?: string };
}
export interface ProductMap {
  id: string;
  name: string;
  price?: string;
  cost?: string;
}
export interface Source<M> {
  url: string;
  map: M;
  headers?: Record<string, string>;
  /** Where the array sits in the response, e.g. "data.items". Omit if the response is the array. */
  dataPath?: string;
  /** Query parameter for page numbers (starting at 1). Omit if the API is not paged. */
  pageParam?: string;
  /** Query parameter for "only records changed after this ISO time". */
  sinceParam?: string;
}
export interface AnalyticsConfig {
  apiKey: string;
  /** The analytics server, e.g. https://analytics.example.com */
  endpoint: string;
  /** For pulling from your REST API. Omit if you only call recordSale(). */
  sources?: { orders: Source<OrderMap>; products: Source<ProductMap> };
  /** Keeps unsent sales across restarts. One file per running process. */
  queueFile?: string;
  intervalMinutes?: number;
  /** Unsent sales kept while the server cannot be reached; the oldest are dropped beyond this. Default 10,000. */
  maxQueue?: number;
  /** Remembers the last successful sync across restarts. */
  stateFile?: string;
  logger?: (message: string) => void;
}
export interface SyncResult {
  products: number;
  orders: number;
}

export type ReportName = 'summary' | 'advanced' | 'visitors' | 'insights' | 'forecast';
export interface Period {
  /** YYYY-MM-DD. The server defaults to the last 30 days. */
  from?: string;
  to?: string;
  /** IANA time zone, e.g. "Africa/Nairobi". */
  tz?: string;
}

type Row = Record<string, unknown>;

const BATCH = 500;
const SALES_PER_REQUEST = 100;
const MAX_PAGES = 10_000;
/** Re-read a few minutes before the last sync so late writes are not missed. The server upserts by id. */
const OVERLAP_MS = 5 * 60_000;

const get = (row: unknown, path?: string): unknown =>
  path ? path.split('.').reduce<unknown>((v, key) => (v as Row | null | undefined)?.[key], row) : undefined;

const text = (value: unknown, field: string): string => {
  if (value === undefined || value === null || value === '') throw new Error(`missing field "${field}"`);
  return String(value);
};
const number = (value: unknown, field: string): number => {
  const n = Number(text(value, field));
  if (!Number.isFinite(n)) throw new Error(`field "${field}" is not a number`);
  return n;
};
const optionalNumber = (value: unknown, field: string): number | undefined =>
  value === undefined || value === null || value === '' ? undefined : number(value, field);

function serverUrl(path: string, endpoint: string): URL {
  const url = new URL(path, endpoint);
  if (url.protocol !== 'https:' && !['localhost', '127.0.0.1'].includes(url.hostname)) {
    throw new Error('apknation-analytics-sdk: endpoint must use https');
  }
  return url;
}

/** Asks the server to email a new API key. The key is never returned here. */
export async function requestKey(endpoint: string, business: string, email: string, lang: 'en' | 'sw' = 'en'): Promise<void> {
  const res = await fetch(serverUrl('/v1/keys/request', endpoint), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ business, email, lang }),
    signal: AbortSignal.timeout(30_000),
  });
  if (res.ok) return;
  const body = (await res.json().catch(() => null)) as { detail?: unknown } | null;
  throw new Error(typeof body?.detail === 'string' ? body.detail : `key request failed: HTTP ${res.status}`);
}

export class Analytics {
  private timer?: NodeJS.Timeout;
  private running?: Promise<SyncResult>;
  private readonly log: (message: string) => void;

  private queue?: Promise<Sale[]>;
  private flushing?: Promise<void>;
  private saving: Promise<void> = Promise.resolve();

  constructor(private readonly config: AnalyticsConfig) {
    if (!config.apiKey) throw new Error('apknation-analytics-sdk: apiKey is required');
    serverUrl('/', config.endpoint);
    this.log = config.logger ?? ((m) => console.log(`[apknation-analytics-sdk] ${m}`));
  }

  /** Syncs now and then on every interval. A failed run is logged and retried next time. */
  start(): void {
    if (this.timer) return;
    const run = () => {
      void this.flush();
      if (!this.config.sources) return;
      void this.sync().then(
        (r) => this.log(`synced ${r.products} products, ${r.orders} orders`),
        (e: Error) => this.log(`sync failed: ${e.message}`),
      );
    };
    run();
    this.timer = setInterval(run, (this.config.intervalMinutes ?? 5) * 60_000);
    this.timer.unref();
  }

  /**
   * Call after a sale is saved in your own database. Never throws: a sale that cannot be sent now
   * stays queued and is retried, so your checkout is never blocked by analytics.
   */
  async recordSale(sale: Sale): Promise<void> {
    try {
      const date = new Date(sale.date ?? Date.now());
      if (!sale.id || !sale.items?.length || Number.isNaN(date.getTime())) throw new Error('id, items and a valid date are required');
      const queue = await this.loadQueue();
      queue.push({ ...sale, id: String(sale.id), date: date.toISOString() });
      const excess = queue.length - (this.config.maxQueue ?? 10_000);
      if (excess > 0) {
        queue.splice(0, excess);
        this.log(`queue is full: ${excess} oldest sale(s) dropped`);
      }
      await this.saveQueue(queue);
      void this.flush();
    } catch (e) {
      this.log(`sale ${sale?.id} was not recorded: ${(e as Error).message}`);
    }
  }

  /** Sends queued sales. Safe to call at any time; never throws. */
  flush(): Promise<void> {
    return (this.flushing ??= this.drain()
      .catch((e: Error) => this.log(`sales are waiting to be sent: ${e.message}`))
      .finally(() => (this.flushing = undefined)));
  }

  private async drain(): Promise<void> {
    const queue = await this.loadQueue();
    let oneByOne = 0; // sales to send singly after a batch was refused
    while (queue.length) {
      const sales = queue.slice(0, oneByOne ? 1 : SALES_PER_REQUEST);
      const named = new Map<string, Row>();
      for (const sale of sales) {
        for (const i of sale.items) if (i.name) named.set(i.productId, { id: i.productId, name: i.name, price: i.price, cost: i.cost });
      }
      // The server takes at most 500 products at once.
      if (named.size > BATCH && sales.length > 1) {
        oneByOne = sales.length;
        continue;
      }
      try {
        await this.send({
          products: [...named.values()].slice(0, BATCH),
          orders: sales.map((sale) => ({ ...sale, items: sale.items.map(({ name, ...item }) => item) })),
        });
      } catch (e) {
        if (!(e as Error).message.endsWith('HTTP 422')) throw e;
        if (sales.length > 1) {
          oneByOne = sales.length; // find the bad one without losing the good ones
          continue;
        }
        // Data the server can never accept is dropped so it does not block the sales behind it.
        this.log(`sale ${sales[0].id} was rejected as invalid and dropped`);
      }
      // By identity: the queue may have changed while the request was in flight.
      for (const sale of sales) {
        const at = queue.indexOf(sale);
        if (at >= 0) queue.splice(at, 1);
      }
      if (oneByOne) oneByOne--;
      await this.saveQueue(queue);
    }
  }

  /** Reads a report, to show the figures inside your own application. */
  report<T = Record<string, unknown>>(name: ReportName, period: Period = {}): Promise<T> {
    const url = new URL(`/v1/reports/${name}`, this.config.endpoint);
    for (const [key, value] of Object.entries(period)) if (value) url.searchParams.set(key, value);
    return this.request(url, { headers: { Authorization: `Bearer ${this.config.apiKey}` } }) as Promise<T>;
  }

  private loadQueue(): Promise<Sale[]> {
    return (this.queue ??= (this.config.queueFile ? readFile(this.config.queueFile, 'utf8') : Promise.reject()).then(
      (text) => JSON.parse(text) as Sale[],
      () => [],
    ));
  }

  private saveQueue(queue: Sale[]): Promise<void> {
    const file = this.config.queueFile;
    if (!file) return Promise.resolve();
    // One write at a time, swapped in whole, so a crash cannot leave a half-written file.
    return (this.saving = this.saving.catch(() => {}).then(async () => {
      await writeFile(`${file}.tmp`, JSON.stringify(queue));
      await rename(`${file}.tmp`, file);
    }));
  }

  stop(): void {
    clearInterval(this.timer);
    this.timer = undefined;
  }

  /** Overlapping calls share one run. */
  sync(): Promise<SyncResult> {
    return (this.running ??= this.doSync().finally(() => (this.running = undefined)));
  }

  /** Reads and maps the first page of each source and checks the API key. Sends none of the client's data. */
  async check(): Promise<{ products: Row[]; orders: Row[] }> {
    const { orders, products } = this.sources();
    await this.send({});
    return {
      products: await this.page('products', products, 1, undefined, (row) => this.product(row, products.map)),
      orders: await this.page('orders', orders, 1, undefined, (row) => this.order(row, orders.map)),
    };
  }

  private async doSync(): Promise<SyncResult> {
    const startedAt = new Date();
    const since = await this.readState();
    const { orders, products } = this.sources();
    // Products first and in full: orders take their unit cost from them.
    const productCount = await this.transfer('products', products, undefined, (row) => this.product(row, products.map));
    const orderCount = await this.transfer('orders', orders, since, (row) => this.order(row, orders.map));
    await this.writeState(startedAt);
    return { products: productCount, orders: orderCount };
  }

  /** Only mapped fields leave the client's server. */
  private product(row: unknown, map: ProductMap): Row {
    return {
      id: text(get(row, map.id), map.id),
      name: text(get(row, map.name), map.name),
      price: optionalNumber(get(row, map.price), 'price'),
      cost: optionalNumber(get(row, map.cost), 'cost'),
    };
  }

  private order(row: unknown, map: OrderMap): Row {
    const items = get(row, map.items);
    if (!Array.isArray(items)) throw new Error(`field "${map.items}" is not a list`);
    const date = new Date(text(get(row, map.date), map.date));
    if (Number.isNaN(date.getTime())) throw new Error(`field "${map.date}" is not a date`);
    const status = get(row, map.status);
    return {
      id: text(get(row, map.id), map.id),
      date: date.toISOString(),
      status: status == null ? undefined : String(status),
      items: items.map((item) => ({
        productId: text(get(item, map.item.productId), map.item.productId),
        quantity: number(get(item, map.item.quantity), map.item.quantity),
        price: number(get(item, map.item.price), map.item.price),
        discount: optionalNumber(get(item, map.item.discount), 'discount'),
        cost: optionalNumber(get(item, map.item.cost), 'cost'),
      })),
    };
  }

  private sources() {
    if (!this.config.sources) throw new Error('apknation-analytics-sdk: no "sources" configured');
    return this.config.sources;
  }

  private async send(body: Record<string, Row[]>): Promise<void> {
    await this.request(new URL('/v1/ingest', this.config.endpoint), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${this.config.apiKey}` },
      body: JSON.stringify(body),
    });
  }

  private async page<M>(kind: string, source: Source<M>, page: number, since: string | undefined, convert: (row: unknown) => Row): Promise<Row[]> {
    const url = new URL(source.url);
    if (source.pageParam) url.searchParams.set(source.pageParam, String(page));
    if (source.sinceParam && since) url.searchParams.set(source.sinceParam, since);
    const body = await this.request(url, { headers: source.headers });
    const rows = source.dataPath ? get(body, source.dataPath) : body;
    if (!Array.isArray(rows)) throw new Error(`${kind}: response is not a list (check dataPath)`);
    return rows.map((row, i) => {
      try {
        return convert(row);
      } catch (e) {
        throw new Error(`${kind} page ${page} row ${i + 1}: ${(e as Error).message}`);
      }
    });
  }

  private async transfer<M>(kind: 'products' | 'orders', source: Source<M>, since: string | undefined, convert: (row: unknown) => Row): Promise<number> {
    let total = 0;
    let previousPage = '';
    for (let page = 1; page <= MAX_PAGES; page++) {
      const rows = await this.page(kind, source, page, since, convert);
      const signature = JSON.stringify(rows);
      // Stop at the end, or if the API ignores the page parameter and repeats itself.
      if (!rows.length || signature === previousPage) break;
      previousPage = signature;
      for (let i = 0; i < rows.length; i += BATCH) await this.send({ [kind]: rows.slice(i, i + BATCH) });
      total += rows.length;
      if (!source.pageParam) break;
    }
    return total;
  }

  private async request(url: URL, init: RequestInit): Promise<unknown> {
    for (let attempt = 1; ; attempt++) {
      let failure: string;
      let wait = 2 ** (attempt - 1) * 1000 + Math.random() * 500; // jitter: clients do not retry in step
      try {
        const res = await fetch(url, { ...init, signal: AbortSignal.timeout(30_000) });
        if (res.ok) return await res.json();
        const retryAfter = Number(res.headers.get('retry-after'));
        if (retryAfter > 0) wait = Math.min(retryAfter, 30) * 1000;
        failure = res.status === 402 ? 'payment required, sign in to your account (HTTP 402)' : `HTTP ${res.status}`;
        // A bad key or bad data will not fix itself.
        if (res.status < 500 && res.status !== 429) attempt = 3;
      } catch (e) {
        failure = (e as Error).message;
      }
      // The path only: query strings can carry secrets.
      if (attempt >= 3) throw new Error(`${url.origin}${url.pathname} failed: ${failure}`);
      await new Promise((r) => setTimeout(r, wait));
    }
  }

  private async readState(): Promise<string | undefined> {
    if (!this.config.stateFile) return this.lastSync;
    try {
      return (JSON.parse(await readFile(this.config.stateFile, 'utf8')) as { lastSync?: string }).lastSync;
    } catch {
      return undefined; // first run: fetch everything
    }
  }

  private lastSync?: string;
  private async writeState(startedAt: Date): Promise<void> {
    this.lastSync = new Date(startedAt.getTime() - OVERLAP_MS).toISOString();
    if (this.config.stateFile) await writeFile(this.config.stateFile, JSON.stringify({ lastSync: this.lastSync }));
  }
}
