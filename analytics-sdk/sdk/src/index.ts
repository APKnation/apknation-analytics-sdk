import { readFile, writeFile } from 'node:fs/promises';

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
  sources: { orders: Source<OrderMap>; products: Source<ProductMap> };
  intervalMinutes?: number;
  /** Remembers the last successful sync across restarts. */
  stateFile?: string;
  logger?: (message: string) => void;
}
export interface SyncResult {
  products: number;
  orders: number;
}

type Row = Record<string, unknown>;

const BATCH = 500;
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

export class Analytics {
  private timer?: NodeJS.Timeout;
  private running?: Promise<SyncResult>;
  private readonly log: (message: string) => void;

  constructor(private readonly config: AnalyticsConfig) {
    if (!config.apiKey) throw new Error('analytics-sdk: apiKey is required');
    const url = new URL(config.endpoint);
    if (url.protocol !== 'https:' && !['localhost', '127.0.0.1'].includes(url.hostname)) {
      throw new Error('analytics-sdk: endpoint must use https');
    }
    this.log = config.logger ?? ((m) => console.log(`[analytics-sdk] ${m}`));
  }

  /** Syncs now and then on every interval. A failed run is logged and retried next time. */
  start(): void {
    if (this.timer) return;
    const run = () =>
      void this.sync().then(
        (r) => this.log(`synced ${r.products} products, ${r.orders} orders`),
        (e: Error) => this.log(`sync failed: ${e.message}`),
      );
    run();
    this.timer = setInterval(run, (this.config.intervalMinutes ?? 5) * 60_000);
    this.timer.unref();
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
    const { orders, products } = this.config.sources;
    await this.send({});
    return {
      products: await this.page('products', products, 1, undefined, (row) => this.product(row, products.map)),
      orders: await this.page('orders', orders, 1, undefined, (row) => this.order(row, orders.map)),
    };
  }

  private async doSync(): Promise<SyncResult> {
    const startedAt = new Date();
    const since = await this.readState();
    const { orders, products } = this.config.sources;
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
      try {
        const res = await fetch(url, { ...init, signal: AbortSignal.timeout(30_000) });
        if (res.ok) return await res.json();
        failure = `HTTP ${res.status}`;
        // A bad key or bad data will not fix itself.
        if (res.status < 500 && res.status !== 429) attempt = 3;
      } catch (e) {
        failure = (e as Error).message;
      }
      // The path only: query strings can carry secrets.
      if (attempt >= 3) throw new Error(`${url.origin}${url.pathname} failed: ${failure}`);
      await new Promise((r) => setTimeout(r, attempt * 1000));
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
